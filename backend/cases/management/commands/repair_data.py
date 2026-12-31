"""Bring rows and files saved by earlier versions in line with today's rules.

    python manage.py repair_data            # only reports
    python manage.py repair_data --apply    # also repairs

Safe to stop and to run again: every row is done on its own, and what is
already right is left alone. No file is deleted; a file nothing uses is moved
from the public folder to SENSITIVE_MEDIA_ROOT/quarantine.

Repairs:
  files       each file into the folder its case, report and visibility allow,
              public images replaced by copies without hidden data
  countries   one spelling per country
  text        "&amp;" "&lt;" "&gt;", which older versions wrote for & < >
Lists for a person to decide:
  private files that belong to no case (left by an interrupted save or delete),
  family links that contradict or repeat each other, public photos that used to
  stand in for a missing portrait, cases the old import may have merged or
  published by mistake.
"""

import os
import re
import time

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import models
from django.db.models import Q

from cases import files, images
from cases.countries import normalize_country
from cases.models import (
    CaseUpdate, FamilyRelationship, Media, Person, Report, Source, Testimonial,
)
from cases.serializers import INVERSE_RELATIONSHIP_TYPE
from cases.storage import PROFILE_PREFIX, PUBLIC_PREFIX, media_storage_router, profile_storage_router
from casework.models import CaseworkRecord
from contacts.models import Contact

# Everything the old text cleaning ran over.
TEXT_MODELS = (Person, Report, Source, CaseUpdate, Testimonial, Contact, CaseworkRecord)
ESCAPES = {'&amp;': '&', '&lt;': '<', '&gt;': '>'}
ANY_ENTITY = re.compile(r'&(?:#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);', re.IGNORECASE)

# A file this new may belong to a row that is being saved right now.
SETTLING_SECONDS = 3600

OLD_IMPORT = (
    Q(media_files__description__startswith='Imported from legacy')
    | Q(media_files__description='Profile image (imported)')
    | Q(reports__narrative='(No narrative provided in legacy data)')
    | Q(reports__narrative__contains='Current status summary: ')
)


def unescape_once(text):
    """The text as it was typed, or None when that cannot be told."""
    if re.search(r'&(?!amp;|lt;|gt;)', text):
        return None  # a bare & or another entity: not written by the old cleaning
    result = re.sub(r'&(?:amp|lt|gt);', lambda match: ESCAPES[match.group()], text)
    return None if ANY_ENTITY.search(result) else result


