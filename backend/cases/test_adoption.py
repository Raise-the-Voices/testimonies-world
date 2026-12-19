"""Tests for case adoption: "I am responsible for following this case".

  POST   /api/persons/<id>/adopt/   adopt, or renew if it is mine
  DELETE /api/persons/<id>/adopt/   release (holder or staff)
  GET    /api/persons/<id>/adopt/   the state
  GET    /api/persons/attention/    carries the adoption fields

Rules held here: one adopter per case; active while renewed_at +
ADOPTION_DAYS is in the future, worked out on read; a lapsed row is
replaced by the next adopter; the adopter's own report renews it; the
attention entry carries only adopted_by_me / adopter_name /
adoption_expires_on, and no adopter name on a case that withholds
anything.

Real DB tests, no mocks (per SYSTEM_RULES §7).
"""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from cases.adoption import expires_at, is_active
from cases.models import CaseAdoption, Person
from cases.test_attention import make_person, make_report
from cases.tests import make_user
from testimonies.test_base import BaseTestCase


def adopt_url(person):
    return f'/api/persons/{person.pk}/adopt/'


def lapse(adoption, days=31):
    """Move an adoption's last renewal `days` back."""
    adoption.renewed_at = timezone.now() - timedelta(days=days)
    adoption.adopted_at = adoption.renewed_at
    adoption.save()


