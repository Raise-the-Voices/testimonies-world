"""What a visitor may learn about a case, given what the family answered."""

import itertools
import json
from datetime import date
from unittest import mock

from django.contrib.auth.models import Group, User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from cases import publication
from cases.models import (
    AuditLog, CaseCategory, CaseEvent, CaseUpdate, FamilyRelationship, Media, Person,
    Report, Source, Testimonial,
)
from testimonies.test_base import BaseTestCase

SECRETS = ('Zahrawi', 'Hidden Alias', 'Legalname', '1980-02-03', 'Tinsmith',
           'Qasrdistrict', 'Marjprovince', 'Freedonia', 'Oldmarket')


def user(name, group=None, **kwargs):
    account = User.objects.create_user(name, password='x', **kwargs)
    if group:
        account.groups.add(Group.objects.get_or_create(name=group)[0])
    return account


def make_case(**answers):
    values = dict(
        name='Samir Zahrawi', legal_name='Legalname', aliases='Hidden Alias',
        country='Freedonia', province='Marjprovince', district='Qasrdistrict',
        rough_location='Oldmarket', precise_location='Door 9', occupation='Tinsmith',
        date_of_birth=date(1980, 2, 3), current_status='detained', is_published=True,
        summary_narrative='Samir Zahrawi of Oldmarket.', public_summary='A man.')
    return Person.objects.create(**{**values, **answers})


class RuleParityTests(BaseTestCase):
    """`Publication` and the database conditions are one set of rules."""

    def test_every_combination_of_answers(self):
        fields = dict(
            is_published=(True, False),
            consent_public_publication=('', 'yes', 'no', 'pending'),
            public_identity_level=('', 'full', 'partial', 'anonymous'),
            public_location_level=('', 'province', 'district', 'city', 'do_not_disclose'),
            photograph_public=('', 'yes', 'no'),
            information_restricted_from_publication=(
                '', 'the exact Location', 'her NAME', 'any photo', 'other\nlocation, name'),
        )
        for field in ('public_identity_level', 'public_location_level'):
            self.assertEqual({value for value, _ in Person._meta.get_field(field).choices},
                             set(fields[field]) - {''})
        Person.objects.bulk_create(
            Person(name='A B', country='C', **dict(zip(fields, values)))
            for values in itertools.product(*fields.values()))
        Media.objects.bulk_create(
            Media(person=person, media_type=kind, url='https://a.example/')
            for person in Person.objects.all() for kind in ('photo', 'document'))

        def ids(condition):
            return set(Person.objects.filter(condition).values_list('pk', flat=True))

        public, named = ids(publication.public_q()), ids(publication.named_q())
        located, free = ids(publication.located_q()), ids(publication.free_text_q())
        shown = set(Media.objects.filter(publication.media_q('person__'))
                    .values_list('pk', flat=True))
        for person in Person.objects.prefetch_related('media_files'):
            case = publication.Publication(person)
            with self.subTest(person=person.__dict__):
                self.assertEqual(case.is_public, person.pk in public)
                self.assertEqual(case.named, person.pk in named)
                self.assertEqual(case.precision != 'withheld', person.pk in located)
                self.assertEqual(case.free_text, person.pk in free)
                for media in person.media_files.all():
                    self.assertEqual(case.shows_media(media), media.pk in shown)

    def test_internal_reports(self):
        person = make_case()
        for private, decision in itertools.product(
                (True, False), ('', 'do_not_publish', 'internal_only', 'approve_publication')):
            Report.objects.create(person=person, narrative='n', is_private=private,
                                  qc_review_decision=decision)
        internal = set(Report.objects.filter(publication.internal_report_q()))
        self.assertEqual(
            internal, {r for r in Report.objects.all() if publication.report_is_internal(r)})
        self.assertGreater(len(internal), 4)

    def test_every_model_field_is_decided(self):
        """A new column must be put on the public list on purpose."""
        never = {
            'legal_name', 'medical_notes', 'precise_location', 'current_status_source',
            'created_by', 'information_restricted_from_publication', 'duplicate_of',
            'case_received_by', 'consent_public_publication', 'final_review_notes',
            'profile_image_original'}
        self.assertFalse(never & publication.PUBLIC_PERSON_FIELDS)
        self.assertFalse(
            {'reporter_name', 'reporter_contact', 'precise_location', 'risk_level',
             'internal_notes', 'qc_review_decision', 'last_known_location',
             'alleged_detention_location', 'fir_number', 'case_number',
             'unverified_information_remaining'} & publication.PUBLIC_REPORT_FIELDS)


