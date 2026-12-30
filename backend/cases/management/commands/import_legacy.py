"""
Import legacy data from the old Raise the Voices 'testimony' database.

Usage:
    python manage.py import_legacy --legacy-dbname testimony --dry-run

What becomes what:
- victims + English victim_translations → Person
- incidents + English incident_translations → Report
- victim_media, incident_media, victims.profile_image_url → Media
- reports (reporter details, one per victim) → fields of that victim's Reports

Rules:
- Every victim, incident and media row becomes its own record. Nobody is
  merged; people sharing a name and country are listed for a person to review.
- Everything happens in one transaction: it all succeeds or nothing is kept.
- Only what the legacy site had published becomes public.
- Legacy values are never interpreted. Whatever has no exact equivalent, or
  does not fit its column, is kept word for word in the private medical_notes.

Does NOT import: old users, soft-deleted records, non-English translations.
"""

import os
from collections import defaultdict
from datetime import datetime

import psycopg2
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from psycopg2.extras import RealDictCursor

from cases.countries import normalize_country
from cases.models import CaseCategory, Media, Person, Report

NAME_MISSING = 'Name not recorded'
NARRATIVE_MISSING = '(No narrative provided in legacy data)'

# Media tag → (media_type, visibility when the case itself is public)
MEDIA_TAG_MAP = {
    'documents': ('document', 'restricted'),
    'victim_external': ('link', 'public'),
    'incidents': ('photo', 'public'),
    'incidents_external': ('link', 'public'),
}
UNKNOWN_MEDIA_TAG = ('link', 'restricted')

QUERIES = {
    'victims': """
        SELECT id, name, legal_name, aliases, country, current_status, gender,
               place_of_birth, date_of_birth, last_seen_date, last_seen_place,
               profile_image_url
        FROM victims WHERE deleted_at IS NULL ORDER BY id
    """,
    'victim_translations': """
        SELECT victim_id, about_the_victim, health_status, health_issues,
               nationality, profession, additional_information, languages_spoken
        FROM victim_translations
        WHERE language = 'en' AND deleted_at IS NULL ORDER BY victim_id
    """,
    'incidents': """
        SELECT id, victim_id, date_of_incident, location, is_disappearance
        FROM incidents WHERE deleted_at IS NULL ORDER BY victim_id, id
    """,
    'incident_translations': """
        SELECT incident_id, narrative_of_incident, current_status_summary
        FROM incident_translations
        WHERE language = 'en' AND deleted_at IS NULL ORDER BY incident_id
    """,
    'reports': """
        SELECT victim_id, name_of_reporter, email_of_reporter, discovery,
               is_direct_testimony, state
        FROM reports WHERE deleted_at IS NULL ORDER BY victim_id
    """,
    'incident_media': """
        SELECT incident_id, media_url, tag, date_of_media
        FROM incident_media WHERE deleted_at IS NULL
        ORDER BY incident_id, date_of_media, media_url
    """,
    'victim_media': """
        SELECT victim_id, media_url, tag, date_of_media
        FROM victim_media WHERE deleted_at IS NULL
        ORDER BY victim_id, date_of_media, media_url
    """,
}


def text(value):
    return '' if value is None else str(value).strip()


def as_date(value):
    return value.date() if isinstance(value, datetime) else value


def joined(rows, column, separator='\n\n'):
    """The distinct non-empty values of one column, normally just one."""
    return separator.join(dict.fromkeys(filter(None, (text(row[column]) for row in rows))))


def exact_choice(choices, raw):
    """The choice with exactly this value, else None. No guessing."""
    return raw.lower() if raw.lower() in choices.values else None


class Notes:
    """Private, labelled lines for whatever has no safe public place."""

    def __init__(self, first=''):
        self.lines = [first] if first else []

    def add(self, label, value):
        if value:
            self.lines.append(f'[Legacy] {label}: {value}')

    def fit(self, model, field, value, label):
        """Shorten a value to its column; the full text goes to the notes."""
        limit = model._meta.get_field(field).max_length
        if len(value) <= limit:
            return value
        self.add(f'{label} (full text)', value)
        return value[:limit - 3] + '...'

    def __str__(self):
        return '\n\n'.join(self.lines)


