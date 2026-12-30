"""Writes that must be whole, simultaneous edits, limits and wrong input."""

import json
import os
import re
import subprocess
import sys
import threading
from datetime import date
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client, RequestFactory, TransactionTestCase, override_settings
from django.test.utils import override_script_prefix
from rest_framework.test import APIClient

from cases import adoption, throttles
from cases.audit import client_ip
from cases.models import (
    AuditLog, CaseAdoption, FamilyRelationship, Media, Person, Report, Source, Testimonial,
)
from cases.test_stored_files import picture
from cases.views import PersonViewSet
from casework.models import CaseworkRecord
from contacts.models import Contact
from testimonies.test_base import BaseTestCase


def user(name, group=None, **kwargs):
    account = User.objects.create_user(name, password='x', **kwargs)
    if group:
        account.groups.add(Group.objects.get_or_create(name=group)[0])
    return account


class FirstReportTests(BaseTestCase):
    """POST /api/persons/ with the first report in it."""

    REPORT = {'narrative': 'Taken & held', 'source_type': 'firsthand',
              'sources': [{'source_type': 'firsthand', 'source_attribution': 'S'}]}

    def setUp(self):
        self.client = APIClient()
        self.volunteer = user('vol', 'Volunteer')
        self.client.force_login(self.volunteer)

    def post(self, report, **options):
        return self.client.post(
            '/api/persons/', {'name': 'N', 'country': 'C', 'report': report}, **options)

    def test_both_are_saved(self):
        response = self.post(self.REPORT, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        report = Report.objects.get(pk=response.json()['report_id'])
        self.assertEqual((report.person_id, report.created_by), (response.json()['id'], self.volunteer))
        self.assertEqual(report.narrative, 'Taken & held')
        self.assertEqual(report.sources.count(), 1)
        self.assertTrue(AuditLog.objects.filter(target_type='report', target_id=report.pk).exists())

    def test_in_a_form_with_a_photo(self):
        response = self.client.post('/api/persons/', {
            'name': 'N', 'country': 'C', 'report': json.dumps(self.REPORT),
            'profile_image': SimpleUploadedFile('a.jpg', picture()),
        }, format='multipart')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Report.objects.get().sources.count(), 1)

    def test_nothing_is_saved_when_the_report_is_wrong(self):
        for report in ({'narrative': ''}, {'source_type': 'x', 'narrative': 'n'}, [1]):
            response = self.post(report, format='json')
            self.assertEqual(response.status_code, 400)
            self.assertIn('report', response.json())
        response = self.post('{broken', format='multipart')
        self.assertEqual(response.status_code, 400)
        with mock.patch.object(Source.objects, 'bulk_create', side_effect=RuntimeError), \
                mock.patch.object(Source.objects, 'create', side_effect=RuntimeError):
            self.client.raise_request_exception = False
            self.assertEqual(self.post(self.REPORT, format='json').status_code, 500)
        self.assertEqual((Person.objects.count(), Report.objects.count()), (0, 0))

    def test_publishing_choice_in_forms_and_json(self):
        """No answer: published, as before. An explicit no is respected."""
        for style in ('json', 'multipart'):
            for answer, expected in (({}, True), ({'is_published': False}, False)):
                response = self.client.post(
                    '/api/persons/', {'name': 'N', 'country': 'C', **answer}, format=style)
                self.assertEqual(response.json()['is_published'], expected, (style, answer))

    def test_the_form_finds_a_case_whose_answer_was_lost(self):
        """The submit page looks by name, newest first, then compares both texts."""
        Person.objects.create(name='李四', country='C')
        for name in ('李', "O'Neil & <Sons>", 'علي  حسن'):
            sent = self.client.post('/api/persons/', {
                'name': name, 'country': 'C', 'is_published': False,
                'public_identity_level': 'anonymous', 'consent_public_publication': 'no',
                'report': {**self.REPORT, 'narrative': 'Line\nTwo & <b>', 'is_private': True},
            }, format='json').json()
            rows = self.client.get(
                '/api/persons/', {'name': name, 'ordering': '-created_at'}).json()['results']
            self.assertEqual((rows[0]['id'], rows[0]['name']), (sent['id'], name))
            reports = self.client.get(f'/api/persons/{sent["id"]}/').json()['reports']
            self.assertEqual([(r['id'], r['narrative']) for r in reports],
                             [(sent['report_id'], 'Line\nTwo & <b>')])

    def test_without_a_report_as_before(self):
        response = self.client.post('/api/persons/', {'name': 'N', 'country': 'C'}, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.json()['report_id'])
        response = self.client.patch(
            f'/api/persons/{response.json()["id"]}/', {'report': self.REPORT}, format='json')
        self.assertEqual(response.status_code, 400)