class RefusedTests(BaseTestCase):
    """Everything withheld at once, asked from every side."""

    def setUp(self):
        self.client = APIClient()
        self.case = make_case(
            public_identity_level='anonymous', public_location_level='do_not_disclose',
            photograph_public='no', authoritative_url='https://a.example/zahrawi')
        self.case.categories.add(CaseCategory.objects.create(name='Other'))
        self.relative = make_case(name='Open Relative', legal_name='', aliases='',
                                  country='Sylvania', province='', district='',
                                  rough_location='', occupation='', date_of_birth=None,
                                  summary_narrative='')
        self.relative.categories.set(self.case.categories.all())
        FamilyRelationship.objects.create(
            person_a=self.case, person_b=self.relative, relationship_type='parent',
            notes='Zahrawi family note')
        self.report = Report.objects.create(
            person=self.case, narrative='Zahrawi was taken', date_start=date(2026, 1, 1),
            rough_location='Oldmarket', incident_district='Qasrdistrict',
            incident_province='Marjprovince', place_of_abduction='Oldmarket 4',
            source_attribution='Zahrawi brother')
        Source.objects.create(report=self.report, source_attribution='Zahrawi cousin')
        Media.objects.create(person=self.case, media_type='photo', visibility='public',
                             url='https://a.example/zahrawi.jpg', description='Zahrawi')
        CaseUpdate.objects.create(person=self.case, update_date=date(2026, 1, 2))
        self.testimonial = Testimonial.objects.create(
            person=self.case, report=self.report, title='T', status='published',
            published_at='2026-01-01T00:00Z')

    URLS = (
        '/api/persons/', '/api/persons/{id}/', '/api/persons/{id}/card/',
        '/api/persons/watchdog/', '/api/persons/attention/', '/api/persons/statistics/',
        '/api/persons/countries/', '/api/persons/{id}/related/',
        '/api/persons/{other}/', '/api/persons/{other}/related/', '/api/relationships/',
        '/api/reports/', '/api/reports/{report}/', '/api/sources/', '/api/media/',
        '/api/testimonials/',
    )

    def answers(self, urls=URLS):
        for url in urls:
            url = url.format(id=self.case.pk, other=self.relative.pk, report=self.report.pk)
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            yield url, response.content.decode()

    def test_nothing_withheld_is_in_any_answer(self):
        for account in (None, user('nobody')):
            urls = self.URLS
            if account:
                self.client.force_login(account)
                urls += ('/api/dashboard/', '/api/activity/')
            for url, text in self.answers(urls):
                for secret in (*SECRETS, 'zahrawi', 'Zahrawi'):
                    self.assertNotIn(secret, text, url)

    def test_the_team_still_sees_it(self):
        self.client.force_login(user('vol', 'Volunteer'))
        data = self.client.get(f'/api/persons/{self.case.pk}/').json()
        self.assertEqual(data['name'], 'Samir Zahrawi')
        self.assertEqual(data['legal_name'], 'Legalname')
        self.assertIn('identity', data['withheld'])

    def test_search_filter_and_order_give_nothing_away(self):
        def ids(query):
            response = self.client.get(f'/api/persons/?{query}')
            self.assertEqual(response.status_code, 200, query)
            return [p['id'] for p in response.json()['results']]

        for query in ('search=Zahrawi', 'search=Hidden', 'search=Legalname',
                      'name=Zahrawi', 'country=Freedonia'):
            self.assertEqual(ids(query), [], query)
        for field in ('name', 'country'):
            before = ids(f'ordering={field}')
            Person.objects.filter(pk=self.case.pk).update(**{field: 'AAAA'})
            low = ids(f'ordering={field}')
            Person.objects.filter(pk=self.case.pk).update(**{field: 'zzzz'})
            self.assertEqual(before, low)
            self.assertEqual(low, ids(f'ordering={field}'))
        self.client.force_login(user('vol', 'Volunteer'))
        Person.objects.filter(pk=self.case.pk).update(name='Samir Zahrawi')
        self.assertEqual(ids('search=Zahrawi'), [self.case.pk])
        self.assertEqual(ids('search=Legalname'), [self.case.pk])

    def test_a_refused_portrait_is_not_mentioned(self):
        Person.objects.filter(pk=self.case.pk).update(profile_image='uploads/zahrawi.jpg')
        rows = [self.client.get(f'/api/persons/{self.case.pk}/').json(),
                *self.client.get('/api/persons/').json()['results'],
                *self.client.get('/api/persons/watchdog/').json()]
        for row in rows:
            for field in ('profile_image', 'profile_image_url'):
                self.assertIsNone(row.get(field))
        for url, text in self.answers():
            self.assertNotIn('zahrawi', text, url)

    def test_a_testimonial_does_not_point_to_the_case(self):
        data = self.client.get(f'/api/testimonials/{self.testimonial.pk}/').json()
        self.assertIsNone(data['linked_person_id'])
        self.assertIsNone(data['linked_report_id'])

    def test_consent_refused_means_not_public_at_all(self):
        Person.objects.filter(pk=self.case.pk).update(
            consent_public_publication='no', public_identity_level='')
        for url in (f'/api/persons/{self.case.pk}/', f'/api/persons/{self.case.pk}/card/',
                    f'/api/reports/{self.report.pk}/',
                    f'/api/testimonials/{self.testimonial.pk}/'):
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.assertEqual(self.client.get('/api/persons/').json()['count'], 1)
        self.assertEqual(self.client.get('/api/persons/statistics/').json()['total'], 1)
        self.client.force_login(user('nobody'))
        self.assertNotIn('Zahrawi', self.client.get('/api/activity/').content.decode())


