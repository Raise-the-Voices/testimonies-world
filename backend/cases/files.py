"""Keeps every stored file in the folder that matches who may see it.

nginx serves the public folder without asking Django, so a file is only there
while its case, its report and the family's answers allow it. Images there are
copies without hidden data; the upload itself is kept in `sensitive/originals/`.

Changes happen in this order: write the new file, update the row in the same
transaction, and take the old file away after the commit. An interruption
leaves an extra file at a random name, never a row without its file, and
`repair_data` finds what was left over. No evidence is ever deleted: files that
are no longer used go to `sensitive/quarantine/`. Only a public copy whose
original is kept is removed.

A family's "no" is always saved, also when the disk is full or a file cannot be
read. The file then gets a random name in the public folder and no read
permission (`HIDDEN`), an error is logged, and `repair_data` moves it later.
Publishing fails instead, and nothing is saved.

Whoever changes a file's place first locks the case (`_lock_person`), so that
unpublishing a case and adding a file to it cannot miss each other.
"""

import copy
import filecmp
import logging
import os
import re
import shutil
import threading
import uuid
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.base import File
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import images
from .models import Media, Person
from .publication import Publication, report_is_internal
from .storage import (
    PROFILE_PREFIX, PROTECTED_PREFIX, PUBLIC_PREFIX, SENSITIVE_PREFIX,
    media_storage_router, profile_storage_router,
)

log = logging.getLogger(__name__)

ORIGINALS = SENSITIVE_PREFIX + 'originals/'
QUARANTINE = SENSITIVE_PREFIX + 'quarantine/'
HIDDEN = 'hidden-'

# The name `_publish` gives a cleaned copy. Older versions kept the name of the
# upload, and do not know the column that points to the original.
_CLEAN_COPY = re.compile(r'(?:public|profiles)/clean-[0-9a-f]{32}\.(?:jpg|png)')


# --- Where a file belongs ---------------------------------------------------

def media_is_public(media) -> bool:
    if media.visibility != Media.Visibility.PUBLIC:
        return False
    if media.person and not Publication(media.person).shows_media(media):
        return False
    report = media.report
    return report is None or (
        not report_is_internal(report) and Publication(report.person).shows_media(media))


def media_folder(media) -> str:
    if media.visibility == Media.Visibility.SENSITIVE:
        return SENSITIVE_PREFIX
    return PUBLIC_PREFIX if media_is_public(media) else PROTECTED_PREFIX


def portrait_folder(person) -> str:
    case = Publication(person)
    return PROFILE_PREFIX if case.is_public and case.photo else PROTECTED_PREFIX


def _is_public_name(name) -> bool:
    return name.startswith((PUBLIC_PREFIX, PROFILE_PREFIX))


def original_of(name, recorded) -> str:
    """The recorded original, if it really belongs to this file.

    After a return to an older version, a new photo can stand next to the
    original of the photo before it.
    """
    return recorded if recorded and _CLEAN_COPY.fullmatch(name) else ''


def master_of(storage, name, recorded):
    """The best file there is on disk for this item, or None."""
    return next((n for n in (original_of(name, recorded), name)
                 if n and storage.exists(n)), None)


def is_settled(name, recorded, folder) -> bool:
    """Whether a stored file already is where and how it should be."""
    if not name.startswith(folder) or Path(name).name.startswith(HIDDEN):
        return False
    if folder in (PUBLIC_PREFIX, PROFILE_PREFIX) and images.is_image(name):
        return bool(original_of(name, recorded))
    return not recorded


# --- Checks before saving ----------------------------------------------------

def check_portrait(upload):
    """A portrait is made to be public, so it has to be cleanable."""
    images.check_upload(upload, public=True)


