"""Tests for the "cases that need a voice" endpoint.

`GET /api/persons/attention/` — the stale, open cases, as the public card publishes them.

The rules this suite holds:
  - the payload is the card's projection, never the advocate's record
    (no aliases, no date of birth, no legal name, no private fields); the
    name and the location follow the case's public levels, and a blank
    level publishes what the public case page does;
  - the staleness counts from the last PUBLIC report's `date_start`;
  - a private report does not keep a case looking fresh;
  - released, deceased and unpublished cases are not in the list.

Real DB tests, no mocks (per SYSTEM_RULES §7).
"""

from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APIClient

from cases.attention import (SEVERITY_OK, SEVERITY_SERIOUS, SEVERITY_WARN,
                             severity_for)
from cases.models import Person, Report
from cases.tests import make_user
from testimonies.test_base import BaseTestCase


# Fields that must never reach this payload. The row goes on a volunteer
# dashboard, so anything the public case page does not publish is denied.
DENY_LIST = [
    'medical_notes',
    'precise_location',
    'reporter_name',
    'reporter_contact',
    'internal_notes',
    'aliases',
    'date_of_birth',
    'legal_name',
    'rough_location',
]


def make_person(**kwargs):
    """A published case, cleared for publication on every axis."""
    defaults = {
        'name': 'Ahmed Al-Hassan',
        'country': 'Egypt',
        'current_status': Person.Status.DETAINED,
        'is_published': True,
        'consent_public_publication': 'yes',
        'public_identity_level': 'full',
        'public_location_level': 'province',
    }
    defaults.update(kwargs)
    return Person.objects.create(**defaults)


def make_report(person, days_ago=0, **kwargs):
    """A public report on a case, dated `days_ago` days back."""
    defaults = {
        'person': person,
        'narrative': 'A report of what was witnessed.',
        'date_start': timezone.now().date() - timedelta(days=days_ago),
    }
    defaults.update(kwargs)
    return Report.objects.create(**defaults)