class PartialAnswerTests(BaseTestCase):
    def setUp(self):
        self.client = APIClient()

    def get(self, person):
        return self.client.get(f'/api/persons/{person.pk}/').json()

    def test_blank_answers_show_the_case_but_no_team_fields(self):
        person = make_case(medical_notes='M', current_status_source='S', case_source_other='CR')
        data = self.get(person)
        for field, value in (('name', 'Samir Zahrawi'), ('country', 'Freedonia'),
                             ('rough_location', 'Oldmarket'), ('occupation', 'Tinsmith'),
                             ('summary_narrative', 'Samir Zahrawi of Oldmarket.')):
            self.assertEqual(data[field], value)
        self.assertLessEqual(set(data), publication.PUBLIC_PERSON_FIELDS)
        self.assertNotIn('legal_name', data)

    def test_partial_name_and_district(self):
        data = self.get(make_case(public_identity_level='partial', public_location_level='district'))
        self.assertEqual(data['name'], 'Samir Z.')
        self.assertEqual((data['district'], data['rough_location']), ('Qasrdistrict', ''))
        self.assertEqual((data['aliases'], data['date_of_birth']), ('', None))
        self.assertEqual(data['summary_narrative'], 'A man.')

    def test_public_report_has_only_public_fields(self):
        person = make_case()
        report = Report.objects.create(
            person=person, narrative='n', reporter_name='R', last_known_location='L',
            alleged_detention_location='A', internal_notes='I', risk_level='high')
        data = self.client.get(f'/api/reports/{report.pk}/').json()
        self.assertLessEqual(set(data), publication.PUBLIC_REPORT_FIELDS)

    def test_review_decision_hides_a_report_everywhere(self):
        person = make_case()
        report = Report.objects.create(
            person=person, narrative='Unsafe text', date_start=date(2026, 1, 1),
            abductors='Unsafe text', qc_review_decision='do_not_publish')
        Source.objects.create(report=report, narrative='Unsafe text')
        Media.objects.create(person=person, report=report, visibility='public',
                             media_type='document', url='https://a.example/unsafe')
        self.assertEqual(self.client.get(f'/api/reports/{report.pk}/').status_code, 404)
        for url in (f'/api/persons/{person.pk}/', f'/api/persons/{person.pk}/card/',
                    '/api/reports/', '/api/sources/', '/api/media/', '/api/persons/'):
            text = self.client.get(url).content.decode()
            self.assertNotIn('Unsafe', text)
            self.assertNotIn('unsafe', text)
            self.assertNotIn('2026-01-01', text)
        row = self.client.get('/api/persons/').json()['results'][0]
        self.assertEqual((row['report_count'], row['days_since_last_report']), (0, None))

    def test_a_report_names_its_case(self):
        named, partial, anonymous = (
            make_case(public_identity_level=level) for level in ('', 'partial', 'anonymous'))
        for person in (named, partial, anonymous):
            Report.objects.create(person=person, narrative='n')

        def names():
            with CaptureQueriesContext(connection) as queries:
                rows = self.client.get('/api/reports/').json()['results']
            return {r['person']: r['person_name'] for r in rows}, len(queries)

        found, few = names()
        self.assertEqual(found, {named.pk: 'Samir Zahrawi', partial.pk: 'Samir Z.',
                                 anonymous.pk: 'Identity withheld'})
        for _ in range(3):
            Report.objects.create(person=make_case(), narrative='n')
        self.assertEqual(names()[1], few)
        self.client.force_login(user('vol', 'Volunteer'))
        self.assertEqual(set(names()[0].values()), {'Samir Zahrawi'})

    def test_status_history_without_names_and_sources(self):
        person = make_case()
        worker = user('secret_worker')
        CaseEvent.objects.create(person=person, event_kind='status_change', created_by=worker,
                                 description='current_status: detained', source='Cousin Ali')
        CaseEvent.objects.create(person=person, event_kind='status_change', created_by=worker,
                                 description='current_status_source: Cousin Ali')
        history = self.get(person)['status_history']
        self.assertEqual(len(history), 1)
        text = json.dumps(history)
        self.assertNotIn('Cousin', text)
        self.assertNotIn('secret_worker', text)
        self.client.force_login(user('vol', 'Volunteer'))
        self.assertIn('Cousin', json.dumps(self.get(person)['status_history']))

    def test_hidden_testimonial_source_and_place(self):
        item = Testimonial.objects.create(
            title='T', status='published', published_at='2026-01-01T00:00Z',
            source_visibility='hidden', public_source_label='Brother', country='Freedonia',
            region='North', public_location_display='Oldmarket', location_visibility='hidden')
        url = f'/api/testimonials/{item.pk}/'
        data = self.client.get(url).json()
        self.assertEqual([data[f] for f in ('public_source_label', 'country', 'region',
                                            'public_location_display')], [''] * 4)
        Testimonial.objects.update(location_visibility='public_country')
        data = self.client.get(url).json()
        self.assertEqual((data['country'], data['region']), ('Freedonia', ''))

    def test_relationship_notes_are_for_the_team(self):
        a, b = make_case(), make_case(name='Other One')
        FamilyRelationship.objects.create(
            person_a=a, person_b=b, relationship_type='sibling', notes='N')
        row = self.client.get('/api/relationships/').json()['results'][0]
        self.assertNotIn('notes', row)