def check_item(media, visibility, upload):
    """Refuse a file that could not be shown the way it is marked. `media` is
    the saved item or None. Raises a ValidationError naming the field."""
    public = visibility == Media.Visibility.PUBLIC
    try:
        if upload:
            images.check_upload(upload, public)
        elif public and media and media.file and media.visibility != visibility:
            if media.file.storage.exists(media.file.name):
                with media.file.storage.open(media.file.name) as content:
                    images.check_upload(content, public)
    except ValidationError as error:
        raise ValidationError({'file' if upload else 'visibility': error.messages}) from error


# --- Moving -----------------------------------------------------------------

# Files made during one request. A change that is rolled back afterwards leaves
# them without a row, and one of them may be in the public folder.
_made = threading.local()


def begin_tracking():
    _made.names = []


def _track(storage, name):
    names = getattr(_made, 'names', None)
    if names is not None:
        names.append((storage, name))
    return name


def drop_unclaimed():
    """At the end of a request: remove the files it made that no row uses.
    They are second names of files that stay where they are, so nothing is lost."""
    names, _made.names = getattr(_made, 'names', None), None
    for storage, name in names or ():
        try:
            if storage.exists(name) and not in_use(name):
                Path(storage.path(name)).unlink()
        except Exception:
            log.exception('Cannot remove %s, made by a change that did not happen. '
                          'Run repair_data when this is solved.', name)
            if _is_public_name(name) and Path(storage.path(name)).exists():
                _shut(Path(storage.path(name)))


def _random_name(folder, extension, mark=''):
    return f'{folder}{mark}{uuid.uuid4().hex}.{extension}'


def _store(storage, content, folder, extension, mark=''):
    name = _random_name(folder, extension, mark)
    try:
        return _track(storage, storage.save(name, content))
    except BaseException:
        Path(storage.path(name)).unlink(missing_ok=True)  # half a file
        raise


def _readable(storage, name):
    """Undo `_shut` before the file is used."""
    if Path(name).name.startswith(HIDDEN):
        os.chmod(storage.path(name), 0o600)


def _copy(source, target):
    """A second name for the same file, or a real copy between two mounts."""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except OSError:
        try:
            shutil.copyfile(source, target)
        except BaseException:
            target.unlink(missing_ok=True)
            raise


def _duplicate(storage, name, folder):
    """The file `name` also under a new name in `folder`. Returns that name."""
    new = _random_name(folder, images.extension(name) or 'bin')
    _readable(storage, name)
    _copy(Path(storage.path(name)), Path(storage.path(new)))
    if _is_public_name(new):
        os.chmod(storage.path(new), 0o644)
    return _track(storage, new)


def _publish(storage, master, folder):
    """(name, original) of the public file. Raises images.CannotClean."""
    if not images.is_image(master):
        return _duplicate(storage, master, folder), None
    _readable(storage, master)
    with storage.open(master) as source:
        clean, extension = images.clean_copy(source)
    kept = master if master.startswith(ORIGINALS) else _duplicate(storage, master, ORIGINALS)
    try:
        return _store(storage, clean, folder, extension, 'clean-'), kept
    except BaseException:
        if kept != master:
            Path(storage.path(kept)).unlink(missing_ok=True)
        raise


def _withdraw(storage, master, folder):
    """(name, original) of the file in a private folder, or None when only
    hiding it is possible. Never raises: the answer of a family comes first."""
    try:
        return _duplicate(storage, master, folder), None
    except OSError:
        log.exception('Cannot move %s to %s. Run repair_data when this is solved.',
                      master, folder)
    # An original is out of reach where it is.
    return None if _is_public_name(master) else (master, None)


def _shut(path) -> Path:
    """Nobody can open the file any more, although it stays in its folder."""
    hidden = path.with_name(f'{HIDDEN}{uuid.uuid4().hex}{path.suffix.lower()}')
    try:
        os.rename(path, hidden)
    except OSError:
        log.exception('Cannot rename %s', path)
        hidden = path
    try:
        os.chmod(hidden, 0)
    except OSError:
        log.exception('Cannot lock %s', hidden)
    return hidden


