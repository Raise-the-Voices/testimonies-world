"""
Case adoption — a volunteer says "I am responsible for following this case".

Mounted at /api/persons/<id>/adopt/ via an @action on PersonViewSet in
backend/cases/views.py. This app owns the fact; VolKit only reads it.

THE RULES
  - One adopter per case (the unique `person` on CaseAdoption).
  - An adoption is ACTIVE while `renewed_at + ADOPTION_DAYS` is in the
    future. Expiry is computed on read, here, from `renewed_at` and
    `settings.ADOPTION_DAYS`. There is no job that expires rows.
  - Adopting a case whose row has lapsed replaces that row.
  - Adopting a case you already hold renews it.
  - The adopter writing a report on the case renews it too
    (`renew_for_report`, called from ReportViewSet.perform_create).

WHAT IS PUBLISHED
  Only three facts, and the same three everywhere (the adopt endpoint and
  /api/persons/attention/): `adopted_by_me`, `adopter_name`,
  `adoption_expires_on`. `adopter_name` is the adopter's display name and
  nothing else about them. `adoption_expires_on` is only given to the
  adopter. Never the user id, username, email or the timestamps.
"""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from .models import CaseAdoption, Person


class AdoptionConflict(Exception):
    """The case is held, and still active, by someone else.

    `args[0]` is the CaseAdoption row that holds it.
    """


class AdoptionStateSerializer(serializers.Serializer):
    """The adoption state as it goes over the wire."""

    adopted_by_me = serializers.BooleanField()
    adopter_name = serializers.CharField(allow_null=True)
    adoption_expires_on = serializers.DateField(allow_null=True)


def adoption_days():
    return settings.ADOPTION_DAYS


def expires_at(adoption):
    return adoption.renewed_at + timedelta(days=adoption_days())


def is_active(adoption, now=None):
    return expires_at(adoption) > (now or timezone.now())


def display_name(user):
    """The adopter's display name. Nothing else about the user."""
    return user.get_full_name().strip() or user.get_username()


def state_for(adoption, user, now=None):
    """The adoption as one viewer may see it.

    `adoption` is the case's row or None. A missing or lapsed row is
    "nobody holds it". `adoption_expires_on` is given to the adopter
    only.
    """
    if adoption is None or not is_active(adoption, now):
        return {
            'adopted_by_me': False,
            'adopter_name': None,
            'adoption_expires_on': None,
        }
    mine = user is not None and user.is_authenticated and adoption.user_id == user.pk
    return {
        'adopted_by_me': mine,
        'adopter_name': display_name(adoption.user),
        'adoption_expires_on': (
            timezone.localtime(expires_at(adoption)).date() if mine else None
        ),
    }


def _lock(person):
    """Adopting and releasing one case happen one after the other."""
    list(Person.objects.select_for_update(no_key=True).filter(pk=person.pk).values_list('pk'))


def adopt(person, user):
    """Adopt `person` for `user`, or renew it if `user` already holds it.

    Returns the CaseAdoption row. Raises AdoptionConflict when someone
    else holds it and it has not lapsed. A lapsed row is replaced.
    """
    with transaction.atomic():
        _lock(person)
        now = timezone.now()
        row, created = CaseAdoption.objects.get_or_create(
            person=person,
            defaults={'user': user, 'adopted_at': now, 'renewed_at': now},
        )
        if created:
            return row
        active = is_active(row, now)
        if active and row.user_id != user.pk:
            raise AdoptionConflict(row)
        if active:
            row.renewed_at = now
            row.save(update_fields=['renewed_at'])
        else:
            row.user = user
            row.adopted_at = now
            row.renewed_at = now
            row.save(update_fields=['user', 'adopted_at', 'renewed_at'])
        return row


def release(person, user):
    """Release the adoption of `person`.

    Returns True when a row was removed, False when nobody held it.
    Raises PermissionError when someone else holds it and `user` is not
    staff. A lapsed row is held by nobody.
    """
    with transaction.atomic():
        _lock(person)
        row = CaseAdoption.objects.filter(person=person).first()
        if row is None or not is_active(row):
            return False
        if row.user_id != user.pk and not user.is_staff:
            raise PermissionError
        row.delete()
        return True


def renew_for_report(report):
    """A report written by the case's adopter renews the adoption."""
    if report.created_by_id is None:
        return
    now = timezone.now()
    # One UPDATE: the adoption may be released at the same moment.
    CaseAdoption.objects.filter(
        person_id=report.person_id, user_id=report.created_by_id,
        renewed_at__gt=now - timedelta(days=adoption_days()),
    ).update(renewed_at=now)


def adoptions_by_person(person_ids):
    """The adoption rows for these cases, keyed by person id, one query."""
    rows = CaseAdoption.objects.filter(person_id__in=person_ids).select_related('user')
    return {row.person_id: row for row in rows}
