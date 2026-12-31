"""Tests for the legacy import. All people and data are invented.

The legacy tables are real ones, in their own schema of the test database, so
the command's connection handling and SQL are tested too.
"""
import os
from datetime import datetime
from io import StringIO
from unittest import mock, skipUnless

import psycopg2
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from psycopg2 import sql

from cases.management.commands import import_legacy
from cases.models import CaseCategory, Media, Person, Report
from testimonies.test_base import BaseTestCase

SCHEMA = 'legacy_import_test'
TABLES = """
    CREATE TABLE victims (
        id serial, name text, legal_name text, aliases text, country text,
        current_status text, gender text, place_of_birth text,
        date_of_birth timestamp, last_seen_date timestamp, last_seen_place text,
        profile_image_url text, created_at timestamp, deleted_at timestamp);
    CREATE TABLE victim_translations (
        victim_id int, language text DEFAULT 'en', about_the_victim text,
        health_status text, health_issues text, nationality text, profession text,
        additional_information text, languages_spoken text, deleted_at timestamp);
    CREATE TABLE incidents (
        id serial, victim_id int, date_of_incident timestamp, location text,
        is_disappearance boolean, created_at timestamp, deleted_at timestamp);
    CREATE TABLE incident_translations (
        incident_id int, language text DEFAULT 'en', narrative_of_incident text,
        current_status_summary text, deleted_at timestamp);
    CREATE TABLE reports (
        victim_id int, name_of_reporter text, email_of_reporter text, discovery text,
        is_direct_testimony boolean, state text, deleted_at timestamp);
    CREATE TABLE victim_media (
        victim_id int, media_url text, tag text, date_of_media timestamp,
        deleted_at timestamp);
    CREATE TABLE incident_media (
        incident_id int, media_url text, tag text, date_of_media timestamp,
        deleted_at timestamp);
"""
DAY = datetime(2020, 5, 1)


