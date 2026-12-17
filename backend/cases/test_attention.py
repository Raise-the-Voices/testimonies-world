"""Tests for the "cases that need a voice" endpoint.

`GET /api/persons/attention/` — the stale, open cases, masked.

The rules this suite holds:
  - the payload is the MASKED projection, never the advocate's record
    (no full name, no aliases, no date of birth, no rough location);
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

    # --- The limit ---------------------------------------------------------

    def test_the_limit_caps_the_list(self):
        for i in range(5):
            make_person(name=f'Person {i}')
        entries = self._entries(limit=2)
        self.assertLessEqual(len(entries), 2)

    def test_a_bad_limit_does_not_break_the_list(self):
        response = self.client.get(self.url, {'limit': 'not-a-number'})
        self.assertEqual(response.status_code, 200)