class Command(BaseCommand):
    help = 'Repair rows and files saved by earlier versions (reports only without --apply)'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Make the changes')

    def handle(self, *args, **options):
        self.apply = options['apply']
        self.done = 0
        self.failed = 0
        for title, step in (
            ('Files', self.repair_files),
            ('Unused files in the public folder', self.quarantine_unused),
            ('Countries', self.repair_countries),
            ('Text', self.repair_text),
            ('To review: private files that belong to no case', self.list_leftovers),
            ('To review: family links', self.list_family_links),
            ('To review: public photos that used to be shown as the portrait',
             self.list_portraits),
            ('To review: cases from the old import', self.list_old_import),
        ):
            self.stdout.write(f'\n{title}')
            step()
        self.stdout.write('')
        verb = 'Changed' if self.apply else 'Dry run, nothing was changed. Would change'
        self.stdout.write(self.style.SUCCESS(f'{verb}: {self.done}. Failed: {self.failed}.'))

    def say(self, line):
        self.stdout.write(f'  {line}')

    def change(self, line, action):
        self.say(line)
        if self.apply:
            try:
                action()
            except Exception as error:  # one bad file must not stop the others
                self.failed += 1
                self.stderr.write(self.style.ERROR(f'    failed: {error}'))
                return
        self.done += 1

    # --- Files --------------------------------------------------------------

    def repair_files(self):
        people = Person.objects.exclude(profile_image='').exclude(profile_image=None)
        storage = profile_storage_router()
        for person in people.order_by('pk').iterator():
            name = person.profile_image.name
            label = f'portrait of person {person.pk}'
            if not storage.exists(name):
                if name.startswith(PROFILE_PREFIX) and media_storage_router().exists(name):
                    self.change(f'{label}: {name}, from the old private folder',
                                lambda: files.bring_legacy_portrait(person))
                else:
                    self.say(f'{label}: MISSING on disk: {name}')
                continue
            self.settle(label, storage, name, person.profile_image_original,
                        files.portrait_folder(person), lambda: files.settle_portrait(person))

        storage = media_storage_router()
        for media in files.with_file():
            name = media.file.name
            label = f'media {media.pk} ({media.visibility})'
            if not storage.exists(name):
                self.say(f'{label}: MISSING on disk: {name}')
                continue
            self.settle(label, storage, name, media.original_file,
                        files.media_folder(media), lambda: files.settle_media(media))

    def settle(self, label, storage, name, original, folder, action):
        if files.is_settled(name, original, folder):
            return
        what = f'to {folder}'
        if folder in (PUBLIC_PREFIX, PROFILE_PREFIX) and images.is_image(name):
            what += ' as a cleaned copy'
            master = files.master_of(storage, name, original)
            if master is None:
                self.say(f'{label}: MISSING on disk: {name}')
                return
            try:
                with storage.open(master) as source:
                    images.clean_copy(source)
            except PermissionError:
                what += ' (not checked, the file is locked)'
            except images.Busy:
                what += ' (not checked, the server is preparing other photos)'
            except (images.CannotClean, OSError):
                what = 'cannot be cleaned, so it is taken out of public view'
        def move():
            if not action():
                raise OSError('it was not moved, see the log. Run this again when that is solved')
        self.change(f'{label}: {name}, {what}', move)

    def quarantine_unused(self):
        storage = profile_storage_router()
        root = settings.PUBLIC_MEDIA_ROOT
        for folder, _, names in os.walk(root):
            for filename in sorted(names):
                path = os.path.join(folder, filename)
                inside = os.path.relpath(path, root).replace(os.sep, '/')
                # Portraits keep their folder in the stored name, items do not.
                name = inside if inside.startswith(PROFILE_PREFIX) else PUBLIC_PREFIX + inside
                if filename.startswith('.') or files.in_use(name):
                    continue
                try:
                    age = time.time() - os.path.getmtime(path)
                except FileNotFoundError:
                    continue  # moved while this was running
                if age < SETTLING_SECONDS:
                    self.say(f'{name}: too new to judge, run this again later')
                    continue
                self.change(f'{name}: to quarantine', lambda: files.quarantine(storage, name))

    def list_leftovers(self):
        for prefix in (files.PROTECTED_PREFIX, files.ORIGINALS):
            folder = media_storage_router().path(prefix)
            if not os.path.isdir(folder):
                continue
            for filename in sorted(os.listdir(folder)):
                path, name = os.path.join(folder, filename), prefix + filename
                if os.path.isfile(path) and not files.in_use(name):
                    self.say(path)

    # --- Columns ------------------------------------------------------------

    def set_column(self, model, pk, field, old, new):
        # Nothing happens to a row somebody edited in the meantime.
        model.objects.filter(pk=pk, **{field: old}).update(**{field: new})

    def repair_countries(self):
        for pk, old in Person.objects.order_by('pk').values_list('pk', 'country'):
            new = normalize_country(old)
            if new != old:
                self.change(f'person {pk}: "{old}" to "{new}"',
                            lambda: self.set_column(Person, pk, 'country', old, new))

    def repair_text(self):
        for model in TEXT_MODELS:
            fields = [
                f for f in model._meta.concrete_fields
                if isinstance(f, (models.CharField, models.TextField))
                and not isinstance(f, (models.URLField, models.FileField)) and not f.choices
            ]
            for field in fields:
                rows = model.objects.filter(**{f'{field.name}__contains': '&'}).order_by('pk')
                for pk, old in rows.values_list('pk', field.name):
                    if not any(escape in old for escape in ESCAPES):
                        continue
                    label = f'{model._meta.model_name} {pk}, {field.name}'
                    new = unescape_once(old)
                    if new is None:
                        self.say(f'{label}: unclear, please check it by hand')
                    else:
                        self.change(label, lambda: self.set_column(
                            model, pk, field.name, old, new))

    # --- For a person to decide ---------------------------------------------

    def list_family_links(self):
        links = {(link.person_a_id, link.person_b_id): link
                 for link in FamilyRelationship.objects.order_by('pk')}
        for (a, b), link in links.items():
            other = links.get((b, a))
            if other is None or a > b:
                continue
            kind, known = link.relationship_type, other.relationship_type
            same = INVERSE_RELATIONSHIP_TYPE.get(known, known) == kind
            self.say(f'persons {a} and {b}: link {link.pk} ({kind}) and link {other.pk} '
                     f'({known}) {"say the same twice" if same else "contradict each other"}')

    def list_portraits(self):
        items = Media.objects.filter(
            Q(person__profile_image='') | Q(person__profile_image=None),
            visibility=Media.Visibility.PUBLIC, media_type='photo', person__isnull=False)
        for media in items.order_by('person_id', 'pk'):
            self.say(f'person {media.person_id}: media {media.pk}. '
                     'If it is a portrait, add it as the profile photo.')

    def list_old_import(self):
        imported = Person.objects.filter(OLD_IMPORT).distinct().order_by('pk')
        for person in imported.prefetch_related('reports'):
            reports = list(person.reports.all())
            if person.is_published and reports and all(r.is_private for r in reports):
                self.say(f'person {person.pk}: published, but every report is private. '
                         'The old site may not have published this case.')
            reporters = {(r.reporter_name, r.reporter_contact, r.source_attribution)
                         for r in reports}
            if len(reporters) > 1:
                self.say(f'person {person.pk}: reports from {len(reporters)} different '
                         'reporters. Two people with one name may have been merged.')