class AdoptionTestBase(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.nadia = make_user('nadia', in_group='Volunteer')
        self.nadia.first_name, self.nadia.last_name = 'Nadia', 'Haddad'
        self.nadia.save()
        self.omar = make_user('omar', in_group='Advocate')
        self.staff = make_user('root', is_staff=True)
        self.outsider = make_user('random')
        self.person = make_person()

    def client_for(self, user=None):
        client = APIClient()
        if user is not None:
            client.force_authenticate(user)
        return client


class CaseAdoptionModelTests(AdoptionTestBase):
    def test_one_row_per_case(self):
        now = timezone.now()
        CaseAdoption.objects.create(
            person=self.person, user=self.nadia, adopted_at=now, renewed_at=now)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CaseAdoption.objects.create(
                person=self.person, user=self.omar, adopted_at=now, renewed_at=now)

    def test_active_while_renewed_at_plus_days_is_in_the_future(self):
        now = timezone.now()
        row = CaseAdoption.objects.create(
            person=self.person, user=self.nadia, adopted_at=now, renewed_at=now)
        self.assertTrue(is_active(row))
        self.assertEqual(expires_at(row), now + timedelta(days=30))
        lapse(row, days=29)
        self.assertTrue(is_active(row))
        lapse(row, days=31)
        self.assertFalse(is_active(row))

    @override_settings(ADOPTION_DAYS=3)
    def test_the_length_comes_from_the_setting(self):
        now = timezone.now()
        row = CaseAdoption.objects.create(
            person=self.person, user=self.nadia, adopted_at=now, renewed_at=now)
        lapse(row, days=2)
        self.assertTrue(is_active(row))
        lapse(row, days=4)
        self.assertFalse(is_active(row))

    def test_the_default_is_thirty_days(self):
        from django.conf import settings
        self.assertEqual(settings.ADOPTION_DAYS, 30)

    def test_deleting_the_case_deletes_the_adoption(self):
        now = timezone.now()
        CaseAdoption.objects.create(
            person=self.person, user=self.nadia, adopted_at=now, renewed_at=now)
        self.person.delete()
        self.assertEqual(CaseAdoption.objects.count(), 0)


class AdoptEndpointTests(AdoptionTestBase):
    def test_a_volunteer_adopts(self):
        res = self.client_for(self.nadia).post(adopt_url(self.person))
        self.assertEqual(res.status_code, 200)
        expected_on = (timezone.now() + timedelta(days=30)).astimezone().date()
        self.assertEqual(res.json(), {
            'adopted_by_me': True,
            'adopter_name': 'Nadia Haddad',
            'adoption_expires_on': expected_on.isoformat(),
        })
        row = CaseAdoption.objects.get(person=self.person)
        self.assertEqual(row.user, self.nadia)

    def test_an_advocate_and_staff_may_adopt(self):
        self.assertEqual(self.client_for(self.omar).post(adopt_url(self.person)).status_code, 200)
        other = make_person(name='Other Case')
        self.assertEqual(self.client_for(self.staff).post(adopt_url(other)).status_code, 200)

    def test_the_name_falls_back_to_the_username(self):
        res = self.client_for(self.omar).post(adopt_url(self.person))
        self.assertEqual(res.json()['adopter_name'], 'omar')

    def test_adopting_a_case_i_hold_renews_it(self):
        client = self.client_for(self.nadia)
        client.post(adopt_url(self.person))
        row = CaseAdoption.objects.get()
        adopted_at = row.adopted_at
        lapse_to = timezone.now() - timedelta(days=20)
        CaseAdoption.objects.filter(pk=row.pk).update(renewed_at=lapse_to)
        res = client.post(adopt_url(self.person))
        self.assertEqual(res.status_code, 200)
        row.refresh_from_db()
        self.assertGreater(row.renewed_at, lapse_to + timedelta(days=19))
        self.assertEqual(row.adopted_at, adopted_at)
        self.assertEqual(CaseAdoption.objects.count(), 1)

    def test_a_case_held_by_someone_else_is_409(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        res = self.client_for(self.omar).post(adopt_url(self.person))
        self.assertEqual(res.status_code, 409)
        body = res.json()
        self.assertEqual(body['adopted_by_me'], False)
        self.assertEqual(body['adopter_name'], 'Nadia Haddad')
        self.assertIsNone(body['adoption_expires_on'])
        self.assertEqual(CaseAdoption.objects.get().user, self.nadia)

    def test_an_expired_row_is_replaced(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        lapse(CaseAdoption.objects.get())
        res = self.client_for(self.omar).post(adopt_url(self.person))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(CaseAdoption.objects.count(), 1)
        row = CaseAdoption.objects.get()
        self.assertEqual(row.user, self.omar)
        self.assertTrue(is_active(row))
        self.assertGreater(row.adopted_at, timezone.now() - timedelta(minutes=1))

    def test_my_own_expired_row_is_taken_again(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        lapse(CaseAdoption.objects.get())
        res = self.client_for(self.nadia).post(adopt_url(self.person))
        self.assertEqual(res.status_code, 200)
        self.assertTrue(is_active(CaseAdoption.objects.get()))

    def test_anonymous_is_401(self):
        res = self.client_for().post(adopt_url(self.person))
        self.assertEqual(res.status_code, 401)
        self.assertEqual(CaseAdoption.objects.count(), 0)

    def test_a_signed_in_user_without_the_role_is_403(self):
        res = self.client_for(self.outsider).post(adopt_url(self.person))
        self.assertEqual(res.status_code, 403)
        self.assertEqual(CaseAdoption.objects.count(), 0)

    def test_csrf_is_enforced_like_the_other_writes(self):
        client = APIClient(enforce_csrf_checks=True)
        client.login(username='nadia', password='testpass')
        res = client.post(adopt_url(self.person))
        self.assertEqual(res.status_code, 403)
        self.assertEqual(CaseAdoption.objects.count(), 0)

    def test_an_unknown_case_is_404(self):
        res = self.client_for(self.nadia).post('/api/persons/999999/adopt/')
        self.assertEqual(res.status_code, 404)


class ReleaseEndpointTests(AdoptionTestBase):
    def setUp(self):
        super().setUp()
        self.client_for(self.nadia).post(adopt_url(self.person))

    def test_the_holder_lets_go(self):
        res = self.client_for(self.nadia).delete(adopt_url(self.person))
        self.assertEqual(res.status_code, 204)
        self.assertEqual(CaseAdoption.objects.count(), 0)

    def test_staff_may_release_someone_elses(self):
        res = self.client_for(self.staff).delete(adopt_url(self.person))
        self.assertEqual(res.status_code, 204)
        self.assertEqual(CaseAdoption.objects.count(), 0)

    def test_another_volunteer_is_403(self):
        res = self.client_for(self.omar).delete(adopt_url(self.person))
        self.assertEqual(res.status_code, 403)
        self.assertEqual(CaseAdoption.objects.count(), 1)

    def test_anonymous_is_401(self):
        res = self.client_for().delete(adopt_url(self.person))
        self.assertEqual(res.status_code, 401)
        self.assertEqual(CaseAdoption.objects.count(), 1)

    def test_a_user_without_the_role_is_403(self):
        res = self.client_for(self.outsider).delete(adopt_url(self.person))
        self.assertEqual(res.status_code, 403)

    def test_releasing_a_case_nobody_holds_is_204(self):
        lapse(CaseAdoption.objects.get())
        res = self.client_for(self.omar).delete(adopt_url(self.person))
        self.assertEqual(res.status_code, 204)

    def test_the_case_can_be_adopted_after_release(self):
        self.client_for(self.nadia).delete(adopt_url(self.person))
        res = self.client_for(self.omar).post(adopt_url(self.person))
        self.assertEqual(res.status_code, 200)


class AdoptStateEndpointTests(AdoptionTestBase):
    def test_nobody_holds_it(self):
        res = self.client_for(self.nadia).get(adopt_url(self.person))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {
            'adopted_by_me': False, 'adopter_name': None, 'adoption_expires_on': None,
        })

    def test_someone_else_holds_it(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        body = self.client_for(self.omar).get(adopt_url(self.person)).json()
        self.assertEqual(body, {
            'adopted_by_me': False, 'adopter_name': 'Nadia Haddad',
            'adoption_expires_on': None,
        })

    def test_an_expired_adoption_reads_as_nobody(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        lapse(CaseAdoption.objects.get())
        body = self.client_for(self.nadia).get(adopt_url(self.person)).json()
        self.assertEqual(body, {
            'adopted_by_me': False, 'adopter_name': None, 'adoption_expires_on': None,
        })

    def test_anonymous_and_roleless_users_do_not_read_it(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        self.assertEqual(self.client_for().get(adopt_url(self.person)).status_code, 401)
        self.assertEqual(self.client_for(self.outsider).get(adopt_url(self.person)).status_code, 403)


class ReportRenewsAdoptionTests(AdoptionTestBase):
    def _post_report(self, user):
        return self.client_for(user).post('/api/reports/', {
            'person': self.person.id,
            'source_type': 'firsthand',
            'narrative': 'A new report.',
            'is_private': False,
        }, format='json')

    def test_the_adopters_report_renews(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        old = timezone.now() - timedelta(days=20)
        CaseAdoption.objects.update(renewed_at=old)
        self.assertEqual(self._post_report(self.nadia).status_code, 201)
        row = CaseAdoption.objects.get()
        self.assertGreater(row.renewed_at, old + timedelta(days=19))

    def test_someone_elses_report_does_not(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        old = timezone.now() - timedelta(days=20)
        CaseAdoption.objects.update(renewed_at=old)
        self.assertEqual(self._post_report(self.omar).status_code, 201)
        self.assertEqual(CaseAdoption.objects.get().renewed_at, old)

    def test_a_lapsed_adoption_is_not_revived_by_a_report(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        lapse(CaseAdoption.objects.get())
        before = CaseAdoption.objects.get().renewed_at
        self.assertEqual(self._post_report(self.nadia).status_code, 201)
        self.assertEqual(CaseAdoption.objects.get().renewed_at, before)

    def test_a_report_on_a_case_nobody_holds_creates_nothing(self):
        self.assertEqual(self._post_report(self.nadia).status_code, 201)
        self.assertEqual(CaseAdoption.objects.count(), 0)


ADOPTION_KEYS = {'adopted_by_me', 'adopter_name', 'adoption_expires_on'}


class AttentionAdoptionFieldsTests(AdoptionTestBase):
    url = '/api/persons/attention/'

    def entries(self, user=None, **params):
        res = self.client_for(user).get(self.url, params)
        self.assertEqual(res.status_code, 200)
        return res.json()

    def entry(self, user=None, person=None, **params):
        person = person or self.person
        for e in self.entries(user, **params)['entries']:
            if e['id'] == person.pk:
                return e
        self.fail('case not in the list')

    def test_a_case_nobody_holds(self):
        e = self.entry(self.nadia)
        self.assertEqual(
            (e['adopted_by_me'], e['adopter_name'], e['adoption_expires_on']),
            (False, None, None))

    def test_my_adoption_has_my_expiry(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        e = self.entry(self.nadia)
        expected = (timezone.now() + timedelta(days=30)).astimezone().date().isoformat()
        self.assertEqual(
            (e['adopted_by_me'], e['adopter_name'], e['adoption_expires_on']),
            (True, 'Nadia Haddad', expected))

    def test_someone_elses_adoption_is_a_name_and_no_date(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        e = self.entry(self.omar)
        self.assertEqual(
            (e['adopted_by_me'], e['adopter_name'], e['adoption_expires_on']),
            (False, 'Nadia Haddad', None))

    def test_an_expired_adoption_shows_no_adopter(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        lapse(CaseAdoption.objects.get())
        e = self.entry(self.nadia)
        self.assertEqual(
            (e['adopted_by_me'], e['adopter_name'], e['adoption_expires_on']),
            (False, None, None))

    def test_anonymous_sees_no_adopter(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        e = self.entry(None)
        self.assertEqual(
            (e['adopted_by_me'], e['adopter_name'], e['adoption_expires_on']),
            (False, None, None))

    def test_a_signed_in_user_without_the_role_sees_no_adopter(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        self.assertIsNone(self.entry(self.outsider)['adopter_name'])

    def test_nothing_else_about_the_adoption_or_the_user_is_in_the_entry(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        e = self.entry(self.nadia)
        self.assertEqual(
            set(e) - ADOPTION_KEYS,
            {'id', 'display_name', 'status', 'status_label', 'location',
             'days_since_last_report', 'severity', 'withheld'})
        text = str(e)
        for leak in ('nadia@example.org', 'username', 'adopted_at', 'renewed_at', 'user'):
            self.assertNotIn(leak, text)

    def test_a_case_that_withholds_shows_no_adopter(self):
        held = make_person(name='Held Case', public_identity_level='anonymous')
        self.client_for(self.nadia).post(adopt_url(held))
        e = self.entry(self.omar, person=held)
        self.assertTrue(e['withheld'])
        self.assertIsNone(e['adopter_name'])
        self.assertFalse(e['adopted_by_me'])
        self.assertIsNone(e['adoption_expires_on'])

    def test_the_adopted_filter_lists_only_my_active_adoptions(self):
        mine = make_person(name='Mine')
        theirs = make_person(name='Theirs')
        lapsed = make_person(name='Lapsed')
        self.client_for(self.nadia).post(adopt_url(mine))
        self.client_for(self.omar).post(adopt_url(theirs))
        self.client_for(self.nadia).post(adopt_url(lapsed))
        lapse(CaseAdoption.objects.get(person=lapsed))
        body = self.entries(self.nadia, adopted='1')
        self.assertEqual([e['id'] for e in body['entries']], [mine.pk])
        self.assertEqual(body['count'], 1)
        self.assertEqual(self.entries(self.nadia)['count'], 4)

    def test_the_adopted_filter_is_empty_when_signed_out(self):
        self.client_for(self.nadia).post(adopt_url(self.person))
        body = self.entries(None, adopted='1')
        self.assertEqual(body, {'count': 0, 'entries': []})

    def test_the_adopted_filter_composes_with_limit(self):
        for n in range(3):
            self.client_for(self.nadia).post(adopt_url(make_person(name=f'C{n}')))
        body = self.entries(self.nadia, adopted='1', limit='2')
        self.assertEqual(len(body['entries']), 2)
        self.assertEqual(body['count'], 3)

    def test_adoptions_add_no_queries_per_case(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        client = self.client_for(self.nadia)
        cases = [make_person(name=f'Extra {n}') for n in range(5)]
        for p in cases:
            make_report(p)
        client.get(self.url)
        with CaptureQueriesContext(connection) as none_adopted:
            client.get(self.url)
        for p in cases:
            client.post(adopt_url(p))
        with CaptureQueriesContext(connection) as all_adopted:
            client.get(self.url)
        self.assertEqual(len(all_adopted), len(none_adopted))