class WrongInputTests(BaseTestCase):
    """Each of these used to be a server error."""

    def setUp(self):
        self.client = APIClient()
        self.client.force_login(user('boss', is_staff=True))
        self.person = Person.objects.create(name='A', country='C')
        self.other = Person.objects.create(name='B', country='C')

    def test_reading(self):
        contact = Contact.objects.create(name='X')
        for url, status in (
            ('/api/persons/?search=%00abc', 400),
            ('/api/persons/?stale=99999999999', 200),
            ('/api/persons/statistics/?created_since=2026-13-45', 400),
            ('/api/persons/attention/?limit=99999999999999999999', 200),
            ('/api/casework/999999/', 404), ('/api/casework/abc/', 404),
            ('/api/disappearance-files/²/', 404), ('/api/persons/²/', 404),
            (f'/api/contacts/{contact.pk}/', 200),
            ('/media/%00', 404),
        ):
            for header in ({}, {'HTTP_X_FORWARDED_FOR': 'not an address'},
                           {'HTTP_X_FORWARDED_FOR': 'x' * 300 + ', 1.2.3.4'}):
                self.assertEqual(self.client.get(url, **header).status_code, status, url)

    def test_writing(self):
        report = Report.objects.create(person=self.person, narrative='n')
        link = FamilyRelationship.objects.create(
            person_a=self.person, person_b=self.other, relationship_type='sibling')
        text = Testimonial.objects.create(title='T', status='under_review')
        for method, url, data, status in (
            ('patch', f'/api/reports/{report.pk}/', {'sources': []}, 400),
            ('patch', f'/api/relationships/{link.pk}/', {'person_b': self.person.pk}, 400),
            ('patch', f'/api/relationships/{link.pk}/', {'notes': 'new'}, 200),
            ('post', f'/api/testimonials/{text.pk}/approve/', {'review_notes': ['a']}, 400),
            ('patch', '/api/persons/²/', {'name': 'x'}, 404),
            ('patch', '/api/media/abc/', {'description': 'x'}, 404),
        ):
            response = getattr(self.client, method)(url, data, format='json')
            self.assertEqual(response.status_code, status, (url, response.content))