def _hide(model, pk, field, name, storage):
    """After the commit: the row is private, but its file could not be moved."""
    with transaction.atomic():
        row = model.objects.select_for_update().filter(pk=pk, **{field: name}).first()
        if row is None or _uses(name) > 1 or not storage.exists(name):
            return
        path = Path(storage.path(name))
        hidden = _shut(path)
        model.objects.filter(pk=pk).update(
            **{field: name[:-len(path.name)] + hidden.name})
    log.error('%s %s: its file is hidden in the public folder, not moved', model.__name__, pk)


def _uses(name) -> int:
    return (
        Media.objects.filter(Q(file=name) | Q(original_file=name)).count()
        + Person.objects.filter(
            Q(profile_image=name) | Q(profile_image_original=name)).count()
    )


def in_use(name) -> bool:
    return _uses(name) > 0


def _same(path, other) -> bool:
    return os.path.samefile(path, other) or filecmp.cmp(path, other, shallow=False)


def _retire(storage, names, replacements=()):
    """Take files away that no row uses any more. One that fails does not stop
    the others, and does not stay open to the public."""
    kept = [storage.path(n) for n in replacements if n and storage.exists(n)]
    unused = [n for n in names if storage.exists(n) and not in_use(n)]
    originals = kept or [n for n in unused if not _CLEAN_COPY.fullmatch(n)]
    for name in unused:
        path = Path(storage.path(name))
        try:
            if originals and _CLEAN_COPY.fullmatch(name):
                path.unlink()  # can be made again at any time
            elif any(_same(path, other) for other in kept):
                path.unlink()  # the same bytes are safe in their new place
            else:
                quarantine(storage, name)
        except Exception:
            log.exception('Cannot take %s away. Run repair_data when this is solved.', name)
            if _is_public_name(name) and path.exists():
                _shut(path)


def quarantine(storage, name):
    stamp = timezone.now().strftime('%Y%m%dT%H%M%S')
    target = Path(storage.path(f'{QUARANTINE}{stamp}-{name.replace("/", "__")}'))
    source = Path(storage.path(name))
    _readable(storage, name)
    _copy(source, target)
    source.unlink()
    log.info('Moved %s to quarantine', name)


def retire_after_commit(storage, names, replacements=()):
    names = {n for n in names if n}
    if names:
        transaction.on_commit(
            lambda: _retire(storage, names, replacements), robust=True)


def _lock_person(*pks):
    list(Person.objects.select_for_update(no_key=True)
         .filter(pk__in={pk for pk in pks if pk}).order_by('pk').values_list('pk', flat=True))


def lock_case_of(media):
    """Taken before the item's own lock, always in this order."""
    _lock_person(media.person_id, media.report and media.report.person_id)


def _settle(row, field, original_field, folder, storage):
    old = (getattr(row, field).name, getattr(row, original_field))
    if is_settled(*old, folder):
        return False
    master = master_of(storage, *old)
    if master is None:
        log.warning('Stored file is missing on disk: %s', old[0])
        return False
    if folder in (PUBLIC_PREFIX, PROFILE_PREFIX):
        placed = _publish(storage, master, folder)
    else:
        placed = _withdraw(storage, master, folder)
        if placed is None:
            transaction.on_commit(
                lambda: _hide(type(row), row.pk, field, old[0], storage), robust=True)
            return False
    if placed == (old[0], old[1] or None):
        return False
    type(row).objects.filter(pk=row.pk).update(**{field: placed[0], original_field: placed[1]})
    setattr(row, field, placed[0])
    setattr(row, original_field, placed[1])
    retire_after_commit(storage, set(old) - set(placed), placed)
    return True


