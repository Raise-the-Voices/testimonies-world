"""Keeps every stored file in the folder that matches who may see it.

nginx serves the public folder without asking Django, so a file is only there
while its case, its report and the family's answers allow it. Images there are
copies without hidden data; the upload itself is kept in `sensitive/originals/`.

Changes happen in this order: write the new copy, update the row in the same
transaction, and take the old file away after the commit. An interruption
leaves an extra file at a random name, never a row without its file, and
`repair_data` finds what was left over. No evidence is ever deleted: files that
are no longer used go to `sensitive/quarantine/`.

Whoever changes a file's place first locks the case (`_lock_person`), so that
unpublishing a case and adding a file to it cannot miss each other.
"""

import filecmp
import logging
import shutil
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


def is_settled(name, original, folder) -> bool:
    """Whether a stored file already is where and how it should be."""
    if not name.startswith(folder):
        return False
    if folder in (PUBLIC_PREFIX, PROFILE_PREFIX):
        # Without an original on record the image was never cleaned.
        return bool(original) or not images.is_image(name)
    return not original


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

def _store(storage, content, folder, extension):
    return storage.save(f'{folder}{uuid.uuid4().hex}.{extension}', content)


def _place(storage, name, original, folder):
    """Write the file into `folder`. Returns (name, original) or None when
    nothing is on disk. Raises images.CannotClean for a public image."""
    master = next((n for n in (original, name) if n and storage.exists(n)), None)
    if master is None:
        log.warning('Stored file is missing on disk: %s', name)
        return None
    extension = images.extension(master) or 'bin'
    with storage.open(master) as source:
        if folder in (PUBLIC_PREFIX, PROFILE_PREFIX) and images.is_image(master):
            clean, clean_extension = images.clean_copy(source)
            kept = master if master.startswith(ORIGINALS) else _store(
                storage, File(source), ORIGINALS, extension)
            return _store(storage, clean, folder, clean_extension), kept
        return _store(storage, File(source), folder, extension), None


def in_use(name) -> bool:
    return (
        Media.objects.filter(Q(file=name) | Q(original_file=name)).exists()
        or Person.objects.filter(
            Q(profile_image=name) | Q(profile_image_original=name)).exists()
    )


def _retire(storage, names, replacements=()):
    """Take files away that no row uses any more."""
    kept = [storage.path(n) for n in replacements if n and storage.exists(n)]
    for name in names:
        if not storage.exists(name) or in_use(name):
            continue
        path = Path(storage.path(name))
        if any(filecmp.cmp(path, other, shallow=False) for other in kept):
            path.unlink()  # the same bytes are safe in their new place
        else:
            quarantine(storage, name)


def quarantine(storage, name):
    stamp = timezone.now().strftime('%Y%m%dT%H%M%S')
    target = Path(storage.path(f'{QUARANTINE}{stamp}-{name.replace("/", "__")}'))
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(storage.path(name), target)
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
    placed = _place(storage, *old, folder)
    if placed is None:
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
    return changed


def settle_case(person):
    """After a change to the case: its portrait and all its files."""
    settle_portrait(person)
    settle_all(with_file(Q(person=person) | Q(report__person=person)))


def settle_all(items):
    for media in items:
        if not is_settled(media.file.name, media.original_file, media_folder(media)):
            settle_media(media)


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