class AuditLabelTests(BaseTestCase):
    def setUp(self):
        self.client = APIClient()
        self.masked = make_case(public_identity_level='partial')
        self.draft = make_case(name='Draft Person', is_published=False)
        report = Report.objects.create(person=self.masked, narrative='n')
        hidden = Report.objects.create(person=self.masked, narrative='n', is_private=True)
        media = Media.objects.create(person=self.draft, url='https://a.example/',
                                     visibility='public')
        self.nobody = user('nobody')
        self.staff = user('boss', is_staff=True)
        for account in (self.nobody, self.staff):
            for kind, pk in (('person', self.masked.pk), ('person', self.draft.pk),
                             ('report', report.pk), ('report', hidden.pk),
                             ('media', media.pk),
                             ('person', 999999), ('contact', 1)):
                AuditLog.objects.create(user=account, action='viewed', target_type=kind,
                                        target_id=pk)

    def labels(self, rows):
        return {(r['target_type'], r['target_id'] == 999999, r['target_label']) for r in rows}

    def test_dashboard_labels_follow_the_masking_rules(self):
        self.client.force_login(self.nobody)
        rows = self.client.get('/api/dashboard/').json()['activity']
        self.assertEqual(self.labels(rows), {
            ('person', False, 'Samir Z.'), ('person', False, ''), ('report', False, 'Samir Z.'),
            ('report', False, ''), ('media', False, ''), ('person', True, ''), ('contact', False, '')})

    def test_audit_log_has_names_for_staff(self):
        self.client.force_login(self.staff)
        rows = self.client.get('/api/audit-logs/').json()['results']
        self.assertIn(('person', False, 'Draft Person'), self.labels(rows))
        self.assertIn(('media', False, 'Draft Person'), self.labels(rows))
        self.assertIn(('report', False, 'Samir Zahrawi'), self.labels(rows))
        self.assertEqual({r['user_name'] for r in rows}, {'nobody', 'boss'})
        detail = self.client.get(f'/api/audit-logs/{rows[0]["id"]}/').json()
        self.assertIn('target_label', detail)
        self.client.force_login(self.nobody)
        self.assertEqual(self.client.get('/api/audit-logs/').status_code, 403)

    def test_names_are_loaded_in_bulk(self):
        self.client.force_login(self.staff)
        self.client.get('/api/audit-logs/')
        with self.assertNumQueries(7):
            # session, user, count, page, and one query per kind of target
            self.client.get('/api/audit-logs/')


