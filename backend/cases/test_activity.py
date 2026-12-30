"""Tests for the activity feed endpoint.

`GET /api/activity/` — the recent, non-sensitive things that happened.

The rules this suite holds:
  - the timestamp is when the row was WRITTEN, never when the incident
    happened (a back-dated report must not land at the top of the feed);
  - the names published are the masked ones, never the full name;
  - nothing private reaches the payload;
  - only published things are in the feed.

Real DB tests, no mocks.
"""

from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.test import APIClient

from cases.models import CaseUpdate, Person, Report, Testimonial
from cases.tests import make_user
from testimonies.test_base import BaseTestCase


def make_person(**kwargs):
    """A published case, cleared for publication on every axis."""
    defaults = {
        'name': 'Ahmed Al-Hassan',
        'country': 'Egypt',
        'current_status': Person.Status.DISAPPEARED,
        'is_published': True,
        'consent_public_publication': 'yes',
        'public_identity_level': 'full',
        'public_location_level': 'province',
    }
    defaults.update(kwargs)
    return Person.objects.create(**defaults)


def make_report(person, **kwargs):
    """A report on a case. The narrative is required."""
    defaults = {
        'person': person,
        'narrative': 'A report of what was witnessed.',
        'date_start': timezone.now().date(),
    }
    defaults.update(kwargs)
    return Report.objects.create(**defaults)