def settle_media(media) -> bool:
    """Put one item's file where it belongs. True when something changed."""
    if not media.file:
        return False
    with transaction.atomic():
        lock_case_of(media)
        # The case as it is now that nobody else can change it.
        row = Media.objects.select_related('person', 'report__person').get(pk=media.pk)
        if not row.file:
            return False
        storage = media_storage_router()
        fields = ('file', 'original_file')
        try:
            changed = _settle(row, *fields, media_folder(row), storage)
        except images.CannotClean:
            log.warning('Media %s cannot be cleaned, so it is not public', row.pk)
            row.visibility = Media.Visibility.RESTRICTED
            Media.objects.filter(pk=row.pk).update(visibility=row.visibility)
            _settle(row, *fields, PROTECTED_PREFIX, storage)
            changed = True
    media.file, media.original_file = row.file.name, row.original_file
    media.visibility = row.visibility
    media.remember_file()
    return changed


def settle_portrait(person) -> bool:
    if not person.profile_image:
        return False
    with transaction.atomic():
        _lock_person(person.pk)
        row = Person.objects.get(pk=person.pk)
        if not row.profile_image:
            return False
        storage = profile_storage_router()
        fields = ('profile_image', 'profile_image_original')
        try:
            changed = _settle(row, *fields, portrait_folder(row), storage)
        except images.CannotClean:
            log.warning('Portrait of person %s cannot be cleaned, so it is not public', row.pk)
            changed = _settle(row, *fields, PROTECTED_PREFIX, storage)
    person.profile_image = row.profile_image.name
    person.profile_image_original = row.profile_image_original
    person.remember_file()
    return changed


def settle_after_save(row, before):
    """Move what a change to an item, a report or a case moves. `before` is the
    row as it was, or None.

    When publishing fails, the change that asked for it fails too. An item that
    was public before is only waiting for a better copy: it must not stop
    anything, least of all a "no" to another item.
    """
    if isinstance(row, Media):
        _attempt(lambda: settle_media(row), lambda: before is not None and media_is_public(before))
        return
    if isinstance(row, Person):
        _attempt(lambda: settle_portrait(row),
                 lambda: before is not None and portrait_folder(before) == PROFILE_PREFIX)
        items = with_file(Q(person=row) | Q(report__person=row))
    else:
        items = with_file(report=row)
    for media in items:
        if not is_settled(media.file.name, media.original_file, media_folder(media)):
            _attempt(lambda: settle_media(media), lambda: _was_public(media, before))


def _attempt(action, was_public):
    try:
        action()
    except (OSError, images.Busy):
        if not was_public():
            raise
        log.exception('A public file is not cleaned yet. Run repair_data.')


def _was_public(media, before) -> bool:
    if before is None:
        return False
    media = copy.copy(media)
    if isinstance(before, Person):
        if media.person_id == before.pk:
            media.person = before
        if media.report and media.report.person_id == before.pk:
            media.report = copy.copy(media.report)
            media.report.person = before
    else:
        media.report = before
    return media_is_public(media)


def bring_legacy_portrait(person) -> bool:
    """Portraits were once kept in the private folder as `profiles/...`, where
    nothing can show them now. Take such a file over; False if there is none."""
    name = person.profile_image.name
    old, new = media_storage_router(), profile_storage_router()
    if not name.startswith(PROFILE_PREFIX) or new.exists(name) or not old.exists(name):
        return False
    with old.open(name) as source:
        copied = _store(new, File(source), PROTECTED_PREFIX, images.extension(name) or 'jpg')
    if not Person.objects.filter(pk=person.pk, profile_image=name).update(profile_image=copied):
        return False  # changed meanwhile; the copy is found by repair_data
    person.profile_image = copied
    settle_portrait(person)
    return True


def with_file(*conditions, **filters):
    return (Media.objects.filter(*conditions, **filters).exclude(file='').exclude(file=None)
            .select_related('person', 'report__person').order_by('pk'))


def stored_names(media):
    """The stored names of one item, for the audit log."""
    return [n for n in (media.file.name if media.file else '', media.original_file) if n]
