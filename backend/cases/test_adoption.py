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