class AttentionEndpointTests(BaseTestCase):
    """The list's shape, its masking and its staleness."""

    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.volunteer = make_user('nadia', in_group='Volunteer')
        self.client.force_authenticate(self.volunteer)
        self.url = '/api/persons/attention/'

    def _entries(self, **params):
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data['entries']

    def test_a_case_with_no_report_is_in_the_list(self):
        person = make_person()
        ids = [e['id'] for e in self._entries()]
        self.assertIn(person.pk, ids)

    def test_a_released_case_is_not_in_the_list(self):
        person = make_person(current_status=Person.Status.RELEASED)
        ids = [e['id'] for e in self._entries()]
        self.assertNotIn(person.pk, ids)

    def test_a_deceased_case_is_not_in_the_list(self):
        person = make_person(current_status=Person.Status.DECEASED)
        ids = [e['id'] for e in self._entries()]
        self.assertNotIn(person.pk, ids)

    def test_an_unpublished_case_is_not_in_the_list(self):
        person = make_person(is_published=False)
        ids = [e['id'] for e in self._entries()]
        self.assertNotIn(person.pk, ids)

    # --- The staleness rule -----------------------------------------------

    def test_the_days_count_from_the_last_report_date(self):
        person = make_person()
        make_report(person, days_ago=94)
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertEqual(entry['days_since_last_report'], 94)

    def test_the_most_stale_case_comes_first(self):
        fresh = make_person(name='Fresh Case')
        make_report(fresh, days_ago=1)
        stale = make_person(name='Stale Case')
        make_report(stale, days_ago=120)
        entries = self._entries()
        self.assertEqual(entries[0]['id'], stale.pk)

    def test_a_private_report_does_not_count_towards_the_staleness(self):
        # A private report is hidden from the public case page, so it must
        # not keep a case looking fresh to a dashboard either.
        person = make_person()
        make_report(person, days_ago=120, is_private=True)
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertIsNone(entry['days_since_last_report'])

    def test_a_case_with_no_report_is_the_most_stale(self):
        person = make_person()
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertIsNone(entry['days_since_last_report'])
        self.assertEqual(entry['severity'], SEVERITY_SERIOUS)

    def test_the_severity_follows_the_thresholds(self):
        self.assertEqual(severity_for(1), SEVERITY_OK)
        self.assertEqual(severity_for(30), SEVERITY_WARN)
        self.assertEqual(severity_for(89), SEVERITY_WARN)
        self.assertEqual(severity_for(90), SEVERITY_SERIOUS)
        self.assertEqual(severity_for(None), SEVERITY_SERIOUS)

    def test_a_stale_case_is_marked_warn(self):
        person = make_person()
        make_report(person, days_ago=41)
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertEqual(entry['severity'], SEVERITY_WARN)

    # --- The masking -------------------------------------------------------

    def test_the_full_name_is_published_when_the_case_allows_it(self):
        person = make_person()
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertEqual(entry['display_name'], 'Ahmed Al-Hassan')

    def test_the_full_name_is_masked_when_the_case_masks_it(self):
        person = make_person(public_identity_level='partial')
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertNotIn('Al-Hassan', entry['display_name'])

    def test_an_anonymous_case_shows_no_name(self):
        person = make_person(public_identity_level='anonymous')
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertEqual(entry['display_name'], 'Identity withheld')

    def test_no_private_field_reaches_the_payload(self):
        person = make_person(
            aliases='The Doctor',
            date_of_birth='1990-01-01',
            legal_name='Ahmed Mohammed Al-Hassan',
            rough_location='Downtown Cairo',
            medical_notes='Injured.',
        )
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        blob = repr(entry)
        for field in DENY_LIST:
            self.assertNotIn(field, blob)
        self.assertNotIn('The Doctor', blob)
        self.assertNotIn('1990-01-01', blob)
        self.assertNotIn('Downtown Cairo', blob)
        self.assertNotIn('Injured.', blob)

    def test_a_withheld_location_is_absent_rather_than_empty(self):
        person = make_person(
            public_location_level='do_not_disclose',
        )
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertIsNone(entry['location'])

    # --- The name and the location when the level is blank ----------------

    def test_a_blank_identity_level_publishes_the_full_name(self):
        # The public case page shows the full name, and a blank level is
        # the absence of a decision (cases/card/serializers.py).
        person = make_person(public_identity_level='')
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertEqual(entry['display_name'], 'Ahmed Al-Hassan')

    def test_a_partial_identity_level_publishes_a_first_name_and_an_initial(self):
        person = make_person(public_identity_level='partial')
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertEqual(entry['display_name'], 'Ahmed A.')

    def test_a_blank_location_level_publishes_the_district_and_the_place(self):
        person = make_person(
            public_location_level='', district='Giza', rough_location='Old Town',
        )
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertEqual(entry['location']['display'], 'Giza, Old Town')
        self.assertEqual(entry['location']['country'], 'Egypt')

    def test_the_precise_location_is_never_in_the_payload(self):
        person = make_person(
            public_location_level='', precise_location='Behind the old mill',
        )
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertNotIn('Behind the old mill', repr(entry))

    # --- Every qualifying case ---------------------------------------------

    def test_with_no_limit_every_qualifying_case_is_returned(self):
        # More than the old cap of 50: nothing is cut off.
        for i in range(52):
            make_person(name=f'Person {i}')
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['entries']), 52)
        self.assertEqual(response.data['count'], 52)

    def test_the_count_is_the_number_of_qualifying_cases_only(self):
        make_person(name='Open One')
        make_person(name='Open Two')
        make_person(name='Gone', current_status=Person.Status.RELEASED)
        make_person(name='Hidden', is_published=False)
        response = self.client.get(self.url)
        self.assertEqual(response.data['count'], 2)
        self.assertEqual(len(response.data['entries']), 2)

    def test_the_response_has_count_and_entries_and_nothing_else_at_the_top(self):
        make_person()
        response = self.client.get(self.url)
        self.assertEqual(set(response.data), {'count', 'entries'})

    def test_an_entry_keeps_its_keys(self):
        make_person()
        entry = self._entries()[0]
        self.assertEqual(set(entry), {
            'id', 'display_name', 'status', 'status_label', 'location',
            'days_since_last_report', 'severity', 'withheld',
            'adopted_by_me', 'adopter_name', 'adoption_expires_on',
        })

    # --- The limit ---------------------------------------------------------

    def test_the_limit_caps_the_entries(self):
        for i in range(5):
            make_person(name=f'Person {i}')
        entries = self._entries(limit=2)
        self.assertEqual(len(entries), 2)

    def test_the_count_does_not_follow_the_limit(self):
        for i in range(5):
            make_person(name=f'Person {i}')
        response = self.client.get(self.url, {'limit': 2})
        self.assertEqual(len(response.data['entries']), 2)
        self.assertEqual(response.data['count'], 5)

    def test_a_limit_above_the_total_returns_all_of_them(self):
        for i in range(3):
            make_person(name=f'Person {i}')
        self.assertEqual(len(self._entries(limit=500)), 3)

    def test_a_limit_below_one_or_not_a_number_means_no_limit(self):
        for i in range(3):
            make_person(name=f'Person {i}')
        for bad in ('0', '-4', 'not-a-number', ''):
            response = self.client.get(self.url, {'limit': bad})
            self.assertEqual(response.status_code, 200, bad)
            self.assertEqual(len(response.data['entries']), 3, bad)

    # --- The order, and the cases never reported on ------------------------

    def test_the_order_is_never_reported_then_oldest_then_newest(self):
        # SQLite sorts NULLs first and Postgres sorts them last on an
        # ascending order; the query says `nulls_first`, so both agree.
        newest = make_person(name='Newest')
        make_report(newest, days_ago=2)
        oldest = make_person(name='Oldest')
        make_report(oldest, days_ago=200)
        middle = make_person(name='Middle')
        make_report(middle, days_ago=40)
        never = make_person(name='Never')
        ids = [e['id'] for e in self._entries()]
        self.assertEqual(ids, [never.pk, oldest.pk, middle.pk, newest.pk])

    def test_the_query_asks_for_nulls_first_so_postgres_agrees_with_sqlite(self):
        # SQLite puts NULLs first by itself, so the test above cannot tell
        # the two databases apart here. The query must say it out loud,
        # because Postgres puts NULLs last on an ascending order.
        from cases.attention import attention_queryset
        first = attention_queryset(Person.objects.all()).query.order_by[0]
        self.assertTrue(first.nulls_first)
        self.assertFalse(first.descending)

    def test_a_case_with_only_a_private_report_is_ordered_as_never_reported(self):
        # The date that orders the list is the public one, the same date the
        # card shows as "days since last report".
        private_only = make_person(name='Private Only')
        make_report(private_only, days_ago=1, is_private=True)
        old = make_person(name='Old')
        make_report(old, days_ago=300)
        ids = [e['id'] for e in self._entries()]
        self.assertEqual(ids, [private_only.pk, old.pk])

    def test_a_private_report_does_not_hide_an_older_public_one(self):
        person = make_person()
        make_report(person, days_ago=100)
        make_report(person, days_ago=1, is_private=True)
        entry = next(e for e in self._entries() if e['id'] == person.pk)
        self.assertEqual(entry['days_since_last_report'], 100)

    def test_cases_with_the_same_date_keep_a_stable_order(self):
        first = make_person(name='First')
        second = make_person(name='Second')
        make_report(first, days_ago=10)
        make_report(second, days_ago=10)
        ids = [e['id'] for e in self._entries()]
        self.assertEqual(ids, sorted([first.pk, second.pk]))


