"""What each role can READ through the API.

Password sign-up is open to anyone, so being signed in proves nothing.
'member' is an account with no role: it must see exactly what an
anonymous visitor sees. The write gates have their own tests.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import override_settings

from casework.models import CaseworkRecord
from contacts.models import Contact
from rest_framework.test import APITestCase

from .models import FamilyRelationship, Media, Person, Report, Source, Testimonial


class RoleVisibilityTests(APITestCase):
    PUBLIC_ROLES = ('anonymous', 'member')
    TEAM_ROLES = ('volunteer', 'advocate', 'staff')

    @classmethod
    def setUpTestData(cls):
        create = get_user_model().objects.create_user
        cls.users = {name: create(name) for name in ('member', 'volunteer', 'advocate')}
        cls.users['staff'] = create('staff', is_staff=True)
        for name in ('Volunteer', 'Advocate'):
            group, _ = Group.objects.get_or_create(name=name)
            cls.users[name.lower()].groups.add(group)

        cls.person = Person.objects.create(
            name='Published Person', country='X',
            medical_notes='private-medical', precise_location='private-place')
        cls.hidden = Person.objects.create(
            name='Hidden Person', country='X', is_published=False)
        cls.report = Report.objects.create(
            person=cls.person, narrative='public report',
            reporter_name='private-reporter', reporter_contact='private-contact',
            precise_location='private-place')
        cls.private_report = Report.objects.create(
            person=cls.person, narrative='private-report', is_private=True)
        cls.hidden_report = Report.objects.create(
            person=cls.hidden, narrative='hidden person report')
        Source.objects.create(report=cls.report, is_private=True)
        Source.objects.create(report=cls.hidden_report)
        for visibility in ('public', 'restricted', 'sensitive'):
            Media.objects.create(
                url=f'https://example.test/{visibility}', person=cls.person,
                report=cls.report, visibility=visibility)
        Media.objects.create(url='https://example.test/of-private-report',
                             person=cls.person, report=cls.private_report)
        Media.objects.create(url='https://example.test/of-hidden-person',
                             person=cls.hidden)
        Media.objects.create(url='https://example.test/of-hidden-report',
                             report=cls.hidden_report)
        FamilyRelationship.objects.create(
            person_a=cls.person, person_b=cls.hidden, relationship_type='sibling')
        Contact.objects.create(name='private-witness', phone='1')
        CaseworkRecord.objects.create(description='private-casework', date='2026-01-01')

    def setUp(self):
        cache.clear()

    def as_role(self, role):
        self.client.force_authenticate(None)
        self.client.logout()
        if role != 'anonymous':
            self.client.force_login(self.users[role])

    def get(self, path, status=200, **kwargs):
        response = self.client.get(path, **kwargs)
        self.assertEqual(response.status_code, status, path)
        return response

    def names(self, items):
        return {m['url'].rsplit('/', 1)[1] for m in items}

    def test_public_roles_never_see_private_data(self):
        paths = (
            '/api/persons/', f'/api/persons/{self.person.id}/',
            f'/api/persons/{self.person.id}/related/',
            '/api/persons/?search=Hidden', '/api/persons/watchdog/',
            '/api/persons/countries/', '/api/reports/',
            f'/api/reports/{self.report.id}/', '/api/relationships/',
        )
        for role in self.PUBLIC_ROLES:
            self.as_role(role)
            for path in paths:
                with self.subTest(role=role, path=path):
                    body = self.get(path).content.decode()
                    self.assertNotIn('private-', body)
                    self.assertNotIn('Hidden Person', body)
            for path in (f'/api/persons/{self.hidden.id}/',
                         f'/api/reports/{self.private_report.id}/',
                         f'/api/reports/{self.hidden_report.id}/'):
                with self.subTest(role=role, path=path):
                    self.get(path, 404)
            with self.subTest(role=role, path='sources'):
                self.assertEqual(self.get('/api/sources/').json()['count'], 0)

    def test_dashboard_and_activity_hide_private_data_from_members(self):
        self.as_role('member')
        for path in ('/api/dashboard/', '/api/activity/', '/api/persons/attention/'):
            with self.subTest(path=path):
                body = self.client.get(path).content.decode()
                self.assertNotIn('Hidden Person', body)
                self.assertNotIn('private-', body)

    @override_settings(STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        # The manifest storage needs collectstatic to have run first.
        'staticfiles': {
            'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    })
    def test_filter_forms_do_not_list_hidden_records(self):
        for role in self.PUBLIC_ROLES:
            self.as_role(role)
            for path in ('/api/reports/', '/api/media/', '/api/sources/',
                         '/api/relationships/'):
                with self.subTest(role=role, path=path):
                    page = self.get(path, HTTP_ACCEPT='text/html').content.decode()
                    self.assertNotIn('Hidden Person', page)

    def test_team_sees_private_data(self):
        for role in self.TEAM_ROLES:
            self.as_role(role)
            with self.subTest(role=role):
                detail = self.get(f'/api/persons/{self.person.id}/').json()
                self.assertEqual(detail['medical_notes'], 'private-medical')
                self.assertEqual(len(detail['reports']), 2)
                report = self.get(f'/api/reports/{self.report.id}/').json()
                self.assertEqual(report['reporter_name'], 'private-reporter')
                self.get(f'/api/persons/{self.hidden.id}/')
                self.assertEqual(self.get('/api/sources/').json()['count'], 2)
                self.assertEqual(self.get('/api/relationships/').json()['count'], 1)

    def test_media_tiers_everywhere(self):
        volunteer = {'public', 'restricted', 'of-private-report'}
        expected = {
            'anonymous': {'public'}, 'member': {'public'}, 'volunteer': volunteer,
            'advocate': volunteer | {'sensitive'}, 'staff': volunteer | {'sensitive'},
        }
        for role, allowed in expected.items():
            self.as_role(role)
            detail = self.get(f'/api/persons/{self.person.id}/').json()
            reports = self.get(f'/api/reports/?person={self.person.id}').json()['results']
            listed = self.get('/api/media/').json()['results']
            hidden = set() if role in self.PUBLIC_ROLES else {
                'of-hidden-person', 'of-hidden-report'}
            with self.subTest(role=role, where='person'):
                self.assertEqual(self.names(detail['media_files']), allowed)
            with self.subTest(role=role, where='person reports'):
                self.assertEqual(self.names(
                    m for r in detail['reports'] for m in r['media_files']), allowed)
            with self.subTest(role=role, where='reports'):
                self.assertEqual(self.names(
                    m for r in reports for m in r['media_files']), allowed)
            with self.subTest(role=role, where='media'):
                self.assertEqual(self.names(listed), allowed | hidden)

    def test_private_sources_not_nested_for_public(self):
        for role in self.PUBLIC_ROLES:
            self.as_role(role)
            with self.subTest(role=role):
                report = self.get(f'/api/reports/{self.report.id}/').json()
                self.assertEqual(report.get('sources', []), [])

    def test_testimonial_review_details_are_for_the_team_and_the_author(self):
        row = Testimonial.objects.create(
            person=self.person, summary='s', narrative='n', status='published',
            review_notes='private-notes', created_by=self.users['advocate'])
        for role in ('anonymous', 'member', 'volunteer', 'advocate', 'staff'):
            with self.subTest(role=role):
                self.as_role(role)
                data = self.get(f'/api/testimonials/{row.pk}/').json()
                self.assertEqual('review_notes' in data, role in self.TEAM_ROLES)
        Testimonial.objects.filter(pk=row.pk).update(created_by=self.users['member'])
        self.as_role('member')
        self.assertIn('review_notes', self.get(f'/api/testimonials/{row.pk}/').json())

    def test_file_download_follows_the_same_rule(self):
        # Rows only: an allowed request gets past the gate to a 404.
        cases = {
            'gate-open.jpg': {'person': self.person},
            'gate-of-hidden.jpg': {'person': self.hidden},
            'gate-of-private.jpg': {'report': self.private_report},
            'gate-restricted.jpg': {'person': self.person, 'visibility': 'restricted'},
        }
        for name, fields in cases.items():
            Media.objects.create(file=f'uploads/{name}', **fields)
        for role in ('member', 'volunteer', 'advocate', 'staff'):
            self.as_role(role)
            for name in cases:
                blocked = role == 'member' and name != 'gate-open.jpg'
                with self.subTest(role=role, name=name):
                    self.get(f'/media/uploads/{name}', 403 if blocked else 404)

    def test_only_roles_can_write_testimonials(self):
        body = {'title': 't', 'summary': 's', 'narrative': 'n'}
        own = Testimonial.objects.create(
            title='Own draft', summary='s', narrative='n', status='draft',
            created_by=self.users['member'])
        for role in ('anonymous', 'member'):
            self.as_role(role)
            with self.subTest(role=role):
                for response in (
                    self.client.post('/api/testimonials/', body, format='json'),
                    self.client.patch(f'/api/testimonials/{own.pk}/', {'title': 'x'}, format='json'),
                    self.client.post(f'/api/testimonials/{own.pk}/submit/', {}, format='json'),
                ):
                    self.assertEqual(response.status_code, 403)
        for role in self.TEAM_ROLES:
            self.as_role(role)
            with self.subTest(role=role):
                response = self.client.post('/api/testimonials/', body, format='json')
                self.assertEqual(response.status_code, 201)