class RoleTests(BaseTestCase):
    def setUp(self):
        self.client = APIClient()

    def test_published_testimonials_for_an_account_without_a_role(self):
        Testimonial.objects.create(title='T', status='published')
        Testimonial.objects.create(title='D', status='draft')
        for account in (user('nobody'), user('vol', 'Volunteer')):
            self.client.force_login(account)
            data = self.client.get('/api/testimonials/?status=published').json()
            self.assertEqual([t['title'] for t in data['results']], ['T'])
            data = self.client.get('/api/testimonials/?status=draft').json()
            self.assertEqual(data['count'], 0)

    def test_an_author_cannot_change_what_is_being_reviewed(self):
        author = user('vol', 'Volunteer')
        item = Testimonial.objects.create(title='T', status='draft', created_by=author)
        url = f'/api/testimonials/{item.pk}/'
        self.client.force_login(author)
        self.assertEqual(self.client.patch(url, {'title': 'U'}, format='json').status_code, 200)
        self.client.post(f'{url}submit/')
        self.assertEqual(self.client.patch(url, {'title': 'V'}, format='json').status_code, 403)
        self.client.force_login(user('adv', 'Advocate'))
        self.assertEqual(self.client.patch(url, {'title': 'V'}, format='json').status_code, 200)

    def test_internal_changes_name_the_fields(self):
        self.client.force_login(user('adv', 'Advocate'))
        report = Report.objects.create(
            person=Person.objects.create(name='A', country='C'), narrative='n')
        self.client.patch(f'/api/reports/{report.pk}/internal/',
                          {'internal_notes': 'x'}, format='json')
        self.assertEqual(AuditLog.objects.get().details, 'updated fields: internal_notes')

    def test_private_lists_are_logged(self):
        self.client.force_login(user('adv', 'Advocate'))
        contact = Contact.objects.create(name='X')
        record = CaseworkRecord.objects.create(description='d', date=date(2026, 1, 1))
        person = Person.objects.create(name='A', country='C')
        private = Report.objects.create(person=person, narrative='n', is_private=True)
        Report.objects.create(person=person, narrative='n')
        for name in ('contacts', 'casework', 'reports', 'persons'):
            self.client.get(f'/api/{name}/')
        self.assertEqual(
            list(AuditLog.objects.order_by('pk').values_list('target_type', 'details')),
            [('contact', f'list: {contact.pk}'), ('casework', f'list: {record.pk}'),
             ('report', f'list: {private.pk}')])


class AddressTests(BaseTestCase):
    def ip(self, forwarded=None):
        extra = {} if forwarded is None else {'HTTP_X_FORWARDED_FOR': forwarded}
        return client_ip(RequestFactory().get('/', REMOTE_ADDR='127.0.0.1', **extra))

    def test_only_our_proxies_are_believed(self):
        self.assertEqual(self.ip('6.6.6.6, 203.0.113.7, 10.0.0.2'), '203.0.113.7')
        for odd in (None, '', '6.6.6.6', 'x, 10.0.0.2', ',,'):
            self.assertEqual(self.ip(odd), '127.0.0.1')
        with override_settings(TRUSTED_PROXY_COUNT=0):
            self.assertEqual(self.ip('6.6.6.6, 7.7.7.7'), '127.0.0.1')

    def test_a_visitor_address_is_not_kept(self):
        person = Person.objects.create(name='A', country='C', is_published=True)
        client = APIClient()
        client.get(f'/api/persons/{person.pk}/')
        self.assertIsNone(AuditLog.objects.get().ip_address)
        client.force_login(user('vol', 'Volunteer'))
        client.get(f'/api/persons/{person.pk}/')
        self.assertEqual(AuditLog.objects.latest('pk').ip_address, '127.0.0.1')

    @override_settings(PROXY_COUNT_CONFIRMED=False)
    def test_visitors_do_not_share_a_limit_while_the_proxies_are_unknown(self):
        # Two visitors behind one more proxy than the default expects.
        with mock.patch.object(throttles.VisitorThrottle, 'get_rate', return_value='1/min'):
            with mock.patch.object(PersonViewSet, 'throttle_classes', [throttles.VisitorThrottle]):
                codes = [APIClient().get(
                    '/api/persons/',
                    HTTP_X_FORWARDED_FOR=f'203.0.113.{n}, 198.51.100.9, 10.0.0.2').status_code
                    for n in (7, 8, 7)]
        self.assertEqual(codes, [200, 200, 429])

    @override_settings(PROXY_COUNT_CONFIRMED=True)
    def test_a_forged_header_does_not_reset_the_limit(self):
        with mock.patch.object(throttles.VisitorThrottle, 'get_rate', return_value='2/min'):
            throttle = [throttles.VisitorThrottle, throttles.ActionScopedThrottle]
            with mock.patch.object(PersonViewSet, 'throttle_classes', throttle):
                codes = [APIClient().get(
                    '/api/persons/',
                    HTTP_X_FORWARDED_FOR=f'9.9.9.{n}, 203.0.113.7, 10.0.0.2').status_code
                    for n in range(3)]
                other = APIClient().get(
                    '/api/persons/', HTTP_X_FORWARDED_FOR='203.0.113.8, 10.0.0.2')
        self.assertEqual(codes, [200, 200, 429])
        self.assertEqual(other.status_code, 200)

    def test_views_keep_the_general_limits(self):
        """Read in a fresh process: the limits are off while testing."""
        code = ('import django; django.setup(); from cases.throttles import WITH_ACTION_LIMITS as w;'
                'from testimonies.urls import router;'
                'print([c.__name__ for c in w], {v.throttle_classes == w for _, v, _ in router.registry'
                ' if hasattr(v, "throttle_scopes")})')
        result = subprocess.run(
            [sys.executable, '-c', code], capture_output=True, text=True, timeout=60,
            env={**os.environ, 'USE_SQLITE': 'True', 'USE_POSTGRES_FOR_TESTS': 'False',
                 'DJANGO_SECRET_KEY': 'x', 'DEBUG': 'False',
                 'DJANGO_SETTINGS_MODULE': 'testimonies.settings'})
        self.assertIn("['VisitorThrottle', 'SignedInThrottle', 'ActionScopedThrottle'] {True}",
                      result.stdout, result.stderr)