@skipUnless(connection.vendor == 'postgresql', 'reads a PostgreSQL database')
class ImportLegacyTests(BaseTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        db = connection.settings_dict
        cls.connect_args = {
            '--legacy-host': db['HOST'], '--legacy-port': db['PORT'],
            '--legacy-dbname': db['NAME'], '--legacy-user': db['USER'],
        }
        env = mock.patch.dict(os.environ, {
            'PGPASSWORD': db['PASSWORD'], 'PGOPTIONS': f'-c search_path={SCHEMA}'})
        env.start()
        cls.addClassCleanup(env.stop)
        cls.legacy = psycopg2.connect(
            host=db['HOST'], port=db['PORT'], dbname=db['NAME'], user=db['USER'])
        cls.legacy.autocommit = True
        cls.addClassCleanup(cls.legacy.close)

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser('import_admin')

    def setUp(self):
        self.execute(f'DROP SCHEMA IF EXISTS {SCHEMA} CASCADE; CREATE SCHEMA {SCHEMA}')
        self.addCleanup(self.execute, f'DROP SCHEMA IF EXISTS {SCHEMA} CASCADE')
        self.execute(TABLES)

    def execute(self, query, values=None):
        with self.legacy.cursor() as cursor:
            cursor.execute(query, values)
            return cursor.fetchone()[0] if cursor.description else None

    def add(self, table, **values):
        self.execute(
            sql.SQL('INSERT INTO {} ({}) VALUES ({})').format(
                sql.Identifier(table),
                sql.SQL(', ').join(map(sql.Identifier, values)),
                sql.SQL(', ').join(sql.Placeholder() * len(values))),
            list(values.values()))
        if table in ('victims', 'incidents'):
            return self.execute(f'SELECT max(id) FROM {table}')

    def victim(self, state='published', **values):
        victim_id = self.add('victims', **{'name': 'Test Person', 'country': 'Freedonia', **values})
        if state:
            self.add('reports', victim_id=victim_id, state=state, is_direct_testimony=True)
        return victim_id

    def run_import(self, *flags):
        out = StringIO()
        args = [f'{name}={value}' for name, value in self.connect_args.items()]
        call_command('import_legacy', *args, *flags, stdout=out)
        return out.getvalue()

    def assertNothingImported(self):
        for model in (Person, Report, Media, CaseCategory):
            self.assertEqual(model.objects.count(), 0, model)

    # Nobody is merged, nothing is dropped

    def test_namesakes_stay_separate_and_are_listed(self):
        first = self.victim(aliases='one')
        second = self.victim(aliases='two', name=' TEST  person', country='FREEDONIA')
        self.victim(name='Someone Else')
        out = self.run_import()
        self.assertEqual(Person.objects.count(), 3)
        self.assertEqual(
            set(Person.objects.filter(name__istartswith='test').values_list('aliases', flat=True)),
            {'one', 'two'})
        self.assertIn('Possible duplicate groups: 1', out)
        line = next(li for li in out.splitlines() if li.startswith('  Test Person (Freedonia):'))
        self.assertIn(f'legacy victim {first}', line)
        self.assertIn(f'legacy victim {second}', line)

    def test_equal_incidents_and_media_all_become_records(self):
        victim = self.victim()
        for _ in range(2):
            incident = self.add('incidents', victim_id=victim, date_of_incident=DAY)
            self.add('incident_media', incident_id=incident, media_url='https://a.example/1')
            self.add('victim_media', victim_id=victim, media_url='https://a.example/1')
        self.run_import()
        person = Person.objects.get()
        self.assertEqual(person.reports.count(), 2)
        self.assertEqual(Media.objects.count(), 4)
        for report in person.reports.all():
            self.assertEqual(report.media_files.count(), 1)

    def test_two_translations_do_not_split_a_person(self):
        victim = self.victim()
        self.add('victim_translations', victim_id=victim, about_the_victim='First text.')
        self.add('victim_translations', victim_id=victim, about_the_victim='Second text.')
        self.run_import()
        summary = Person.objects.get().summary_narrative
        self.assertIn('First text.', summary)
        self.assertIn('Second text.', summary)

    # Atomic, not repeatable by accident, honest dry run

    def test_error_leaves_nothing_behind(self):
        for _ in range(2):
            victim = self.victim()
            self.add('incidents', victim_id=victim, is_disappearance=True)
        self.add('victim_media', victim_id=victim, media_url='https://a.example/1')
        with mock.patch.object(Media.objects, 'create', side_effect=RuntimeError('boom')):
            with self.assertRaisesMessage(RuntimeError, 'boom'):
                self.run_import()
        self.assertNothingImported()

    def test_refuses_second_run_unless_allowed(self):
        self.victim()
        self.run_import()
        with self.assertRaisesMessage(CommandError, '--allow-existing'):
            self.run_import()
        self.assertEqual(Person.objects.count(), 1)
        out = self.run_import('--allow-existing')
        self.assertEqual(Person.objects.count(), 2)
        self.assertIn('already in the database', out)

    def test_dry_run_counts_are_true_and_nothing_is_saved(self):
        victim = self.victim(profile_image_url='https://a.example/face.jpg')
        self.victim(state='draft')
        incident = self.add('incidents', victim_id=victim, is_disappearance=True)
        self.add('incident_media', incident_id=incident, media_url='https://a.example/1')
        self.add('victim_media', victim_id=victim, media_url=None)

        def counts(out):
            return out[out.index('  Persons:'):]

        dry = self.run_import('--dry-run')
        self.assertNothingImported()
        real = self.run_import()
        self.assertEqual(counts(dry), counts(real))
        self.assertIn('Persons: 2 (1 published)', real)
        self.assertEqual(
            (Person.objects.count(), Report.objects.count(), Media.objects.count()), (2, 1, 2))
        self.assertIn('Reports: 1\n  Media: 2\n  Skipped rows: 1', real)

    def test_needs_a_superuser(self):
        User.objects.all().delete()
        with self.assertRaisesMessage(CommandError, 'superuser'):
            self.run_import()

    # Only what was published becomes public

    def test_only_published_cases_are_public(self):
        for state in ('published', 'draft', 'Published?', None):
            victim = self.victim(
                state=state, name=f'State {state}', profile_image_url='https://a.example/face')
            incident = self.add('incidents', victim_id=victim)
            for tag in ('documents', 'incidents', 'victim_external', 'new tag', None):
                url = f'https://a.example/{tag}'
                self.add('victim_media', victim_id=victim, media_url=url, tag=tag)
                self.add('incident_media', incident_id=incident, media_url=url, tag=tag)
        self.run_import()

        public = Person.objects.get(is_published=True)
        self.assertEqual(public.name, 'State published')
        self.assertEqual(Report.objects.get(is_private=False).person, public)
        self.assertEqual(
            set(public.media_files.filter(visibility='public').values_list('url', flat=True)),
            {'https://a.example/face', 'https://a.example/incidents',
             'https://a.example/victim_external'})
        hidden = Media.objects.exclude(person=public)
        self.assertEqual(hidden.count(), 33)
        self.assertEqual(set(hidden.values_list('visibility', flat=True)), {'restricted'})

    def test_contradicting_states_stay_private(self):
        victim = self.victim()
        self.add('reports', victim_id=victim, state='draft')
        self.run_import()
        self.assertFalse(Person.objects.get().is_published)

    def test_addresses_and_overflow_never_reach_public_fields(self):
        place, location, birthplace = ('SECRET last ' + 'x' * 600, 'SECRET home ' + 'y' * 600,
                                       'SECRET birth street 1')
        source = 'SECRET-SOURCE ' + 's' * 600
        victim = self.victim(state=None, last_seen_place=place, place_of_birth=birthplace)
        self.add('reports', victim_id=victim, state='published', discovery=source + ' END',
                 name_of_reporter='R' * 300)
        incident = self.add('incidents', victim_id=victim, location=location)
        self.add('incident_translations', incident_id=incident, narrative_of_incident='Taken.')
        self.run_import()

        person, report = Person.objects.get(), Report.objects.get()
        self.assertEqual((person.rough_location, report.rough_location), ('', ''))
        self.assertTrue(person.precise_location.startswith('SECRET last'))
        self.assertTrue(report.precise_location.startswith('SECRET home'))
        self.assertEqual(report.narrative, 'Taken.')
        for full in (place, location, birthplace, source + ' END', 'R' * 300):
            self.assertIn(full, person.medical_notes)

        response = self.client.get(f'/api/persons/{person.pk}/')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('SECRET ', response.content.decode())

    # No invented facts

    def test_unclear_values_are_not_interpreted(self):
        for status, health in (('injured', 'current'), ('abused', 'health'), ('All', 'All')):
            victim = self.victim(name=status, current_status=status, gender='x')
            self.add('victim_translations', victim_id=victim, health_status=health,
                     health_issues='Raw health text.', nationality='Freedonian')
        self.run_import()
        self.assertEqual(Person.objects.count(), 3)
        for person in Person.objects.all():
            self.assertEqual(
                (person.current_status, person.medical_status, person.ethnicity, person.gender),
                ('unknown', 'unknown', '', ''))
            self.assertEqual(person.categories.count(), 0)
        notes = Person.objects.get(name='injured'.title()).medical_notes
        self.assertEqual(notes, (
            'Raw health text.\n\n[Legacy] health status: current\n\n'
            '[Legacy] current status: injured\n\n[Legacy] gender: x\n\n'
            '[Legacy] nationality: Freedonian'))

    def test_exact_values_are_kept(self):
        victim = self.victim(
            current_status='released', gender='F', date_of_birth=DAY, last_seen_date=DAY)
        self.add('victim_translations', victim_id=victim, health_status='critical')
        self.add('incidents', victim_id=victim, is_disappearance=True, date_of_incident=DAY)
        self.run_import()
        person = Person.objects.get()
        self.assertEqual((person.current_status, person.medical_status, person.gender),
                         ('released', 'critical', 'F'))
        self.assertEqual((person.date_of_birth, person.last_known_date), (DAY.date(), DAY.date()))
        self.assertEqual(person.reports.get().date_start, DAY.date())
        self.assertEqual(person.categories.get().name, 'Enforced disappearance')
        self.assertEqual(person.medical_notes, '')

    # Missing and oversized values

    def test_missing_name_and_country(self):
        self.victim(name=None, country=None)
        self.victim(name='  ', country='')
        out = self.run_import()
        self.assertEqual(
            list(Person.objects.values_list('name', 'country')), [('Name not recorded', '')] * 2)
        self.assertIn('[Legacy] name: missing', Person.objects.first().medical_notes)
        self.assertIn('Possible duplicate groups: 0', out)

    def test_long_values_are_shortened_with_the_full_text_kept(self):
        values = {field: f'{field} ' + 'z' * 700
                  for field in ('name', 'legal_name', 'aliases', 'country')}
        self.victim(**values)
        self.run_import()
        person = Person.objects.get()
        for field, value in values.items():
            self.assertEqual(
                len(getattr(person, field)), Person._meta.get_field(field).max_length)
            self.assertIn(value, person.medical_notes)

    def test_unusable_media_addresses_are_reported_and_kept(self):
        victim = self.victim()
        long_url = 'https://a.example/' + 'u' * 1000
        for url in (long_url, 'javascript:alert(1)', '', None):
            self.add('victim_media', victim_id=victim, media_url=url)
        out = self.run_import()
        self.assertEqual(Media.objects.count(), 0)
        self.assertIn('Skipped rows: 4', out)
        self.assertIn(long_url, Person.objects.get().medical_notes)
        self.assertIn('javascript:alert(1)', Person.objects.get().medical_notes)

    def test_rows_of_missing_or_deleted_records_are_reported(self):
        deleted = self.victim(deleted_at=DAY)
        incident = self.add('incidents', victim_id=deleted)
        self.add('incident_media', incident_id=incident, media_url='https://a.example/1')
        self.add('victim_media', victim_id=None, media_url='https://a.example/1')
        out = self.run_import()
        self.assertEqual(Person.objects.count(), 0)
        self.assertIn('Skipped rows: 4', out)
        self.assertIn(f'incidents row {incident}: its victim_id {deleted} was not imported', out)

    def test_reporter_without_incident_is_kept_privately(self):
        victim = self.victim(state=None)
        self.add('reports', victim_id=victim, state='published', name_of_reporter='Rep Orter',
                 email_of_reporter='rep@example.org', discovery='A friend')
        self.run_import()
        notes = Person.objects.get().medical_notes
        for value in ('Rep Orter', 'rep@example.org', 'A friend'):
            self.assertIn(value, notes)

    # Connection

    def test_connection_is_read_only(self):
        with mock.patch.dict(import_legacy.QUERIES, {'victims': 'DELETE FROM victims'}):
            with self.assertRaisesMessage(CommandError, 'read-only transaction'):
                self.run_import()

    def connect_kwargs(self, *args):
        with mock.patch.object(
                import_legacy.psycopg2, 'connect', side_effect=psycopg2.OperationalError) as connect:
            with self.assertRaises(CommandError):
                call_command('import_legacy', *args, stdout=StringIO())
        return connect.call_args.kwargs

    def test_connection_options(self):
        self.assertEqual(self.connect_kwargs(), {'dsn': ''})  # PostgreSQL client defaults
        self.assertEqual(
            self.connect_kwargs('--legacy-host=h', '--legacy-dbname=d', '--legacy-user=u',
                                f'--passfile={__file__}'),
            {'host': 'h', 'dbname': 'd', 'user': 'u', 'passfile': __file__})

    def test_missing_passfile_is_an_error(self):
        with self.assertRaisesMessage(CommandError, 'Password file not found'):
            self.run_import('--passfile=/nonexistent/pgpass')
