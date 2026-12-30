"""Show portraits that still lie in the old private folder.

Portraits were once kept in MEDIA_ROOT/profiles. Every deploy runs this, and
once they are taken over it does nothing. Each one goes where the case allows:
a public case gets a cleaned copy in the public folder. The old file stays.

    python manage.py publish_profile_images --dry-run
    python manage.py publish_profile_images
"""

from django.core.management.base import BaseCommand

from cases import files
from cases.models import Person
from cases.storage import PROFILE_PREFIX, media_storage_router, profile_storage_router


class Command(BaseCommand):
    help = 'Take portraits over from the old private folder'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run', action='store_true', help='Only report what would happen')

    def handle(self, *args, **options):
        old, new = media_storage_router(), profile_storage_router()
        moved = missing = 0
        people = Person.objects.filter(profile_image__startswith=PROFILE_PREFIX)
        for person in people.order_by('pk').iterator():
            name = person.profile_image.name
            if new.exists(name):
                continue
            if not old.exists(name):
                missing += 1
                self.stderr.write(self.style.WARNING(f'  MISSING file of person {person.pk}'))
                continue
            self.stdout.write(f'  person {person.pk}')
            if options['dry_run']:
                moved += 1
                continue
            # A deploy is undone when a command fails; one picture is no reason.
            try:
                moved += files.bring_legacy_portrait(person)
                if files.portrait_folder(person) == PROFILE_PREFIX and (
                        not person.profile_image.name.startswith(PROFILE_PREFIX)):
                    self.stderr.write(self.style.WARNING(
                        f'  NOT PUBLIC person {person.pk}: hidden data cannot be removed'))
            except Exception as error:
                self.stderr.write(self.style.ERROR(f'  FAILED person {person.pk}: {error}'))
        verb = 'DRY RUN: would take over' if options['dry_run'] else 'took over'
        self.stdout.write(self.style.SUCCESS(
            f'{verb} {moved} portrait(s); {missing} missing on disk'))