class PageTests(BaseTestCase):
    def test_personal_answers_are_not_stored(self):
        person = Person.objects.create(name='A', country='C', is_published=True)
        client = Client()
        url = f'/api/persons/{person.pk}/'
        self.assertNotIn('Cache-Control', client.get(url))
        for page in ('/accounts/login/', '/api/session/'):
            self.assertIn('no-store', client.get(page)['Cache-Control'])
        client.force_login(user('vol', 'Volunteer'))
        self.assertIn('no-store', client.get(url)['Cache-Control'])
        self.assertIn('id', client.get('/api/session/').json())

    @override_script_prefix('/testimonies/')  # the test client does not set it
    def test_admin_uses_the_limited_login_page(self):
        client = Client()
        response = client.get('/admin/login/?next=/testimonies/admin/')
        self.assertEqual(response.status_code, 302)
        self.assertRegex(response['Location'], '^/testimonies/accounts/login/[?]next=')
        user('boss', is_staff=True)
        response = client.post('/admin/login/', {'username': 'boss', 'password': 'x'})
        self.assertEqual(response.status_code, 302)
        self.assertNotIn('_auth_user_id', client.session)

    def test_an_account_that_is_not_staff_gets_no_admin(self):
        client = Client()
        client.force_login(user('vol', 'Volunteer'))
        response = client.get('/admin/', follow=True)
        self.assertEqual(response.status_code, 403)

    def test_the_link_after_signing_out_stays_here(self):
        for target, shown in (('/testimonies/persons/', True), ('//evil.example/', False),
                              ('https://evil.example/', False), ('javascript:alert(1)', False),
                              ('/\\evil.example', False)):
            response = Client().get('/logout/done/', {'next': target})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(f'href="{target}"' in response.content.decode(), shown, target)

    def test_no_old_message_after_signing_out(self):
        user('ann')
        client = Client()
        client.post('/accounts/login/', {'login': 'ann', 'password': 'x'})
        self.assertIn('_auth_user_id', client.session)
        client.post('/accounts/logout/')
        for page in ('/logout/done/', '/accounts/login/'):
            self.assertNotContains(client.get(page), 'igned in as')
            self.assertNotContains(client.get(page), 'auth-messages')

    def test_account_pages_ask_no_other_server(self):
        for page in ('login', 'signup', 'password/reset', 'logout'):
            text = Client().get(f'/accounts/{page}/', follow=True).content.decode()
            self.assertNotRegex(text, r'<(link|script|img)[^>]+(href|src)="(https?:)?//')
        sheet = Path(settings.BASE_DIR, 'testimonies/static/auth/auth.css')
        for name in re.findall(r"url\('([^']+)'\)", sheet.read_text()):
            self.assertTrue((sheet.parent / name).is_file(), name)

    def test_health_check_keeps_the_reason_to_itself(self):
        with mock.patch('testimonies.healthz.connection') as broken, \
                self.assertLogs('testimonies.healthz', 'ERROR') as log:
            broken.cursor.side_effect = RuntimeError('password for db-host-7 failed')
            response = Client().get('/healthz')
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('db-host-7', response.content.decode())
        self.assertIn('db-host-7', log.output[0])

    def test_the_old_debug_list_is_gone(self):
        client = Client()
        client.force_login(user('boss', is_staff=True))
        self.assertEqual(client.get('/api/debug/recent-persons/').status_code, 404)