class ActivityFeedTests(BaseTestCase):
    """The feed's shape, its scoping and its timestamp rule."""

    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.volunteer = make_user('nadia', in_group='Volunteer')
        self.client.force_authenticate(self.volunteer)
        self.url = '/api/activity/'

    def _entries(self, **params):
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data['entries']

    def test_the_feed_needs_a_signed_in_viewer(self):
        self.client.force_authenticate(None)
        response = self.client.get(self.url)
        # The repo's convention: an anonymous caller gets 401 or 403,
        # depending on whether the auth class challenges first.
        self.assertIn(response.status_code, (401, 403))

    def test_an_opened_case_is_in_the_feed(self):
        person = make_person()
        ids = [e['id'] for e in self._entries()]
        self.assertIn(f'case-{person.pk}', ids)

    def test_an_added_report_is_in_the_feed(self):
        person = make_person()
        report = make_report(person, created_by=self.volunteer)
        entries = self._entries()
        entry = next(e for e in entries if e['id'] == f'report-{report.pk}')
        self.assertEqual(entry['kind'], 'report_added')
        self.assertEqual(entry['actor_name'], 'nadia')
        self.assertEqual(entry['person_id'], person.pk)

    def test_an_updated_case_is_in_the_feed(self):
        person = make_person()
        update = CaseUpdate.objects.create(
            person=person,
            update_date=timezone.now().date(),
            verified_by=self.volunteer,
        )
        entries = self._entries()
        entry = next(e for e in entries if e['id'] == f'update-{update.pk}')
        self.assertEqual(entry['kind'], 'case_updated')

    def test_an_update_with_no_date_is_not_in_the_feed(self):
        # An update with no date is a draft: it has not been filed.
        person = make_person()
        update = CaseUpdate.objects.create(person=person, verified_by=self.volunteer)
        ids = [e['id'] for e in self._entries()]
        self.assertNotIn(f'update-{update.pk}', ids)

    # --- The timestamp rule -----------------------------------------------

    def test_a_report_is_dated_when_it_was_written_not_when_it_happened(self):
        person = make_person()
        # The incident was 90 days ago; the report was written today.
        old = timezone.now().date() - timedelta(days=90)
        report = make_report(person, created_by=self.volunteer, date_start=old)
        entry = next(
            e for e in self._entries() if e['id'] == f'report-{report.pk}'
        )
        written_at = parse_datetime(entry['occurred_at'])
        self.assertGreater(written_at, timezone.now() - timedelta(minutes=5))

    def test_the_newest_entry_comes_first(self):
        person = make_person()
        older = make_person(name='Bassem S')
        make_report(older, created_by=self.volunteer)
        newer = make_report(person, created_by=self.volunteer)
        entries = self._entries()
        times = [parse_datetime(e['occurred_at']) for e in entries]
        self.assertEqual(times, sorted(times, reverse=True))
        self.assertEqual(entries[0]['id'], f'report-{newer.pk}')

    # --- What is not in the feed ------------------------------------------

    def test_an_unpublished_case_is_not_in_the_feed(self):
        person = make_person(is_published=False)
        ids = [e['id'] for e in self._entries()]
        self.assertNotIn(f'case-{person.pk}', ids)

    def test_a_report_on_an_unpublished_case_is_not_in_the_feed(self):
        person = make_person(is_published=False)
        report = make_report(person, created_by=self.volunteer)
        ids = [e['id'] for e in self._entries()]
        self.assertNotIn(f'report-{report.pk}', ids)

    def test_a_private_report_is_not_in_the_feed(self):
        person = make_person()
        report = make_report(person, created_by=self.volunteer, is_private=True)
        ids = [e['id'] for e in self._entries()]
        self.assertNotIn(f'report-{report.pk}', ids)

    def test_a_case_withheld_from_publication_shows_no_name(self):
        person = make_person(
            public_identity_level='anonymous',
            information_restricted_from_publication='name',
        )
        entry = next(
            e for e in self._entries() if e['id'] == f'case-{person.pk}'
        )
        self.assertEqual(entry['person_name'], 'Identity withheld')
        self.assertNotIn('Ahmed', entry['person_name'])

    def test_the_full_name_is_not_in_the_feed_when_the_case_masks_it(self):
        person = make_person(public_identity_level='partial')
        entry = next(
            e for e in self._entries() if e['id'] == f'case-{person.pk}'
        )
        self.assertNotIn('Al-Hassan', entry['person_name'])

    # --- The filter and the limit ----------------------------------------

    def test_the_kind_filter_narrows_the_feed(self):
        person = make_person()
        make_report(person, created_by=self.volunteer)
        entries = self._entries(kind='report_added')
        self.assertTrue(entries)
        for entry in entries:
            self.assertEqual(entry['kind'], 'report_added')

    def test_the_kind_filter_is_applied_before_the_limit(self):
        # Three reports, then five cases opened after them. The five
        # newest entries of the whole feed are all cases, so a filter
        # applied after the limit would return nothing for report_added.
        person = make_person(name='Reported')
        reports = [make_report(person, created_by=self.volunteer) for _ in range(3)]
        now = timezone.now()
        for i, report in enumerate(reports):
            Report.objects.filter(pk=report.pk).update(
                created_at=now - timedelta(days=10 + i))
        for i in range(5):
            make_person(name=f'Newer case {i}')
        Person.objects.filter(pk=person.pk).update(created_at=now - timedelta(days=20))

        unfiltered = self._entries(limit=3)
        self.assertEqual({e['kind'] for e in unfiltered}, {'case_opened'})

        entries = self._entries(kind='report_added', limit=3)
        self.assertEqual(len(entries), 3)
        self.assertEqual({e['kind'] for e in entries}, {'report_added'})

    def test_the_limit_caps_the_feed(self):
        for i in range(5):
            person = make_person(name=f'Person {i}')
            make_report(person, created_by=self.volunteer)
        entries = self._entries(limit=2)
        self.assertLessEqual(len(entries), 2)

    def test_a_bad_limit_does_not_break_the_feed(self):
        response = self.client.get(self.url, {'limit': 'not-a-number'})
        self.assertEqual(response.status_code, 200)

    def test_a_testimonial_of_a_refused_case_is_not_in_the_feed(self):
        """Linked only through its report, as the testimonial list sees it."""
        refused = make_person(consent_public_publication='no')
        allowed = make_person(name='Another case')
        for slug, person in (('refused', refused), ('allowed', allowed)):
            Testimonial.objects.create(
                title=slug, slug=slug, status=Testimonial.Status.PUBLISHED,
                published_at=timezone.now(), created_by=self.volunteer,
                report=make_report(person),
            )
        titles = {
            e['id'] for e in self._entries(kind='testimonial_published')
        }
        ids = {
            f'testimonial-{t.pk}': t.slug for t in Testimonial.objects.all()
        }
        self.assertEqual({ids[i] for i in titles}, {'allowed'})