class Command(BaseCommand):
    help = (
        'Import legacy data from the old testimony database, which is only read. '
        'Connection settings that are not given follow the PostgreSQL client '
        'defaults (PGHOST, PGPORT, PGDATABASE, PGUSER, ~/.pgpass). There is no '
        'password option, because command lines are visible to other users of the '
        'server: put the password in PGPASSWORD or in a pgpass file.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Do the whole import, report the result, then undo it',
        )
        parser.add_argument(
            '--allow-existing', action='store_true',
            help='Import even though the database already has persons. Nothing is '
                 'matched against them, so this may create duplicates; importing '
                 'the same legacy data twice duplicates all of it.',
        )
        parser.add_argument('--legacy-host', help='Legacy database host')
        parser.add_argument('--legacy-port', help='Legacy database port')
        parser.add_argument('--legacy-dbname', help='Legacy database name')
        parser.add_argument('--legacy-user', help='Legacy database user')
        parser.add_argument('--passfile', help='pgpass file to use instead of ~/.pgpass')

    def handle(self, *args, **options):
        self.user = get_user_model().objects.filter(is_superuser=True).order_by('pk').first()
        if not self.user:
            raise CommandError('No superuser found. Create one first.')
        self.check_empty(options)

        self.stats = {'persons': 0, 'published': 0, 'reports': 0, 'media': 0}
        self.skipped = []
        self.namesakes = defaultdict(list)

        rows = self.read_legacy(options)
        with transaction.atomic():
            self.check_empty(options)
            self.import_all(rows)
            if options['dry_run']:
                transaction.set_rollback(True)
        self.print_summary(options['dry_run'])

    def check_empty(self, options):
        if not options['allow_existing'] and Person.objects.exists():
            raise CommandError(
                'The database already has persons, so this import may have been run '
                'before. Nothing was imported. Use --allow-existing to import anyway; '
                'that may create duplicates.')

    def read_legacy(self, options):
        settings = {
            'host': options['legacy_host'],
            'port': options['legacy_port'],
            'dbname': options['legacy_dbname'],
            'user': options['legacy_user'],
            'passfile': options['passfile'],
        }
        # PostgreSQL silently ignores a missing file; a typo should be visible.
        if options['passfile'] and not os.path.isfile(options['passfile']):
            raise CommandError(f'Password file not found: {options["passfile"]}')
        try:
            conn = psycopg2.connect(**{k: v for k, v in settings.items() if v} or {'dsn': ''})
            try:
                # Read only, and all tables as they were at one moment
                conn.set_session(isolation_level='REPEATABLE READ', readonly=True)
                with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                    rows = {}
                    for table, sql in QUERIES.items():
                        cursor.execute(sql)
                        rows[table] = cursor.fetchall()
                    return rows
            finally:
                conn.close()
        except psycopg2.Error as error:
            raise CommandError(f'Could not read the legacy database: {error}') from error

    def import_all(self, rows):
        self.disappearance, _ = CaseCategory.objects.get_or_create(
            name='Enforced disappearance',
            defaults={'description': 'Enforced disappearance by state or non-state actors'},
        )
        for person in Person.objects.only('name', 'country'):
            self.remember_name(person, 'already in the database')

        victims, incidents = rows['victims'], rows['incidents']
        victim_ids = {row['id'] for row in victims}
        incident_ids = {row['id'] for row in incidents if row['victim_id'] in victim_ids}
        by_victim = {
            table: self.group(table, rows[table], 'victim_id', victim_ids)
            for table in ('victim_translations', 'reports', 'incidents', 'victim_media')
        }
        by_incident = {
            table: self.group(table, rows[table], 'incident_id', incident_ids)
            for table in ('incident_translations', 'incident_media')
        }

        for victim in victims:
            old_id = victim['id']
            reporter = by_victim['reports'][old_id]
            # Without a legacy report, or with contradicting ones, stay private.
            is_public = bool(reporter) and all(r['state'] == 'published' for r in reporter)

            person, notes = self.create_person(
                victim, by_victim['victim_translations'][old_id], is_public)
            for incident in by_victim['incidents'][old_id]:
                self.create_report(
                    person, notes, incident, reporter,
                    by_incident['incident_translations'][incident['id']],
                    by_incident['incident_media'][incident['id']], is_public)
            if not by_victim['incidents'][old_id]:
                # No report to put these on
                notes.add('reporter name', joined(reporter, 'name_of_reporter'))
                notes.add('reporter contact', joined(reporter, 'email_of_reporter'))
                notes.add('source discovery', joined(reporter, 'discovery'))

            if text(victim['profile_image_url']):
                self.create_media(
                    person, None, notes, f'profile image of victim {old_id}',
                    victim['profile_image_url'], 'photo', 'public' if is_public else 'restricted',
                    'Profile image (imported)')
            for row in by_victim['victim_media'][old_id]:
                self.create_tagged_media(
                    person, None, notes, row, f'victim_media row of victim {old_id}',
                    'Imported from legacy victim media', is_public)

            person.medical_notes = str(notes)
            person.save(update_fields=['medical_notes'])
            self.stdout.write(f'  Legacy victim {old_id}: imported as Person #{person.pk}')

    def group(self, table, rows, key, imported_ids):
        """Rows by the record they belong to; rows without one are reported."""
        grouped = defaultdict(list)
        for row in rows:
            if row[key] in imported_ids:
                grouped[row[key]].append(row)
            else:
                own_id = f' {row["id"]}' if 'id' in row else ''
                self.skipped.append(
                    f'{table} row{own_id}: its {key} {row[key]} was not imported')
        return grouped

    def remember_name(self, person, origin):
        name = ' '.join(person.name.split()).casefold()
        if name and person.name != NAME_MISSING:
            self.namesakes[name, normalize_country(person.country)].append((person, origin))

    def create_person(self, victim, translations, is_public):
        notes = Notes(joined(translations, 'health_issues'))

        raw_health = joined(translations, 'health_status', ', ')
        medical_status = exact_choice(Person.MedicalStatus, raw_health)
        if not medical_status:
            notes.add('health status', raw_health)
        raw_status = text(victim['current_status'])
        current_status = exact_choice(Person.Status, raw_status)
        if not current_status:
            notes.add('current status', raw_status)
        gender = text(victim['gender'])
        if gender not in Person.Gender.values:
            notes.add('gender', gender)
            gender = ''
        notes.add('nationality', joined(translations, 'nationality', ', '))
        # Free text that can hold an address, and Person has no field for it
        notes.add('place of birth', text(victim['place_of_birth']))

        name = text(victim['name'])
        if name.islower() or name.isupper():
            name = name.title()
        if not name:
            notes.add('name', 'missing')
        country = text(victim['country'])
        if not country:
            notes.add('country', 'missing')

        profession = joined(translations, 'profession', ', ')
        languages = joined(translations, 'languages_spoken', ', ')
        summary = [
            joined(translations, 'about_the_victim'),
            f'Profession: {profession}' if profession else '',
            f'Languages spoken: {languages}' if languages else '',
            joined(translations, 'additional_information'),
        ]

        person = Person.objects.create(
            name=notes.fit(Person, 'name', name, 'name') or NAME_MISSING,
            legal_name=notes.fit(
                Person, 'legal_name', text(victim['legal_name']), 'legal name'),
            aliases=notes.fit(Person, 'aliases', text(victim['aliases']), 'aliases'),
            country=notes.fit(Person, 'country', country, 'country'),
            current_status=current_status or Person.Status.UNKNOWN,
            medical_status=medical_status or Person.MedicalStatus.UNKNOWN,
            gender=gender,
            date_of_birth=as_date(victim['date_of_birth']),
            last_known_date=as_date(victim['last_seen_date']),
            precise_location=notes.fit(
                Person, 'precise_location', text(victim['last_seen_place']), 'last seen place'),
            summary_narrative='\n\n'.join(filter(None, summary)),
            is_published=is_public,
            created_by=self.user,
        )
        self.stats['persons'] += 1
        self.stats['published'] += is_public
        self.remember_name(person, f'legacy victim {victim["id"]}')
        return person, notes

    def create_report(self, person, notes, incident, reporter, translations, media, is_public):
        where = f'incident {incident["id"]}'
        narrative = joined(translations, 'narrative_of_incident')
        status_summary = joined(translations, 'current_status_summary')
        if status_summary:
            narrative = f'{narrative}\n\nCurrent status summary: {status_summary}'.strip()

        direct = [row['is_direct_testimony'] for row in reporter]
        if not direct or None in direct:
            notes.add(f'{where}, direct testimony', 'not recorded')

        report = Report.objects.create(
            person=person,
            source_type='firsthand' if direct and all(direct) else 'secondhand',
            source_attribution=notes.fit(
                Report, 'source_attribution', joined(reporter, 'discovery'),
                f'{where}, source discovery'),
            reporter_name=notes.fit(
                Report, 'reporter_name', joined(reporter, 'name_of_reporter', ', '),
                f'{where}, reporter name'),
            reporter_contact=joined(reporter, 'email_of_reporter', ', '),
            date_start=as_date(incident['date_of_incident']),
            precise_location=notes.fit(
                Report, 'precise_location', text(incident['location']), f'{where}, location'),
            narrative=narrative or NARRATIVE_MISSING,
            is_private=not is_public,
            created_by=self.user,
        )
        self.stats['reports'] += 1
        if incident['is_disappearance']:
            person.categories.add(self.disappearance)
        for row in media:
            self.create_tagged_media(
                person, report, notes, row, f'incident_media row of {where}',
                'Imported from legacy incident media', is_public)

    def create_tagged_media(self, person, report, notes, row, where, description, is_public):
        tag = text(row['tag'])
        media_type, visibility = MEDIA_TAG_MAP.get(tag, UNKNOWN_MEDIA_TAG)
        if tag not in MEDIA_TAG_MAP:
            notes.add(f'{where}, unknown tag', tag)
        if not is_public:
            visibility = 'restricted'
        if row['date_of_media']:
            description += f' ({as_date(row["date_of_media"])})'
        self.create_media(
            person, report, notes, where, row['media_url'], media_type, visibility, description)

    def create_media(
            self, person, report, notes, where, url, media_type, visibility, description):
        url = text(url)
        problem = None
        if not url:
            problem = 'no URL'
        elif len(url) > Media._meta.get_field('url').max_length:
            problem = 'the URL is too long; kept in the medical notes'
        elif not url.lower().startswith(('http://', 'https://')):
            problem = 'not a web address; kept in the medical notes'
        if problem:
            # A shortened or broken link is useless, so there is no record for it.
            notes.add(f'{where}, address', url)
            self.skipped.append(f'{where}: {problem}')
            return
        Media.objects.create(
            person=person, report=report, url=url, media_type=media_type,
            visibility=visibility, description=description, uploaded_by=self.user)
        self.stats['media'] += 1

    def print_summary(self, dry_run):
        duplicates = [group for group in self.namesakes.values()
                      if len(group) > 1 and any(o.startswith('legacy') for _, o in group)]
        if duplicates:
            self.stdout.write(
                '\nPossible duplicates (same name and country). Nothing was merged; '
                'please review:')
            for group in duplicates:
                people = '; '.join(f'Person #{person.pk}, {origin}' for person, origin in group)
                self.stdout.write(f'  {group[0][0]}: {people}')
        if self.skipped:
            self.stdout.write('\nSkipped rows:')
            for line in self.skipped:
                self.stdout.write(f'  {line}')

        self.stdout.write('')
        self.stdout.write(
            'Dry run complete, nothing was saved (Person numbers above are not real). '
            'The import would create:' if dry_run else 'Import complete:')
        self.stdout.write(f'  Persons: {self.stats["persons"]} '
                          f'({self.stats["published"]} published)')
        self.stdout.write(f'  Reports: {self.stats["reports"]}')
        self.stdout.write(f'  Media: {self.stats["media"]}')
        self.stdout.write(f'  Skipped rows: {len(self.skipped)}')
        self.stdout.write(f'  Possible duplicate groups: {len(duplicates)}')