class ListTests(BaseTestCase):
    """Numbers and order of the public lists."""

    def setUp(self):
        self.client = APIClient()

    def test_statistics_equal_the_list(self):
        category = CaseCategory.objects.create(name='Other')
        for values in ({}, {'is_published': False}, {'consent_public_publication': 'no'},
                       {'public_location_level': 'do_not_disclose'}):
            make_case(**values).categories.add(category)
        data = self.client.get('/api/persons/statistics/').json()
        self.assertEqual(data['total'], self.client.get('/api/persons/').json()['count'])
        self.assertEqual(data['total'], 2)
        self.assertEqual([c[1] for c in data['by_country']], [1])
        self.assertEqual([c['count'] for c in data['by_category']], [2])
        self.client.force_login(user('vol', 'Volunteer'))
        self.assertEqual(self.client.get('/api/persons/statistics/').json()['total'], 4)

    def test_ended_cases_leave_every_open_list(self):
        for status in ('released', 'deceased', 'found_alive', 'found_dead', 'case_closed'):
            make_case(current_status=status)
        never = make_case(name='Never Reported')
        old, new = make_case(name='Old Report'), make_case(name='New Report')
        Report.objects.create(person=old, narrative='n', date_start=date(2020, 1, 1))
        Report.objects.create(person=new, narrative='n', date_start=date.today())
        order = [p['id'] for p in self.client.get('/api/persons/watchdog/').json()]
        self.assertEqual(order, [never.pk, old.pk, new.pk])
        entries = self.client.get('/api/persons/attention/').json()
        self.assertEqual([e['id'] for e in entries['entries']], [never.pk, old.pk, new.pk])
        self.client.force_login(user('vol', 'Volunteer'))
        self.assertEqual(
            self.client.get('/api/dashboard/').json()['summary']['stale_cases'], 2)

    def test_undated_and_future_reports(self):
        person = make_case()
        Report.objects.create(person=person, narrative='n')
        url = f'/api/persons/{person.pk}/'
        self.assertIsNone(self.client.get(url).json()['days_since_last_report'])
        Report.objects.create(person=person, narrative='n', date_start=date(2999, 1, 1))
        self.assertEqual(self.client.get(url).json()['days_since_last_report'], 0)

    def test_search_puts_the_best_match_first(self):
        make_case(name='Ali Sami Hassan')
        exact = make_case(name='Ali Sami')
        newest = make_case(name='Zaid', aliases='')
        for _ in range(2):
            make_case(name='Big Ali Sami Family')
        names = [p['name'] for p in self.client.get(
            '/api/persons/?search=ali sami').json()['results']]
        self.assertEqual(names[0], exact.name)
        self.assertNotIn(newest.name, names)
        by_name = [p['name'] for p in self.client.get(
            '/api/persons/?search=ali sami&ordering=-name').json()['results']]
        self.assertEqual(by_name, sorted(by_name, reverse=True))
        make_case(name='李明')
        self.assertEqual(self.client.get('/api/persons/?search=李明').json()['count'], 1)
        self.assertEqual(self.client.get('/api/persons/?search=李').json()['count'], 0)

    def test_countries_are_one_spelling(self):
        person = make_case(country='united states of  america')
        self.assertEqual(person.country, 'USA')
        old = make_case()
        Person.objects.filter(pk=old.pk).update(country='U.S.')
        for wanted in ('usa', 'United States', 'US'):
            self.assertEqual(self.client.get(f'/api/persons/?country={wanted}').json()['count'], 2)
        self.assertEqual(self.client.get('/api/persons/statistics/').json()['by_country'],
                         [['USA', 2]])

    def test_attention_and_activity_do_not_ask_per_row(self):
        def fill(number):
            for n in range(number):
                person = make_case(created_by=user(f'u{Person.objects.count()}'))
                report = Report.objects.create(person=person, narrative='n',
                                               created_by=person.created_by)
                Media.objects.create(person=person, report=report, url='https://a.example/')
                CaseUpdate.objects.create(person=person, update_date=date.today())

        def cost(url):
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(url).status_code, 200)
            return len(queries)

        self.client.force_login(user('vol', 'Volunteer'))
        urls = ('/api/persons/attention/', '/api/activity/', '/api/dashboard/',
                '/api/persons/', '/api/persons/watchdog/', '/api/reports/', '/api/media/')
        fill(2)
        for url in urls:
            self.client.get(url)
        few = [cost(url) for url in urls]
        fill(4)
        self.assertEqual([cost(url) for url in urls], few)

    def test_attention_is_capped(self):
        for _ in range(3):
            make_case()
        with mock.patch('cases.attention.MAX_LIMIT', 2):
            for query in ('', '?limit=99999999999999999999999', '?limit=x', '?limit=-1'):
                data = self.client.get(f'/api/persons/attention/{query}').json()
                self.assertEqual((data['count'], len(data['entries'])), (3, 2))


class ActivityTests(BaseTestCase):
    def test_no_volunteer_names_without_a_role_and_no_odd_rows(self):
        worker = user('worker')
        make_case(created_by=worker)
        Testimonial.objects.create(title='T', status='published', published_at=None)
        client = APIClient()
        client.force_login(user('nobody'))
        response = client.get('/api/activity/')
        self.assertEqual(response.status_code, 200)
        entry = response.json()['entries'][0]
        self.assertEqual((entry['title'], entry['actor_name']), ('Raise the Voices', None))
        client.force_login(user('vol', 'Volunteer'))
        self.assertEqual(client.get('/api/activity/').json()['entries'][0]['actor_name'], 'worker')