@skipUnless(connection.vendor == 'postgresql', 'SQLite has no row locks')
class SimultaneousTests(TransactionTestCase):
    """Two requests at the same moment."""

    def setUp(self):
        cache.clear()
        self.boss = user('boss', is_staff=True)
        self.person = Person.objects.create(name='A', country='C', is_published=True)
        self.other = Person.objects.create(name='B', country='C')

    def together(self, *calls):
        """Run the calls at once; returns their results in order."""
        gate, results = threading.Barrier(len(calls)), [None] * len(calls)

        def run(place, call):
            try:
                client = APIClient(raise_request_exception=False)
                client.force_login(self.boss)
                gate.wait(10)
                results[place] = call(client)
            finally:
                connection.close()

        threads = [threading.Thread(target=run, args=item) for item in enumerate(calls)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        return results

    def test_edits_of_different_fields_are_both_kept(self):
        report = Report.objects.create(person=self.person, narrative='n')
        media = Media.objects.create(person=self.person, url='https://a.example/')
        contact = Contact.objects.create(name='X')
        for url, row, first, second in (
            (f'/api/persons/{self.person.pk}/', self.person,
             ('name', 'New'), ('occupation', 'Smith')),
            (f'/api/reports/{report.pk}/', report,
             ('narrative', 'New'), ('abductors', 'Men')),
            (f'/api/media/{media.pk}/', media,
             ('description', 'New'), ('visibility', 'sensitive')),
            (f'/api/contacts/{contact.pk}/', contact, ('name', 'New'), ('notes', 'N')),
        ):
            for n in range(3):
                values = [(name, value if name == 'visibility' else f'{value}{n}')
                          for name, value in (first, second)]
                answers = self.together(*(
                    lambda c, v=v: c.patch(url, dict([v]), format='json').status_code
                    for v in values))
                self.assertEqual(answers, [200, 200], url)
                row.refresh_from_db()
                for name, value in values:
                    self.assertEqual(getattr(row, name), value)

    def test_the_same_link_twice(self):
        def link(a, b):
            return lambda client: client.post('/api/relationships/', {
                'person_a': a.pk, 'person_b': b.pk, 'relationship_type': 'sibling',
            }, format='json').status_code

        for calls in ((link(self.person, self.other), link(self.person, self.other)),
                      (link(self.person, self.other), link(self.other, self.person))):
            self.assertEqual(sorted(self.together(*calls)), [201, 400])
            FamilyRelationship.objects.all().delete()

    def test_unpublishing_while_a_photo_is_added(self):
        def upload(client):
            return client.post('/api/media/', {
                'person': self.person.pk, 'media_type': 'photo', 'visibility': 'public',
                'file': SimpleUploadedFile('a.jpg', picture())}).status_code

        def unpublish(client):
            return client.patch(f'/api/persons/{self.person.pk}/',
                                {'is_published': False}, format='json').status_code

        for _ in range(4):
            Person.objects.filter(pk=self.person.pk).update(is_published=True)
            self.assertEqual(self.together(upload, unpublish), [201, 200])
            for media in Media.objects.all():
                self.assertFalse(media.file.name.startswith('public/'), media.file.name)
                self.assertTrue(media.file.storage.exists(media.file.name))
            Media.objects.all().delete()

    def test_renewing_while_releasing(self):
        report = Report.objects.create(person=self.person, narrative='n', created_by=self.boss)
        for _ in range(4):
            adoption.adopt(self.person, self.boss)
            self.together(lambda c: adoption.renew_for_report(report),
                          lambda c: adoption.release(self.person, self.boss))
            self.assertFalse(CaseAdoption.objects.exists())