class AttentionAnonymousTests(BaseTestCase):
    """The route reads without a sign-in, as /api/persons/ does."""

    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.url = '/api/persons/attention/'

    def test_an_anonymous_reader_is_allowed(self):
        make_person()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['count'], 1)

    def test_an_anonymous_reader_does_not_see_an_unpublished_case(self):
        make_person(name='Hidden', is_published=False)
        shown = make_person(name='Shown')
        response = self.client.get(self.url)
        self.assertEqual([e['id'] for e in response.data['entries']], [shown.pk])
        self.assertEqual(response.data['count'], 1)

    def test_an_anonymous_reader_does_not_see_released_or_deceased_cases(self):
        make_person(name='Released', current_status=Person.Status.RELEASED)
        make_person(name='Deceased', current_status=Person.Status.DECEASED)
        response = self.client.get(self.url)
        self.assertEqual(response.data, {'count': 0, 'entries': []})

    def test_an_anonymous_reader_cannot_write_to_the_route(self):
        response = self.client.post(self.url, {})
        self.assertIn(response.status_code, (401, 403, 405))

    def test_an_anonymous_reader_gets_the_public_staleness_only(self):
        person = make_person()
        make_report(person, days_ago=100)
        make_report(person, days_ago=1, is_private=True)
        entry = self.client.get(self.url).data['entries'][0]
        self.assertEqual(entry['days_since_last_report'], 100)
