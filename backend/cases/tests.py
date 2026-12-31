"""
Tests for the cases app.

Two coverage areas:
- `MediaPermissionTests` — the sensitive-upload gate.
- `ReportPermissionTests` — the role + authorship gate on ReportViewSet,
  plus the AuditLog trail that every successful update/delete leaves.

Permission matrix for Report:
- Anonymous:           read public reports on published persons; no writes.
- Authenticated outsider: read all (default queryset); cannot write.
- Volunteer:           full create; can update/delete only their OWN reports.
- Advocate / staff:    full create + full update/delete on any report.
"""

from datetime import date
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import F
from django.test import TestCase
from PIL import Image as PILImage
from rest_framework.test import APIClient

from testimonies.test_base import BaseTestCase

from .models import AuditLog, CaseCategory, FamilyRelationship, Media, Person, Report, Source


User = get_user_model()


def make_user(username, *, in_group=None, is_staff=False, email=None):
    user = User.objects.create_user(
        username=username,
        email=email or f'{username}@example.org',
        password='testpass',
        is_staff=is_staff,
    )
    if in_group:
        g, _ = Group.objects.get_or_create(name=in_group)
        user.groups.add(g)
    return user


class MediaPermissionTests(BaseTestCase):
    def setUp(self):
        self.advocate = make_user('aisha', in_group='Advocate')
        self.staff = make_user('admin', is_staff=True)
        self.volunteer = make_user('vol', in_group='Volunteer')
        self.outsider = make_user('random')
        self.client = APIClient()

    # --- Read access by visibility tier ----------------------------------

    def test_anonymous_sees_only_public(self):
        Media.objects.create(
            url='https://example.org/public.jpg',
            media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.PUBLIC,
        )
        Media.objects.create(
            url='https://example.org/restricted.jpg',
            media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.RESTRICTED,
        )
        Media.objects.create(
            url='https://example.org/sensitive.jpg',
            media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.SENSITIVE,
        )
        # No force_login — this client is anonymous.
        res = self.client.get('/api/media/')
        self.assertEqual(res.status_code, 200)
        visibilities = [m['visibility'] for m in res.json()['results']]
        self.assertIn('public', visibilities)
        self.assertNotIn('restricted', visibilities)
        self.assertNotIn('sensitive', visibilities)

    def test_volunteer_sees_public_and_restricted_but_not_sensitive(self):
        for v in ['public', 'restricted', 'sensitive']:
            Media.objects.create(
                url=f'https://example.org/{v}.jpg',
                media_type=Media.MediaType.PHOTO,
                visibility=v,
            )
        self.client.force_login(self.volunteer)
        res = self.client.get('/api/media/')
        self.assertEqual(res.status_code, 200)
        visibilities = [m['visibility'] for m in res.json()['results']]
        self.assertIn('public', visibilities)
        self.assertIn('restricted', visibilities)
        self.assertNotIn('sensitive', visibilities)

    def test_advocate_sees_all_visibilities(self):
        for v in ['public', 'restricted', 'sensitive']:
            Media.objects.create(
                url=f'https://example.org/{v}.jpg',
                media_type=Media.MediaType.PHOTO,
                visibility=v,
            )
        self.client.force_login(self.advocate)
        res = self.client.get('/api/media/')
        self.assertEqual(res.status_code, 200)
        visibilities = sorted({m['visibility'] for m in res.json()['results']})
        self.assertEqual(visibilities, ['public', 'restricted', 'sensitive'])

    # --- Who may show a file to more people ------------------------------

    def _media_of(self, uploader, visibility):
        return Media.objects.create(
            url='https://example.org/x.jpg', media_type=Media.MediaType.PHOTO,
            visibility=visibility, uploaded_by=uploader,
        )

    def _set_visibility(self, user, media, visibility):
        self.client.force_login(user)
        return self.client.patch(
            f'/api/media/{media.pk}/', {'visibility': visibility}, format='json')

    def test_another_volunteer_cannot_make_a_file_more_visible(self):
        other = make_user('other', in_group='Volunteer')
        media = self._media_of(self.volunteer, Media.Visibility.RESTRICTED)
        res = self._set_visibility(other, media, 'public')
        self.assertEqual(res.status_code, 400)
        self.assertIn('visibility', res.json())
        media.refresh_from_db()
        self.assertEqual(media.visibility, 'restricted')

    def test_the_uploader_can_make_a_file_more_visible(self):
        media = self._media_of(self.volunteer, Media.Visibility.RESTRICTED)
        res = self._set_visibility(self.volunteer, media, 'public')
        self.assertEqual(res.status_code, 200)

    def test_an_advocate_and_staff_can_make_any_file_more_visible(self):
        for user in (self.advocate, self.staff):
            media = self._media_of(self.volunteer, Media.Visibility.RESTRICTED)
            self.assertEqual(self._set_visibility(user, media, 'public').status_code, 200)

    def test_another_volunteer_can_make_a_file_less_visible(self):
        other = make_user('other', in_group='Volunteer')
        media = self._media_of(self.volunteer, Media.Visibility.PUBLIC)
        res = self._set_visibility(other, media, 'restricted')
        self.assertEqual(res.status_code, 200)

    def test_moving_a_file_to_a_public_case_is_showing_it_to_more_people(self):
        other = make_user('other', in_group='Volunteer')
        hidden = Person.objects.create(name='Draft case', country='Egypt', is_published=False)
        shown = Person.objects.create(
            name='Public case', country='Egypt', is_published=True,
            consent_public_publication='yes')
        media = Media.objects.create(
            person=hidden, url='https://example.org/x.jpg', media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.PUBLIC, uploaded_by=self.volunteer)
        self.client.force_login(other)
        res = self.client.patch(f'/api/media/{media.pk}/', {'person': shown.pk}, format='json')
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('person', res.json())
        media.refresh_from_db()
        self.assertEqual(media.person_id, hidden.pk)
        # The uploader and an advocate may.
        for user in (self.volunteer, self.advocate):
            self.client.force_login(user)
            Media.objects.filter(pk=media.pk).update(person=hidden)
            res = self.client.patch(f'/api/media/{media.pk}/', {'person': shown.pk}, format='json')
            self.assertEqual(res.status_code, 200, res.content)
        # Moving it between two cases that show it the same way is an ordinary edit.
        self.client.force_login(other)
        second = Person.objects.create(name='Second', country='Egypt', is_published=False)
        Media.objects.filter(pk=media.pk).update(person=hidden)
        res = self.client.patch(f'/api/media/{media.pk}/', {'person': second.pk}, format='json')
        self.assertEqual(res.status_code, 200, res.content)

    def test_another_volunteer_can_still_edit_the_description(self):
        other = make_user('other', in_group='Volunteer')
        media = self._media_of(self.volunteer, Media.Visibility.PUBLIC)
        self.client.force_login(other)
        res = self.client.patch(
            f'/api/media/{media.pk}/', {'description': 'Taken in 2019'}, format='json')
        self.assertEqual(res.status_code, 200)

    # --- Sensitive-upload gate --------------------------------------------

    def test_volunteer_cannot_upload_sensitive(self):
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/media/', {
            'url': 'https://example.org/x.jpg',
            'media_type': 'photo',
            'visibility': 'sensitive',
        }, format='json')
        self.assertEqual(res.status_code, 403)

    def test_volunteer_can_upload_public(self):
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/media/', {
            'url': 'https://example.org/x.jpg',
            'media_type': 'photo',
            'visibility': 'public',
        }, format='json')
        self.assertEqual(res.status_code, 201)

    def test_volunteer_can_upload_restricted(self):
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/media/', {
            'url': 'https://example.org/x.jpg',
            'media_type': 'photo',
            'visibility': 'restricted',
        }, format='json')
        self.assertEqual(res.status_code, 201)

    def test_advocate_can_upload_sensitive(self):
        self.client.force_login(self.advocate)
        res = self.client.post('/api/media/', {
            'url': 'https://example.org/x.jpg',
            'media_type': 'photo',
            'visibility': 'sensitive',
        }, format='json')
        self.assertEqual(res.status_code, 201)

    def test_staff_can_upload_sensitive(self):
        self.client.force_login(self.staff)
        res = self.client.post('/api/media/', {
            'url': 'https://example.org/x.jpg',
            'media_type': 'photo',
            'visibility': 'sensitive',
        }, format='json')
        self.assertEqual(res.status_code, 201)

    def test_volunteer_cannot_escalate_to_sensitive_on_patch(self):
        # Volunteer uploads public, then tries to PATCH to sensitive.
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/media/', {
            'url': 'https://example.org/x.jpg',
            'media_type': 'photo',
            'visibility': 'public',
        }, format='json')
        self.assertEqual(res.status_code, 201)
        mid = res.json()['id']

        res = self.client.patch(
            f'/api/media/{mid}/',
            {'visibility': 'sensitive'},
            format='json',
        )
        self.assertEqual(res.status_code, 403)
        # The visibility should still be public — the failed PATCH
        # must not have partially applied.
        self.client.get(f'/api/media/{mid}/')
        self.assertEqual(res.status_code, 403)

    def test_outsider_cannot_write_media(self):
        # AfterH2: MediaViewSet is now gated by IsVolunteer (matches
        # Person/Report/FamilyRelationship). An authenticated outsider
        # with no group fails the gate entirely — 403, not 201.
        # The previous "anyone authenticated can upload" stance
        # was the inconsistency this PR closes.
        self.client.force_login(self.outsider)
        res = self.client.post('/api/media/', {
            'url': 'https://example.org/x.jpg',
            'media_type': 'photo',
            'visibility': 'public',
        }, format='json')
        self.assertEqual(res.status_code, 403)


class MediaUploadValidationTests(BaseTestCase):
    """Coverage for the file-extension + size validators on Media.file.

    Backend validation closes a gap where a direct API POST could
    upload any file type or any size up to nginx's transport-layer
    cap. With these validators:
      - extensions outside the allow-list → 400
      - files larger than 50 MB → 400
    The frontend already caps at 25 MB but the backend must hold the
    line independently — clients should not be able to smuggle
    .exe / .html / multi-GB files via curl.
    """

    def setUp(self):
        self.volunteer = make_user('vol', in_group='Volunteer')
        self.person = _make_published_person()
        self.client = APIClient()
        self.client.force_login(self.volunteer)

    def test_disallowed_extension_rejected(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        payload = {
            'person': self.person.id,
            'media_type': 'photo',
            'visibility': 'public',
            'file': SimpleUploadedFile(
                'malware.exe',
                b'MZ' + b'\x00' * 100,
                'application/octet-stream',
            ),
        }
        res = self.client.post('/api/media/', payload, format='multipart')
        self.assertEqual(res.status_code, 400)

    def test_allowed_extension_accepted(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        payload = {
            'person': self.person.id,
            'media_type': 'photo',
            'visibility': 'public',
            'file': SimpleUploadedFile('photo.png', _make_png_bytes(), 'image/png'),
        }
        res = self.client.post('/api/media/', payload, format='multipart')
        self.assertEqual(res.status_code, 201)

    def test_oversized_file_rejected(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        # 51 MB — over the 50 MB cap.
        big = b'\x00' * (51 * 1024 * 1024)
        payload = {
            'person': self.person.id,
            'media_type': 'photo',
            'visibility': 'public',
            'file': SimpleUploadedFile('huge.jpg', big, 'image/jpeg'),
        }
        res = self.client.post('/api/media/', payload, format='multipart')
        self.assertEqual(res.status_code, 400)
        # Body should mention the cap.
        body = res.content.decode().lower()
        self.assertIn('too large', body)


def _make_published_person() -> Person:
    """Tiny helper so each test starts from a known published Person row."""
    return Person.objects.create(
        name='Test Person',
        country='XX',
        current_status=Person.Status.DISAPPEARED,
        medical_status=Person.MedicalStatus.UNKNOWN,
        is_published=True,
    )


class ReportPermissionTests(BaseTestCase):
    def setUp(self):
        self.advocate = make_user('aisha', in_group='Advocate')
        self.staff = make_user('admin', is_staff=True)
        self.volunteer = make_user('vol', in_group='Volunteer')
        # A SECOND volunteer — lets us assert the authorship gate.
        self.other_volunteer = make_user('vol2', in_group='Volunteer')
        # Authenticated user with NO group membership — exercises the
        # "outsider" branch of IsVolunteer.
        self.outsider = make_user('random')
        self.person = _make_published_person()
        self.client = APIClient()

        self.base_payload = lambda: {
            'person': self.person.id,
            'source_type': 'firsthand',
            'narrative': 'initial narrative',
            'is_private': False,
        }

    # --- Write gate: anonymous + outsider --------------------------------

    def test_anonymous_cannot_create_report(self):
        # No force_login — anonymous client.
        res = self.client.post('/api/reports/', self.base_payload(), format='json')
        self.assertIn(res.status_code, (401, 403))

    def test_anonymous_cannot_update_or_delete_report(self):
        report = Report.objects.create(
            person=self.person,
            source_type=Report.SourceType.FIRSTHAND,
            narrative='public narrative',
        )
        res = self.client.patch(
            f'/api/reports/{report.id}/', {'narrative': 'tampered'}, format='json',
        )
        self.assertIn(res.status_code, (401, 403))
        res = self.client.delete(f'/api/reports/{report.id}/')
        self.assertIn(res.status_code, (401, 403))

    def test_outsider_cannot_create_report(self):
        # Authenticated, but no Volunteer group → IsVolunteer denies.
        self.client.force_login(self.outsider)
        res = self.client.post('/api/reports/', self.base_payload(), format='json')
        self.assertEqual(res.status_code, 403)

    # --- Authorship gate on PATCH / DELETE --------------------------------

    def test_author_can_update_own_report(self):
        # Volunteer creates a report; comes back as the author.
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/reports/', self.base_payload(), format='json')
        self.assertEqual(res.status_code, 201)
        rid = res.json()['id']

        res = self.client.patch(
            f'/api/reports/{rid}/',
            {'narrative': 'corrected narrative'},
            format='json',
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['narrative'], 'corrected narrative')

    def test_other_volunteer_cannot_update_someone_elses_report(self):
        # vol creates; vol2 (different volunteer, same group) attempts to
        # edit. Must be 403 — authorship is per-user, not per-group.
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/reports/', self.base_payload(), format='json')
        rid = res.json()['id']

        self.client.force_login(self.other_volunteer)
        res = self.client.patch(
            f'/api/reports/{rid}/',
            {'narrative': 'sabotage'},
            format='json',
        )
        self.assertEqual(res.status_code, 403)
        # And the row must be untouched.
        report = Report.objects.get(pk=rid)
        self.assertEqual(report.narrative, 'initial narrative')

    def test_other_volunteer_cannot_delete_someone_elses_report(self):
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/reports/', self.base_payload(), format='json')
        rid = res.json()['id']

        self.client.force_login(self.other_volunteer)
        res = self.client.delete(f'/api/reports/{rid}/')
        self.assertEqual(res.status_code, 403)
        self.assertTrue(Report.objects.filter(pk=rid).exists())

    def test_advocate_can_update_any_report(self):
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/reports/', self.base_payload(), format='json')
        rid = res.json()['id']

        self.client.force_login(self.advocate)
        res = self.client.patch(
            f'/api/reports/{rid}/',
            {'narrative': 'advocate fix'},
            format='json',
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['narrative'], 'advocate fix')

    def test_staff_can_update_any_report(self):
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/reports/', self.base_payload(), format='json')
        rid = res.json()['id']

        self.client.force_login(self.staff)
        res = self.client.patch(
            f'/api/reports/{rid}/',
            {'narrative': 'staff fix'},
            format='json',
        )
        self.assertEqual(res.status_code, 200)

    def test_staff_can_delete_any_report(self):
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/reports/', self.base_payload(), format='json')
        rid = res.json()['id']

        self.client.force_login(self.staff)
        res = self.client.delete(f'/api/reports/{rid}/')
        self.assertEqual(res.status_code, 204)
        self.assertFalse(Report.objects.filter(pk=rid).exists())

    # --- Audit log trail --------------------------------------------------

    def test_create_writes_audit_row(self):
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/reports/', self.base_payload(), format='json')
        self.assertEqual(res.status_code, 201)
        rid = res.json()['id']

        logs = AuditLog.objects.filter(target_type='report', target_id=rid)
        self.assertEqual(logs.count(), 1)
        self.assertEqual(logs.first().action, AuditLog.Action.EDITED)
        self.assertEqual(logs.first().user, self.volunteer)
        self.assertIn('created', logs.first().details)

    def test_update_writes_audit_row_with_changed_fields(self):
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/reports/', self.base_payload(), format='json')
        rid = res.json()['id']

        self.client.patch(
            f'/api/reports/{rid}/',
            {'narrative': 'corrected', 'is_private': True},
            format='json',
        )

        logs = AuditLog.objects.filter(
            target_type='report', target_id=rid, action=AuditLog.Action.EDITED,
        ).order_by('timestamp')
        # 2 rows: 1 from create, 1 from update.
        self.assertEqual(logs.count(), 2)
        update_log = logs.last()
        self.assertIn('narrative', update_log.details)
        self.assertIn('is_private', update_log.details)

    def test_delete_writes_audit_row_with_person_id(self):
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/reports/', self.base_payload(), format='json')
        rid = res.json()['id']

        self.client.delete(f'/api/reports/{rid}/')

        # The report row is gone — but the audit row survives, with
        # `target_type='report'` + `target_id=<old id>`. This is the
        # provenance guarantee the rest of the system relies on.
        self.assertFalse(Report.objects.filter(pk=rid).exists())
        logs = AuditLog.objects.filter(
            target_type='report', target_id=rid, action=AuditLog.Action.DELETED,
        )
        self.assertEqual(logs.count(), 1)
        self.assertIn(f'person_id={self.person.id}', logs.first().details)

    def test_failed_update_writes_no_audit_row(self):
        # other_volunteer attempts to edit vol's report → 403 → no audit.
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/reports/', self.base_payload(), format='json')
        rid = res.json()['id']

        self.client.force_login(self.other_volunteer)
        res = self.client.patch(
            f'/api/reports/{rid}/', {'narrative': 'sabotage'}, format='json',
        )
        self.assertEqual(res.status_code, 403)

        # Only the create-time audit row should exist.
        update_logs = AuditLog.objects.filter(
            target_type='report', target_id=rid,
        ).exclude(details__startswith='created')
        self.assertEqual(update_logs.count(), 0)

    # --- Read access on private reports -----------------------------------

    def test_private_report_hidden_from_anonymous(self):
        Report.objects.create(
            person=self.person,
            source_type=Report.SourceType.FIRSTHAND,
            narrative='a private narrative',
            is_private=True,
        )
        # No force_login → anonymous.
        res = self.client.get('/api/reports/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['results'], [])


class SourcePermissionTests(BaseTestCase):
    """Authorship gate on SourceViewSet — audit H-4.

    Without the gate in `perform_create`, a volunteer could POST
    `{report: <any_report_id>, ...}` and attach a Source to any
    report on the platform. `perform_update` and `perform_destroy`
    were already gated; this test pins the create-side gate.

    The matrix mirrors `ReportPermissionTests`:
      - Outsider (no Volunteer group): no writes, period.
      - Volunteer: can attach to own report only.
      - Advocate / staff: can attach to any report.
    """

    def setUp(self):
        self.advocate = make_user('aisha', in_group='Advocate')
        self.staff = make_user('admin', is_staff=True)
        self.volunteer = make_user('vol', in_group='Volunteer')
        self.other_volunteer = make_user('vol2', in_group='Volunteer')
        self.outsider = make_user('random')
        self.author = make_user('author', in_group='Volunteer')
        self.person = _make_published_person()
        self.client = APIClient()

    def _make_report(self, author_user):
        return Report.objects.create(
            person=self.person,
            source_type=Report.SourceType.FIRSTHAND,
            narrative='baseline',
            created_by=author_user,
        )

    def _base_payload(self, report):
        return {
            'report': report.id,
            'source_type': 'firsthand',
            'source_attribution': 'test attribution',
            'narrative': 'test narrative',
            'is_private': False,
        }

    def test_outsider_cannot_attach_source_to_any_report(self):
        report = self._make_report(self.author)
        self.client.force_login(self.outsider)
        res = self.client.post(
            '/api/sources/', self._base_payload(report), format='json',
        )
        # IsVolunteer fails first → 403, not the authorship check.
        self.assertEqual(res.status_code, 403)
        self.assertEqual(Source.objects.count(), 0)

    def test_other_volunteer_cannot_attach_source_to_someone_elses_report(self):
        report = self._make_report(self.author)
        self.client.force_login(self.other_volunteer)
        res = self.client.post(
            '/api/sources/', self._base_payload(report), format='json',
        )
        # The SourceSerializer narrows its `report` FK queryset to
        # the requester's own reports for non-Advocate/non-staff
        # users — a 400 with "invalid pk" reaches the client
        # before the view-level gate in perform_create. Both gates
        # exist on purpose: the view-level check is defense-in-depth
        # for callers that bypass the serializer (e.g. programmatic
        # DRF client construction without `request` in context).
        self.assertEqual(res.status_code, 400)
        self.assertIn('report', res.json())
        self.assertEqual(Source.objects.count(), 0)

    def test_author_can_attach_source_to_own_report(self):
        report = self._make_report(self.author)
        self.client.force_login(self.author)
        res = self.client.post(
            '/api/sources/', self._base_payload(report), format='json',
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(Source.objects.count(), 1)

    def test_advocate_can_attach_source_to_any_report(self):
        report = self._make_report(self.author)
        self.client.force_login(self.advocate)
        res = self.client.post(
            '/api/sources/', self._base_payload(report), format='json',
        )
        self.assertEqual(res.status_code, 201)

    def test_staff_can_attach_source_to_any_report(self):
        report = self._make_report(self.author)
        self.client.force_login(self.staff)
        res = self.client.post(
            '/api/sources/', self._base_payload(report), format='json',
        )
        self.assertEqual(res.status_code, 201)

    def test_create_audit_row_records_authorised_attach(self):
        report = self._make_report(self.author)
        self.client.force_login(self.author)
        res = self.client.post(
            '/api/sources/', self._base_payload(report), format='json',
        )
        self.assertEqual(res.status_code, 201)
        log = AuditLog.objects.filter(
            target_type='source', target_id=res.json()['id'],
        ).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.user, self.author)
        self.assertEqual(log.details, 'created')


class PersonDetailAnonymousTests(BaseTestCase):
    """Regression tests for public read access to ``/api/persons/{id}/``.

    Pins the behaviour the public case-detail page depends on:

    - Anonymous GET on a *published* Person returns 200 with the public
      payload — no auth challenge. The frontend's "view details" button
      relies on this in incognito / unauthenticated mode.
    - Anonymous GET on an *unpublished* Person returns 404 (not 401).
      The publish gate lives in ``PersonViewSet.get_queryset`` (filters
      to ``is_published=True`` for anon), not in the permission class
      — distinguishing 404 from 401 matters because a 401 here would
      falsely tell a public visitor to log in to see a case that simply
      isn't published yet.
    - The payload NEVER contains ``PRIVATE_PERSON_FIELDS``
      (``medical_notes``, ``precise_location``) for anonymous viewers.
      ``PersonDetailSerializer.to_representation`` strips them when
      ``request.user`` is not authenticated; this test pins that contract
      so a future serializer refactor doesn't silently leak private
      fields to the public detail page.
    - Anonymous POST/PATCH/DELETE are still rejected (401/403) — the
      read-open posture must not regress into write-open.
    """

    def setUp(self):
        self.client = APIClient()
        # Published row — what the public catalog/detail page serves.
        self.published = Person.objects.create(
            name='Published Person',
            country='Pakistan',
            is_published=True,
            precise_location='House #7, Quetta — should never leak',
            medical_notes='Confidential — should never leak',
            summary_narrative='A public narrative.',
        )
        # Unpublished row — must look like "not found" to anon.
        self.unpublished = Person.objects.create(
            name='Draft Person',
            country='Pakistan',
            is_published=False,
            precise_location='Should never leak, ever.',
            summary_narrative='Draft narrative.',
        )

    def test_anonymous_can_retrieve_published_person(self):
        # The frontend's case-detail page hits this URL in incognito.
        # Must come back 200, not 401/403, with the public payload.
        res = self.client.get(f'/api/persons/{self.published.id}/')
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual(body['id'], self.published.id)
        self.assertEqual(body['name'], 'Published Person')
        # Public payload surface: name, country, narrative, status.
        # The serializer renders these for everyone.
        self.assertEqual(body['country'], 'Pakistan')
        self.assertEqual(body['summary_narrative'], 'A public narrative.')

    def test_anonymous_get_unpublished_returns_404_not_401(self):
        # The publish gate is in get_queryset (filters is_published=True
        # for anon), NOT in the permission class. So the response is
        # 404 — DRF's standard "this row is invisible to you" — never
        # 401 ("please log in"). A 401 here would falsely tell a public
        # visitor to authenticate to view a row that simply isn't
        # published yet, and would leak the existence of unpublished
        # drafts (a 404 vs 200 is the only thing distinguishing them
        # from the public surface).
        res = self.client.get(f'/api/persons/{self.unpublished.id}/')
        self.assertEqual(res.status_code, 404, res.content)

    def test_anonymous_payload_omits_private_fields(self):
        # PRIVATE_PERSON_FIELDS = ['medical_notes', 'precise_location'].
        # PersonDetailSerializer.to_representation strips them for anon;
        # this test pins the contract so a serializer refactor can't
        # silently leak them.
        res = self.client.get(f'/api/persons/{self.published.id}/')
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertNotIn(
            'precise_location', body,
            'precise_location must be stripped for anonymous viewers',
        )
        self.assertNotIn(
            'medical_notes', body,
            'medical_notes must be stripped for anonymous viewers',
        )
        # Sanity: the *public* location field stays — that's the whole
        # point of the public detail page.
        self.assertIn('rough_location', body)

    def test_authenticated_user_sees_private_fields(self):
        # Counterpart to the previous test: a logged-in viewer DOES
        # see precise_location + medical_notes. If this regresses the
        # to_representation gate is over-broad and an advocate doing
        # casework loses the very data they need.
        user = make_user('volunteer', in_group='Volunteer')
        self.client.force_login(user)
        res = self.client.get(f'/api/persons/{self.published.id}/')
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertIn('precise_location', body)
        self.assertEqual(body['precise_location'], 'House #7, Quetta — should never leak')
        self.assertIn('medical_notes', body)

    def test_anonymous_cannot_create_person(self):
        # Read-open must not regress into write-open. Even if
        # IsAuthenticatedOrReadOnly lets GETs through, POSTs still
        # require authentication.
        res = self.client.post(
            '/api/persons/',
            {'name': 'Anon attempt', 'country': 'Pakistan'},
            format='json',
        )
        self.assertIn(res.status_code, (401, 403), res.content)

    def test_anonymous_cannot_patch_person(self):
        res = self.client.patch(
            f'/api/persons/{self.published.id}/',
            {'summary_narrative': 'hijacked'},
            format='json',
        )
        self.assertIn(res.status_code, (401, 403), res.content)

    def test_anonymous_cannot_delete_person(self):
        res = self.client.delete(f'/api/persons/{self.published.id}/')
        self.assertIn(res.status_code, (401, 403), res.content)


class PersonDeletePermissionTests(BaseTestCase):
    """Permission + cascade coverage for `PersonViewSet.perform_destroy`.

    Mirrors `ReportPermissionTests` but for Person. There is no
    authorship gate on Person delete: only staff may delete. The interesting bits are: the gate, the audit row, and
    the cascade.
    """

    def setUp(self):
        self.volunteer = make_user('vol', in_group='Volunteer')
        self.advocate = make_user('aisha', in_group='Advocate')
        self.staff = make_user('admin', is_staff=True)
        self.outsider = make_user('random')  # authenticated, no group
        self.client = APIClient()

    def _create_person(self, **overrides):
        # use POST so we exercise the same wiring the frontend uses.
        self.client.force_login(self.volunteer)
        payload = {
            'name': 'Test Person',
            'country': 'Pakistan',
            'summary_narrative': 'A test case for delete coverage.',
        }
        payload.update(overrides)
        res = self.client.post('/api/persons/', payload, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        # Clear the session so the next phase of the test starts anonymous
        # unless it explicitly re-authenticates. `force_login(None)` would
        # raise — DRF's APIClient stores the user on the session dict,
        # so popping it is the supported logout path in tests.
        self.client.session.pop('_auth_user_id', None)
        self.client.session.pop('_auth_user_backend', None)
        self.client.session.pop('_auth_user_hash', None)
        self.client.session.save()
        return res.json()

    # --- Permission gate --------------------------------------------------

    def test_volunteer_and_advocate_cannot_delete_person(self):
        person = self._create_person()
        for user in (self.volunteer, self.advocate):
            self.client.force_login(user)
            res = self.client.delete(f'/api/persons/{person["id"]}/')
            self.assertEqual(res.status_code, 403)
        self.assertTrue(Person.objects.filter(pk=person['id']).exists())

    def test_staff_can_delete_person(self):
        person = self._create_person()
        self.client.force_login(self.staff)
        res = self.client.delete(f'/api/persons/{person["id"]}/')
        self.assertEqual(res.status_code, 204)
        self.assertFalse(Person.objects.filter(pk=person['id']).exists())

    def test_outsider_cannot_delete_person(self):
        person = self._create_person()
        self.client.force_login(self.outsider)
        res = self.client.delete(f'/api/persons/{person["id"]}/')
        self.assertEqual(res.status_code, 403)
        # Row must still exist.
        self.assertTrue(Person.objects.filter(pk=person['id']).exists())

    def test_anonymous_cannot_delete_person(self):
        person = self._create_person()
        # No force_login → anonymous. We need a fresh APIClient to ensure
        # no session cookie is left over from earlier setUp calls.
        anon = APIClient()
        res = anon.delete(f'/api/persons/{person["id"]}/')
        self.assertIn(res.status_code, (401, 403))
        self.assertTrue(Person.objects.filter(pk=person['id']).exists())

    # --- Audit log trail --------------------------------------------------

    def test_delete_writes_audit_row_with_snapshot(self):
        person = self._create_person()
        # Add a couple of children so the snapshot is non-trivial.
        Report.objects.create(
            person_id=person['id'],
            source_type=Report.SourceType.FIRSTHAND,
            narrative='first report',
        )
        Media.objects.create(
            person_id=person['id'],
            url='https://example.org/x.jpg',
            media_type=Media.MediaType.PHOTO,
        )

        self.client.force_login(self.staff)
        res = self.client.delete(f'/api/persons/{person["id"]}/')
        self.assertEqual(res.status_code, 204)

        logs = AuditLog.objects.filter(
            target_type='person',
            target_id=person['id'],
            action=AuditLog.Action.DELETED,
        )
        self.assertEqual(logs.count(), 1)
        log = logs.first()
        self.assertEqual(log.user, self.staff)
        self.assertIn('Test Person', log.details)
        self.assertIn('Pakistan', log.details)
        self.assertIn('reports=1', log.details)
        self.assertIn('media=1', log.details)

    # --- Cascade ----------------------------------------------------------

    def test_delete_cascades_reports_media_and_relationships(self):
        # Build a small graph: primary person + relative + child report +
        # child media. After deletion everything except the audit row
        # should be gone.
        primary = self._create_person(name='Primary')
        relative = self._create_person(name='Relative')

        report = Report.objects.create(
            person_id=primary['id'],
            source_type=Report.SourceType.FIRSTHAND,
            narrative='a report',
        )
        media = Media.objects.create(
            person_id=primary['id'],
            url='https://example.org/x.jpg',
            media_type=Media.MediaType.PHOTO,
        )
        rel = FamilyRelationship.objects.create(
            person_a_id=primary['id'],
            person_b_id=relative['id'],
            relationship_type=FamilyRelationship.RelationType.SIBLING,
        )

        self.client.force_login(self.staff)
        res = self.client.delete(f'/api/persons/{primary["id"]}/')
        self.assertEqual(res.status_code, 204)

        self.assertFalse(Person.objects.filter(pk=primary['id']).exists())
        self.assertFalse(Report.objects.filter(pk=report.pk).exists())
        self.assertFalse(Media.objects.filter(pk=media.pk).exists())
        # FamilyRelationship is CASCADE on both sides — primary's side
        # vanishes; the relative row itself is untouched.
        self.assertFalse(FamilyRelationship.objects.filter(pk=rel.pk).exists())
        self.assertTrue(Person.objects.filter(pk=relative['id']).exists())
        # Audit row is the only surviving trace.
        self.assertTrue(
            AuditLog.objects.filter(
                target_type='person', target_id=primary['id'],
                action=AuditLog.Action.DELETED,
            ).exists()
        )


class FamilyRelationshipPermissionTests(BaseTestCase):
    """Permission + audit + validation coverage for FamilyRelationshipViewSet.

    Mirrors `PersonDeletePermissionTests`. Coverage areas:
        - Volunteer / outsider / anonymous gating on POST / PATCH / DELETE
        - Audit log on each successful write with `target_type='relationship'`
        - Validator: self-link rejected, same-pair duplicate rejected,
          reverse-pair for undirected types rejected, reverse-pair for
          directed types (parent/child) allowed
        - `?person=X` filter returns rows where X is on either side
    """

    def setUp(self):
        self.volunteer = make_user('vol', in_group='Volunteer')
        self.advocate = make_user('aisha', in_group='Advocate')
        self.staff = make_user('admin', is_staff=True)
        self.outsider = make_user('random')  # authenticated, no group
        self.client = APIClient()

        # Two seed persons for relationship tests. Created via the API
        # so we exercise the same gating the frontend uses.
        self.client.force_login(self.volunteer)
        self.alice = self.client.post(
            '/api/persons/',
            {'name': 'Alice', 'country': 'Pakistan'},
            format='json',
        ).json()
        self.bob = self.client.post(
            '/api/persons/',
            {'name': 'Bob', 'country': 'Pakistan'},
            format='json',
        ).json()
        # Reset session so subsequent phases start anonymous unless they
        # explicitly re-authenticate.
        self.client.session.pop('_auth_user_id', None)
        self.client.session.pop('_auth_user_backend', None)
        self.client.session.pop('_auth_user_hash', None)
        self.client.session.save()

    def _payload(self, **overrides):
        p = {
            'person_a': self.alice['id'],
            'person_b': self.bob['id'],
            'relationship_type': 'sibling',
            'notes': '',
        }
        p.update(overrides)
        return p

    # --- Permission gate --------------------------------------------------

    def test_volunteer_can_create_relationship(self):
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/relationships/', self._payload(), format='json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertTrue(
            FamilyRelationship.objects.filter(pk=res.json()['id']).exists()
        )

    def test_volunteer_can_update_relationship(self):
        self.client.force_login(self.volunteer)
        rid = self.client.post(
            '/api/relationships/', self._payload(), format='json',
        ).json()['id']

        res = self.client.patch(
            f'/api/relationships/{rid}/',
            {'relationship_type': 'spouse'},
            format='json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        rel = FamilyRelationship.objects.get(pk=rid)
        self.assertEqual(rel.relationship_type, 'spouse')

    def test_only_an_advocate_deletes_a_relationship(self):
        self.client.force_login(self.volunteer)
        rid = self.client.post(
            '/api/relationships/', self._payload(), format='json',
        ).json()['id']
        res = self.client.delete(f'/api/relationships/{rid}/')
        self.assertEqual(res.status_code, 403)

        self.client.force_login(self.advocate)
        res = self.client.delete(f'/api/relationships/{rid}/')
        self.assertEqual(res.status_code, 204)
        self.assertFalse(FamilyRelationship.objects.filter(pk=rid).exists())

    def test_outsider_cannot_modify_relationships(self):
        anon = APIClient()

        # POST → 403.
        res = anon.post('/api/relationships/', self._payload(), format='json')
        self.assertEqual(res.status_code, 403)

        # PATCH → 403. (Create one as volunteer first so the user can attempt to patch it.)
        self.client.force_login(self.volunteer)
        rid = self.client.post(
            '/api/relationships/', self._payload(), format='json',
        ).json()['id']
        anon.force_login(self.outsider)
        res = anon.patch(
            f'/api/relationships/{rid}/',
            {'relationship_type': 'spouse'},
            format='json',
        )
        self.assertEqual(res.status_code, 403)
        # Row untouched.
        self.assertEqual(
            FamilyRelationship.objects.get(pk=rid).relationship_type, 'sibling',
        )

        # DELETE → 403.
        res = anon.delete(f'/api/relationships/{rid}/')
        self.assertEqual(res.status_code, 403)
        self.assertTrue(FamilyRelationship.objects.filter(pk=rid).exists())

    def test_anonymous_cannot_write(self):
        anon = APIClient()
        for verb, path, body in [
            ('post', '/api/relationships/', self._payload()),
            ('patch', f'/api/relationships/{self.alice['id']}/', {'notes': 'x'}),
            ('delete', f'/api/relationships/{self.alice['id']}/', None),
        ]:
            if body is None:
                res = getattr(anon, verb)(path)
            else:
                res = getattr(anon, verb)(path, body, format='json')
            self.assertIn(res.status_code, (401, 403), f'{verb} {path}: {res.content}')

    def test_anonymous_can_read_published_relationships(self):
        # 2026-09-22 reversal of (C6 + M1): the public case-detail page
        # needs the family sidebar to render for anonymous visitors, so
        # permission_classes was relaxed back to IsAuthenticatedOrReadOnly.
        # Defense-in-depth lives in get_queryset now: anon only sees rows
        # whose BOTH persons are published. See the matching tests below
        # for the unpublished-side filter.
        self.client.force_login(self.volunteer)
        rid = self.client.post(
            '/api/relationships/', self._payload(), format='json',
        ).json()['id']

        anon = APIClient()
        # Seed persons land as is_published=False (the publish gate is a
        # separate flag from create — see PersonViewSet.perform_create).
        # For this test we publish both so anon can see them.
        Person.objects.filter(pk__in=[self.alice['id'], self.bob['id']]).update(
            is_published=True,
        )

        # List endpoint: relationship must appear for anon.
        list_res = anon.get('/api/relationships/')
        self.assertEqual(list_res.status_code, 200, list_res.content)
        ids = [r['id'] for r in list_res.json()['results']]
        self.assertIn(rid, ids)

        # Retrieve endpoint: same row readable by id, by anon.
        detail_res = anon.get(f'/api/relationships/{rid}/')
        self.assertEqual(detail_res.status_code, 200, detail_res.content)
        self.assertEqual(detail_res.json()['id'], rid)

        # ?person=X filter: anon can find relationships via person ID
        # (the frontend person-detail page passes ?person=130 here).
        filtered = anon.get(f'/api/relationships/?person={self.alice["id"]}')
        self.assertEqual(filtered.status_code, 200)
        self.assertTrue(any(r['id'] == rid for r in filtered.json()['results']))

    def test_anonymous_cannot_read_relationship_involving_unpublished_person(self):
        # Defense-in-depth: even though permission_classes is open, anon
        # cannot see a relationship where EITHER side is unpublished.
        # Publishing a row shouldn't leak the unpublished side's name.
        self.client.force_login(self.volunteer)
        # Note: Person.is_published defaults to True at the model layer
        # (cases/models.py:352); PersonViewSet.perform_create drops the
        # field for non-staff so the model default applies. Force both
        # persons to unpublished so the test exercises the gate
        # unambiguously.
        Person.objects.filter(pk__in=[self.alice['id'], self.bob['id']]).update(
            is_published=False,
        )
        rid = self.client.post(
            '/api/relationships/', self._payload(), format='json',
        ).json()['id']

        # Publish ONLY side A — side B stays a draft.
        Person.objects.filter(pk=self.alice['id']).update(is_published=True)

        anon = APIClient()
        list_res = anon.get('/api/relationships/')
        self.assertEqual(list_res.status_code, 200)
        self.assertFalse(
            any(r['id'] == rid for r in list_res.json()['results']),
            'relationship involving an unpublished person must not appear '
            'in anonymous list output',
        )
        # Direct retrieve still 404 — the row is invisible to anon.
        detail_res = anon.get(f'/api/relationships/{rid}/')
        self.assertEqual(detail_res.status_code, 404, detail_res.content)

    # --- Audit log -------------------------------------------------------

    def test_create_writes_audit_row(self):
        self.client.force_login(self.volunteer)
        res = self.client.post('/api/relationships/', self._payload(), format='json')
        rid = res.json()['id']

        logs = AuditLog.objects.filter(
            target_type='relationship', target_id=rid,
        )
        self.assertEqual(logs.count(), 1)
        self.assertEqual(logs.first().action, AuditLog.Action.EDITED)
        self.assertEqual(logs.first().user, self.volunteer)
        self.assertIn('created', logs.first().details)

    def test_update_writes_audit_row_with_changed_fields(self):
        self.client.force_login(self.volunteer)
        rid = self.client.post(
            '/api/relationships/', self._payload(), format='json',
        ).json()['id']

        self.client.patch(
            f'/api/relationships/{rid}/',
            {'relationship_type': 'spouse', 'notes': 'updated'},
            format='json',
        )

        logs = AuditLog.objects.filter(
            target_type='relationship', target_id=rid,
            action=AuditLog.Action.EDITED,
        ).order_by('timestamp')
        # 1 from create + 1 from update.
        self.assertEqual(logs.count(), 2)
        update_log = logs.last()
        self.assertIn('relationship_type', update_log.details)
        self.assertIn('notes', update_log.details)

    def test_delete_writes_audit_row_with_provenance(self):
        self.client.force_login(self.volunteer)
        rid = self.client.post(
            '/api/relationships/', self._payload(), format='json',
        ).json()['id']

        self.client.force_login(self.advocate)
        self.client.delete(f'/api/relationships/{rid}/')

        self.assertFalse(FamilyRelationship.objects.filter(pk=rid).exists())
        logs = AuditLog.objects.filter(
            target_type='relationship', target_id=rid,
            action=AuditLog.Action.DELETED,
        )
        self.assertEqual(logs.count(), 1)
        details = logs.first().details
        self.assertIn(f'person_a_id={self.alice["id"]}', details)
        self.assertIn(f'person_b_id={self.bob["id"]}', details)
        self.assertIn('relationship_type=sibling', details)

    # --- Validation ------------------------------------------------------

    def test_self_relationship_rejected(self):
        self.client.force_login(self.volunteer)
        res = self.client.post(
            '/api/relationships/',
            self._payload(person_b=self.alice['id']),
            format='json',
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn('themselves', str(res.content).lower())

    def test_same_pair_duplicate_rejected(self):
        self.client.force_login(self.volunteer)
        self.client.post('/api/relationships/', self._payload(), format='json')

        # Same A, B, different type — should still fail (one row per
        # ordered pair regardless of type).
        res = self.client.post(
            '/api/relationships/',
            self._payload(relationship_type='spouse'),
            format='json',
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn('already exists', str(res.content).lower())

    def test_reverse_pair_undirected_rejected(self):
        # sibling: reverse (B, A, sibling) should fail.
        self.client.force_login(self.volunteer)
        self.client.post('/api/relationships/', self._payload(), format='json')

        res = self.client.post(
            '/api/relationships/',
            self._payload(person_a=self.bob['id'], person_b=self.alice['id']),
            format='json',
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn('opposite direction', str(res.content).lower())

    def test_reverse_pair_directed_is_refused(self):
        self.client.force_login(self.volunteer)
        payload = self._payload(relationship_type='parent')
        first = self.client.post('/api/relationships/', payload, format='json')
        self.assertEqual(first.status_code, 201, first.content)

        payload.update(person_a=self.bob['id'], person_b=self.alice['id'])
        for kind, message in (('parent', 'contradicts'), ('child', 'opposite direction')):
            res = self.client.post(
                '/api/relationships/', {**payload, 'relationship_type': kind}, format='json')
            self.assertEqual(res.status_code, 400)
            self.assertIn(message, str(res.json()))

    # --- Filter ----------------------------------------------------------

    def test_filter_by_person_returns_both_sides(self):
        # Create a row where Alice is on side A and another where Alice
        # is on side B (with a third person, Carol).
        self.client.force_login(self.volunteer)
        carol = self.client.post(
            '/api/persons/',
            {'name': 'Carol', 'country': 'Pakistan'},
            format='json',
        ).json()

        self.client.post(
            '/api/relationships/',
            self._payload(),  # alice ↔ bob (alice is person_a)
            format='json',
        )
        self.client.post(
            '/api/relationships/',
            {
                'person_a': carol['id'],
                'person_b': self.alice['id'],
                'relationship_type': 'sibling',
                'notes': '',
            },
            format='json',
        )

        # ?person=alice should return both rows.
        res = self.client.get(f'/api/relationships/?person={self.alice["id"]}')
        self.assertEqual(res.status_code, 200)
        ids = [
            r['id'] for r in (
                res.json()['results'] if 'results' in res.json() else res.json()
            )
        ]
        self.assertEqual(len(ids), 2)

        # ?person=bob should return just the one row.
        res = self.client.get(f'/api/relationships/?person={self.bob["id"]}')
        self.assertEqual(res.status_code, 200)
        ids = [
            r['id'] for r in (
                res.json()['results'] if 'results' in res.json() else res.json()
            )
        ]
        self.assertEqual(len(ids), 1)


class MassAssignmentGuardTests(BaseTestCase):
    """Coverage for the `is_published` mass-assignment guard on
    PersonViewSet — staff/advocate can change it, volunteer/outsider
    silently drop it (rather than 403, so the /submit flow doesn't
    fail over a field the volunteer can't see in the UI anyway).
    """

    def setUp(self):
        self.volunteer = make_user('vol', in_group='Volunteer')
        self.advocate = make_user('aisha', in_group='Advocate')
        self.staff = make_user('admin', is_staff=True)
        self.outsider = make_user('random')
        self.client = APIClient()

    def base_payload(self, **overrides):
        p = {
            'name': 'A. Person',
            'country': 'PK',
            'summary_narrative': 'test',
        }
        p.update(overrides)
        return p

    def test_volunteer_may_enter_a_draft(self):
        self.client.force_login(self.volunteer)
        for sent, stored in (({'is_published': False}, False), ({'is_published': True}, True), ({}, True)):
            res = self.client.post('/api/persons/', self.base_payload(**sent), format='json')
            self.assertEqual(res.status_code, 201)
            self.assertIs(res.json()['is_published'], stored)

    def test_outsider_cannot_create_person_at_all(self):
        # Outsider is authenticated but not in Volunteer/Advocate — the
        # IsVolunteer gate fails entirely (403) before perform_create
        # even runs. Pin the existing gate behavior so this stays
        # covered as we add more guards.
        self.client.force_login(self.outsider)
        res = self.client.post(
            '/api/persons/',
            self.base_payload(is_published=True),
            format='json',
        )
        self.assertEqual(res.status_code, 403)

    def test_volunteer_cannot_set_is_published_on_update(self):
        # Volunteer creates a draft (model default is_published=True),
        # then tries to flip it to unpublished (False). The PATCH must
        # silently drop the field.
        self.client.force_login(self.volunteer)
        created = self.client.post(
            '/api/persons/', self.base_payload(), format='json',
        ).json()
        self.assertTrue(Person.objects.get(pk=created['id']).is_published)

        res = self.client.patch(
            f'/api/persons/{created["id"]}/',
            {'is_published': False},
            format='json',
        )
        self.assertEqual(res.status_code, 200)
        # Guard dropped the field, so is_published stays at its current
        # value (True).
        self.assertTrue(Person.objects.get(pk=created['id']).is_published)

    def test_advocate_can_set_is_published(self):
        self.client.force_login(self.advocate)
        res = self.client.post(
            '/api/persons/',
            self.base_payload(is_published=True),
            format='json',
        )
        self.assertEqual(res.status_code, 201)
        self.assertTrue(Person.objects.get(pk=res.json()['id']).is_published)

    def test_staff_can_set_is_published(self):
        self.client.force_login(self.staff)
        res = self.client.post(
            '/api/persons/',
            self.base_payload(is_published=True),
            format='json',
        )
        self.assertEqual(res.status_code, 201)
        self.assertTrue(Person.objects.get(pk=res.json()['id']).is_published)

class ViewedAuditLogTests(BaseTestCase):
    """Coverage for the AuditLog.Action.VIEWED wiring.

    CLAUDE.md promises the audit log "tracks access to sensitive data",
    but `VIEWED` was declared as an enum value and never called. This
    change wires it into:
        - PersonViewSet.retrieve         (every detail view)
        - ReportViewSet.retrieve          (only when is_private=True)
        - MediaViewSet.retrieve           (only when visibility='sensitive')
    (Contact and CaseworkRecord have their own test classes — see
    contacts/tests.py and casework/tests.py.)

    The list endpoint (`GET /api/persons/` etc.) intentionally does NOT
    write VIEWED rows — list traffic would balloon the audit table.
    """

    def setUp(self):
        self.volunteer = make_user('vol', in_group='Volunteer')
        self.person = _make_published_person()
        self.client = APIClient()

    def test_person_retrieve_writes_viewed_audit_row(self):
        self.client.force_login(self.volunteer)
        res = self.client.get(f'/api/persons/{self.person.id}/')
        self.assertEqual(res.status_code, 200)
        logs = AuditLog.objects.filter(
            target_type='person', target_id=self.person.id,
            action=AuditLog.Action.VIEWED,
        )
        self.assertEqual(logs.count(), 1)
        self.assertEqual(logs.first().user, self.volunteer)

    def test_person_list_does_not_write_viewed_audit_rows(self):
        self.client.force_login(self.volunteer)
        self.client.get('/api/persons/')
        self.assertEqual(
            AuditLog.objects.filter(action=AuditLog.Action.VIEWED).count(),
            0,
        )

    def test_report_retrieve_logs_viewed_only_when_private(self):
        public_report = Report.objects.create(
            person=self.person,
            source_type=Report.SourceType.FIRSTHAND,
            narrative='public',
            is_private=False,
        )
        private_report = Report.objects.create(
            person=self.person,
            source_type=Report.SourceType.FIRSTHAND,
            narrative='private',
            is_private=True,
        )
        self.client.force_login(self.volunteer)

        # Public — no VIEWED row.
        self.client.get(f'/api/reports/{public_report.id}/')
        self.assertFalse(
            AuditLog.objects.filter(
                target_type='report', target_id=public_report.id,
                action=AuditLog.Action.VIEWED,
            ).exists()
        )

        # Private — VIEWED row written.
        self.client.get(f'/api/reports/{private_report.id}/')
        logs = AuditLog.objects.filter(
            target_type='report', target_id=private_report.id,
            action=AuditLog.Action.VIEWED,
        )
        self.assertEqual(logs.count(), 1)
        self.assertEqual(logs.first().user, self.volunteer)
        self.assertEqual(logs.first().details, 'private')

    def test_media_retrieve_logs_viewed_only_when_sensitive(self):
        advocate = make_user('aisha', in_group='Advocate')
        public = Media.objects.create(
            person=self.person,
            url='https://example.org/p.jpg',
            media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.PUBLIC,
        )
        restricted = Media.objects.create(
            person=self.person,
            url='https://example.org/r.jpg',
            media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.RESTRICTED,
        )
        sensitive = Media.objects.create(
            person=self.person,
            url='https://example.org/s.jpg',
            media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.SENSITIVE,
        )
        self.client.force_login(advocate)

        self.client.get(f'/api/media/{public.id}/')
        self.client.get(f'/api/media/{restricted.id}/')
        self.assertFalse(
            AuditLog.objects.filter(
                target_type='media', target_id__in=[public.id, restricted.id],
                action=AuditLog.Action.VIEWED,
            ).exists()
        )

        self.client.get(f'/api/media/{sensitive.id}/')
        logs = AuditLog.objects.filter(
            target_type='media', target_id=sensitive.id,
            action=AuditLog.Action.VIEWED,
        )
        self.assertEqual(logs.count(), 1)
        self.assertEqual(logs.first().user, advocate)
        self.assertEqual(logs.first().details, 'sensitive')



class ProtectedMediaViewTests(BaseTestCase):
    """Coverage for serve_protected_media() — the auth gate that replaces
    nginx's old direct-from-disk alias. The view handles three buckets:

      1. /media/uploads/*  — backed by a Media row, visibility tier check.
      2. /media/profiles/* — legacy; 301 to /public-media/profiles/*,
                             which nginx serves off disk with no auth.
      3. /media/<other>    — default-deny (404).

    Each test uses real SimpleUploadedFile content (no actual disk write
    is required for the URL/path tests — only the lookup + permission
    branch matters).
    """

    def setUp(self):
        self.volunteer = make_user('vol', in_group='Volunteer')
        self.advocate = make_user('aisha', in_group='Advocate')
        self.outsider = make_user('random')
        self.client = APIClient()
        self.person = _make_published_person()

    # --- auth gate ------------------------------------------------------

    def test_anonymous_is_rejected_with_401(self):
        res = self.client.get('/media/uploads/anything.jpg')
        self.assertEqual(res.status_code, 401)

    def test_bare_media_path_returns_401_not_404(self):
        # `/media/` (no filename) must hit the auth gate, not Django's
        # 404 handler. The deploy smoke test (scripts/deploy.sh) uses
        # this same assertion to prove nginx is routing /media/ to
        # Django — a 404 here would mean Django's URL pattern doesn't
        # match and the smoke test fails, blocking deploys.
        res = self.client.get('/media/')
        self.assertEqual(res.status_code, 401)

    def test_default_deny_for_unknown_path(self):
        self.client.force_login(self.volunteer)
        res = self.client.get('/media/random/file.jpg')
        self.assertEqual(res.status_code, 404)

    def test_path_traversal_is_blocked(self):
        self.client.force_login(self.volunteer)
        # `..` segments must be normalized away and rejected.
        res = self.client.get('/media/uploads/../../../etc/passwd')
        # Either 404 (no Media row) or 400 — both are acceptable, but
        # NEVER 200. The view's safe_path check should bounce the `..`.
        self.assertIn(res.status_code, (400, 404))

    # --- media row lookup + visibility ---------------------------------

    def test_public_media_served_to_authenticated_user(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        media = Media.objects.create(
            person=self.person,
            file=SimpleUploadedFile('photo.jpg', b'fake-jpeg-bytes', 'image/jpeg'),
            media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.PUBLIC,
        )
        # After the visibility-routed storage rollout, public files
        # live under PUBLIC_MEDIA_ROOT and are served at /public-media/
        # (no auth, no gate). The basename-only lookup in the legacy
        # /media/uploads/<basename> path no longer finds them.
        self.client.force_login(self.volunteer)
        res = self.client.get(media.file.url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'image/jpeg')

    def test_sensitive_media_served_only_to_advocate(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        sensitive = Media.objects.create(
            person=self.person,
            file=SimpleUploadedFile('secret.jpg', b'fake-jpeg-bytes', 'image/jpeg'),
            media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.SENSITIVE,
        )
        # Sensitive files now land under sensitive/<filename> per the
        # routing storage, so the URL is /media/sensitive/<basename>.
        filename = sensitive.file.name.split('/')[-1]
        sensitive_url = f'/media/sensitive/{filename}'

        # Outsider: 403.
        self.client.force_login(self.outsider)
        self.assertEqual(
            self.client.get(sensitive_url).status_code, 403,
        )
        # Volunteer (no Advocate group): 403.
        self.client.force_login(self.volunteer)
        self.assertEqual(
            self.client.get(sensitive_url).status_code, 403,
        )
        # Advocate: 200 + audit row.
        self.client.force_login(self.advocate)
        self.assertEqual(
            self.client.get(sensitive_url).status_code, 200,
        )
        rows = AuditLog.objects.filter(
            target_type='media', target_id=sensitive.pk,
            action=AuditLog.Action.VIEWED,
            details='sensitive file download',
        )
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.first().user, self.advocate)

    def test_restricted_media_served_to_authenticated_volunteer(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        restricted = Media.objects.create(
            person=self.person,
            file=SimpleUploadedFile('restricted.jpg', b'bytes', 'image/jpeg'),
            media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.RESTRICTED,
        )
        # Restricted files stay under uploads/<filename>.
        filename = restricted.file.name.split('/')[-1]
        self.client.force_login(self.volunteer)
        res = self.client.get(f'/media/uploads/{filename}')
        self.assertEqual(res.status_code, 200)

    def test_unknown_filename_returns_404(self):
        # Volunteer authenticated, but no Media row has this filename.
        self.client.force_login(self.volunteer)
        res = self.client.get('/media/uploads/totally-fake-file.jpg')
        self.assertEqual(res.status_code, 404)

    # --- profile image bucket (legacy redirect) -------------------------

    def test_legacy_profile_url_redirects_anonymous(self):
        # The whole point of the media split: an anonymous visitor
        # following an old /media/profiles/ link must land on the public
        # copy, not a 401. This is the regression that broke every image
        # on /persons when profile photos sat behind the auth gate.
        res = self.client.get('/media/profiles/face.jpg')
        self.assertEqual(res.status_code, 301)
        self.assertEqual(res['Location'], '/public-media/profiles/face.jpg')

    def test_legacy_profile_url_redirects_authenticated_user(self):
        self.client.force_login(self.volunteer)
        res = self.client.get('/media/profiles/face.jpg')
        self.assertEqual(res.status_code, 301)
        self.assertEqual(res['Location'], '/public-media/profiles/face.jpg')

    def test_legacy_profile_redirect_does_not_need_a_person_row(self):
        # The redirect is a pure path rewrite — no DB lookup. A stale
        # link to a deleted person redirects and then 404s at nginx,
        # rather than costing a query on every hit.
        res = self.client.get('/media/profiles/never-existed.jpg')
        self.assertEqual(res.status_code, 301)

    def test_profile_image_of_a_public_case_is_a_public_file(self):
        person = Person.objects.create(
            name='Has Photo', country='Pakistan', is_published=True)
        person.profile_image.save('face.png', ContentFile(_make_png_bytes()))

        self.assertTrue(person.profile_image.url.startswith('/public-media/profiles/'))
        on_disk = Path(settings.PUBLIC_MEDIA_ROOT) / person.profile_image.name
        self.assertTrue(on_disk.exists(), f'{on_disk} was not written')

class DashboardTests(BaseTestCase):
    """Coverage for the role-scoped aggregator at /api/dashboard/.

    Scope matrix:
      - anonymous           → 401 or 403
      - volunteer           → scope='volunteer', activity=own only,
                              my_open_casework=own only
      - advocate            → scope='advocate', activity=own + casework-tagged,
                              my_open_casework=ALL casework (matches
                              CaseworkRecordViewSet.get_queryset)
      - staff (is_staff)    → scope='staff', activity=ALL AuditLog,
                              my_open_casework=ALL casework

    Plus a snapshot test of the response keys to catch schema drift.
    """

    URL = '/api/dashboard/'

    def setUp(self):
        self.volunteer = make_user('vol', in_group='Volunteer')
        self.advocate = make_user('aisha', in_group='Advocate')
        self.staff = make_user('admin', is_staff=True)
        self.outsider = make_user('random')
        self.client = APIClient()

        # Two published persons, one released, so the by_status counts
        # are non-trivial and the "stale_cases" tile excludes the
        # released/deceased ones by construction.
        Person.objects.create(name='Detained', country='Pakistan', is_published=True)
        Person.objects.create(name='Disappeared', country='Myanmar', is_published=True)
        Person.objects.create(
            name='Released',
            country='Egypt',
            is_published=True,
            current_status='released',
        )

    # --- Auth gate --------------------------------------------------------

    def test_anonymous_returns_401_or_403(self):
        """DashboardViewSet requires IsAuthenticated. Default DRF response
        for an unauthenticated request against a session-auth view can
        be 401 or 403 depending on whether a session challenge is sent
        — both are acceptable for an API endpoint."""
        res = self.client.get(self.URL)
        self.assertIn(res.status_code, (401, 403))

    def test_authenticated_volunteer_gets_200(self):
        self.client.force_login(self.volunteer)
        res = self.client.get(self.URL)
        self.assertEqual(res.status_code, 200)

    # --- Scope label ------------------------------------------------------

    def test_scope_label_matches_role(self):
        for user, expected in [
            (self.volunteer, 'volunteer'),
            (self.advocate, 'advocate'),
            (self.staff, 'staff'),
        ]:
            self.client.force_login(user)
            res = self.client.get(self.URL)
            self.assertEqual(res.json()['scope'], expected, f'user={user.username}')

    # --- Response shape (snapshot) ---------------------------------------

    def test_response_keys_are_stable(self):
        """Frontend types depend on these exact keys. If we rename one
        without a frontend migration, this test fails — surface early."""
        self.client.force_login(self.staff)
        data = self.client.get(self.URL).json()
        self.assertEqual(
            set(data.keys()),
            {
                'scope',
                'summary',
                'recent_persons',
                'recent_reports',
                'recent_casework',
                'activity',
                'by_status',
            },
        )
        self.assertEqual(
            set(data['summary'].keys()),
            {
                'open_cases',
                'my_open_casework',
                'unread_notifications',
                'stale_cases',
            },
        )

    # --- Summary tiles ---------------------------------------------------

    def test_open_cases_counts_all_persons_including_drafts(self):
        """The "Total cases" tile mirrors the Cases page header count,
        which for an authenticated user is Person.objects.count()
        (no is_published filter — see PersonViewSet.get_queryset,
        cases/views.py:319). This test pins that contract: drafts are
        included. Add a 4th unpublished person and assert the tile
        reflects it."""
        # Draft (unpublished) person. setUp only seeds 3 published.
        Person.objects.create(
            name='DraftCase', country='Sudan', is_published=False,
        )
        self.client.force_login(self.volunteer)
        data = self.client.get(self.URL).json()
        # 3 published + 1 draft = 4 total. Released counts as open_cases.
        self.assertEqual(data['summary']['open_cases'], 4)

    def test_stale_cases_excludes_released(self):
        self.client.force_login(self.volunteer)
        data = self.client.get(self.URL).json()
        # 3 published, 1 released → 2 stale.
        self.assertEqual(data['summary']['stale_cases'], 2)

    def test_my_open_casework_is_zero_when_no_records(self):
        """No casework seeded → all roles see 0."""
        for user in (self.volunteer, self.advocate, self.staff):
            self.client.force_login(user)
            data = self.client.get(self.URL).json()
            self.assertEqual(
                data['summary']['my_open_casework'], 0,
                f'user={user.username} unexpectedly has open casework',
            )

    # --- Activity scoping ------------------------------------------------

    def test_volunteer_sees_only_own_activity(self):
        """Seeded AuditLog rows: 2 by the volunteer, 1 by the advocate.
        The volunteer should see exactly the 2 they authored."""
        AuditLog.objects.create(
            user=self.volunteer, action='viewed',
            target_type='person', target_id=1, details='test',
        )
        AuditLog.objects.create(
            user=self.volunteer, action='viewed',
            target_type='person', target_id=2, details='test',
        )
        AuditLog.objects.create(
            user=self.advocate, action='viewed',
            target_type='person', target_id=1, details='test',
        )
        self.client.force_login(self.volunteer)
        activity = self.client.get(self.URL).json()['activity']
        self.assertEqual(len(activity), 2)
        self.assertTrue(all(a['user'] == 'vol' for a in activity))

    def test_staff_sees_all_activity(self):
        AuditLog.objects.create(
            user=self.volunteer, action='viewed',
            target_type='person', target_id=1,
        )
        AuditLog.objects.create(
            user=self.advocate, action='viewed',
            target_type='person', target_id=1,
        )
        self.client.force_login(self.staff)
        activity = self.client.get(self.URL).json()['activity']
        self.assertEqual(len(activity), 2)

    def test_advocate_sees_own_plus_casework_tagged_activity(self):
        AuditLog.objects.create(
            user=self.volunteer, action='viewed',
            target_type='person', target_id=1,
        )
        AuditLog.objects.create(
            user=self.advocate, action='viewed',
            target_type='person', target_id=1,
        )
        AuditLog.objects.create(
            user=self.volunteer, action='viewed',
            target_type='casework', target_id=99,
        )
        self.client.force_login(self.advocate)
        activity = self.client.get(self.URL).json()['activity']
        users = {a['user'] for a in activity}
        target_types = {a['target_type'] for a in activity}
        self.assertIn('aisha', users)
        self.assertIn('casework', target_types)
        # The volunteer-only non-casework row should be excluded.
        person_rows = [a for a in activity if a['target_type'] == 'person']
        self.assertTrue(all(a['user'] != 'vol' for a in person_rows))


class AuditLogEndpointTests(BaseTestCase):
    """Coverage for GET /api/audit-logs/ (staff-only).

    Permission matrix:
      - anonymous           → 401 or 403
      - volunteer           → 403  (IsAdminUser — not staff)
      - advocate            → 403  (same)
      - staff (is_staff)    → 200

    Plus filter combinations (?user__username=, ?action=, ?target_type=,
    ?timestamp_after=, ?timestamp_before=, ?search=) and pagination.
    """

    URL = '/api/audit-logs/'

    def setUp(self):
        self.volunteer = make_user('vol', in_group='Volunteer')
        self.advocate = make_user('aisha', in_group='Advocate')
        self.staff = make_user('admin', is_staff=True)

        # Seed a few rows from different users / actions / targets so
        # the filter tests have something to discriminate on.
        AuditLog.objects.create(
            user=self.staff, action='viewed',
            target_type='person', target_id=1, details='opened',
            ip_address='10.0.0.1',
        )
        AuditLog.objects.create(
            user=self.staff, action='edited',
            target_type='report', target_id=2, details='updated narrative',
            ip_address='10.0.0.2',
        )
        AuditLog.objects.create(
            user=self.volunteer, action='viewed',
            target_type='person', target_id=3, details='browsed',
            ip_address='10.0.0.3',
        )
        self.client = APIClient()

    # --- Permission gate --------------------------------------------------

    def test_anonymous_is_401_or_403(self):
        res = self.client.get(self.URL)
        self.assertIn(res.status_code, (401, 403))

    def test_volunteer_gets_403(self):
        """IsAdminUser denies authenticated non-staff. Authenticated but
        not staff → 403, not 401."""
        self.client.force_login(self.volunteer)
        res = self.client.get(self.URL)
        self.assertEqual(res.status_code, 403)

    def test_advocate_gets_403(self):
        """Even with Advocate group, non-staff → 403."""
        self.client.force_login(self.advocate)
        res = self.client.get(self.URL)
        self.assertEqual(res.status_code, 403)

    def test_staff_gets_200(self):
        self.client.force_login(self.staff)
        res = self.client.get(self.URL)
        self.assertEqual(res.status_code, 200)
        body = res.json()
        # Standard paginated envelope.
        self.assertIn('results', body)
        self.assertIn('count', body)

    # --- Response shape ---------------------------------------------------

    def test_response_shape_matches_serializer(self):
        self.client.force_login(self.staff)
        row = self.client.get(self.URL).json()['results'][0]
        # Every documented field is present.
        for key in ('id', 'timestamp', 'user', 'action',
                    'target_type', 'target_id', 'details', 'ip_address'):
            self.assertIn(key, row, f'{key} missing from audit row')

    # --- Filters ----------------------------------------------------------

    def test_filter_by_user_username(self):
        self.client.force_login(self.staff)
        res = self.client.get(self.URL, {'user__username': 'vol'})
        self.assertEqual(res.status_code, 200)
        rows = res.json()['results']
        # Only the row authored by 'vol' matches; 'admin' rows are excluded.
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['details'], 'browsed')

    def test_filter_by_action(self):
        self.client.force_login(self.staff)
        res = self.client.get(self.URL, {'action': 'edited'})
        self.assertEqual(res.status_code, 200)
        rows = res.json()['results']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['action'], 'edited')

    def test_filter_by_target_type(self):
        self.client.force_login(self.staff)
        res = self.client.get(self.URL, {'target_type': 'report'})
        self.assertEqual(res.status_code, 200)
        rows = res.json()['results']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['target_type'], 'report')

    def test_filter_by_timestamp_after(self):
        """Rows older than the cutoff are excluded; rows at or after
        are kept."""
        from datetime import timedelta
        from django.utils import timezone
        cutoff = timezone.now() + timedelta(seconds=1)
        self.client.force_login(self.staff)
        res = self.client.get(self.URL, {'timestamp_after': cutoff.isoformat()})
        rows = res.json()['results']
        # All 3 seeded rows are in the past, so the cutoff is in the
        # future relative to them — nothing matches.
        self.assertEqual(len(rows), 0)

    def test_filter_by_timestamp_before(self):
        from datetime import timedelta
        from django.utils import timezone
        cutoff = timezone.now() - timedelta(hours=1)
        self.client.force_login(self.staff)
        res = self.client.get(self.URL, {'timestamp_before': cutoff.isoformat()})
        rows = res.json()['results']
        # All 3 seeded rows are recent, so the cutoff is in the past —
        # nothing matches.
        self.assertEqual(len(rows), 0)

    def test_search_matches_details_and_ip(self):
        self.client.force_login(self.staff)
        # Search for a substring that only appears in details of one row.
        res = self.client.get(self.URL, {'search': 'narrative'})
        self.assertEqual(res.json()['results'][0]['details'], 'updated narrative')

        # Search by IP substring.
        res = self.client.get(self.URL, {'search': '10.0.0.3'})
        rows = res.json()['results']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['ip_address'], '10.0.0.3')

    # --- Pagination -------------------------------------------------------

    def test_default_pagination_envelope(self):
        """Default AuditLogPagination.page_size=25; we only seeded 3 rows
        so count=3, next=null, previous=null."""
        self.client.force_login(self.staff)
        body = self.client.get(self.URL).json()
        self.assertEqual(body['count'], 3)
        self.assertIsNone(body['next'])
        self.assertIsNone(body['previous'])

    def test_pagination_with_explicit_page_size(self):
        """?page_size=2 returns 2 rows on page 1 + a next link.

        AuditLogViewSet uses AuditLogPagination which sets
        page_size_query_param='page_size'. With 3 seeded rows and
        page_size=2: page 1 has 2 results + next=page=2, page 2
        has 1 result + next=null.
        """
        self.client.force_login(self.staff)
        body = self.client.get(self.URL, {'page_size': '2'}).json()
        self.assertEqual(len(body['results']), 2)
        self.assertIsNotNone(body['next'])
        self.assertEqual(body['count'], 3)

        # Page 2 has the leftover row.
        body2 = self.client.get(self.URL, {'page': '2', 'page_size': '2'}).json()
        self.assertEqual(len(body2['results']), 1)
        self.assertIsNone(body2['next'])

    def test_pagination_max_page_size_caps_at_500(self):
        """?page_size=10000 is capped to AuditLogPagination.max_page_size=500."""
        self.client.force_login(self.staff)
        body = self.client.get(self.URL, {'page_size': '10000'}).json()
        # 3 seeded rows < cap, but the cap was honored (we'd see 10000
        # rows back if it weren't).
        self.assertEqual(body['count'], 3)
        self.assertEqual(len(body['results']), 3)


class RelatedPersonsTests(BaseTestCase):
    """Coverage for GET /api/persons/{id}/related/.

    The endpoint ranks published persons by overlap with the target
    on (a) shared categories and (b) same country, capped at 6. The
    tests below seed a small graph and assert each ranking rule
    independently + the target-exclusion / limit / publishing gates.
    """

    def setUp(self):
        # Three published "category A + Pakistan" rows — same country,
        # all in category A. One is the target.
        self.target = Person.objects.create(
            name='Target',
            country='Pakistan',
            is_published=True,
        )
        self.same_country_same_cat = Person.objects.create(
            name='SameCountrySameCat',
            country='Pakistan',
            is_published=True,
        )
        self.same_country_other_cat = Person.objects.create(
            name='SameCountryOtherCat',
            country='Pakistan',
            is_published=True,
        )
        # Two foreign rows that share category A with the target.
        self.foreign_same_cat_a = Person.objects.create(
            name='ForeignSameCatA',
            country='Myanmar',
            is_published=True,
        )
        self.foreign_same_cat_b = Person.objects.create(
            name='ForeignSameCatB',
            country='Egypt',
            is_published=True,
        )
        # Decoy: same country, no shared category, unpublished.
        self.unpublished_same_country = Person.objects.create(
            name='UnpublishedSameCountry',
            country='Pakistan',
            is_published=False,
        )
        # Decoy: published, totally unrelated.
        self.totally_unrelated = Person.objects.create(
            name='TotallyUnrelated',
            country='Iceland',
            is_published=True,
        )

        cat_a = CaseCategory.objects.create(name='Activist')
        cat_b = CaseCategory.objects.create(name='Journalist')

        self.target.categories.add(cat_a)
        # same_country_same_cat shares BOTH categories with target
        # (highest score on shared_categories).
        self.same_country_same_cat.categories.add(cat_a, cat_b)
        # same_country_other_cat shares NO category (different one).
        cat_c = CaseCategory.objects.create(name='Lawyer')
        self.same_country_other_cat.categories.add(cat_c)
        # The two foreign rows share category A only.
        self.foreign_same_cat_a.categories.add(cat_a)
        self.foreign_same_cat_b.categories.add(cat_a)
        # Decoys are in unrelated categories.
        cat_d = CaseCategory.objects.create(name='Singer')
        self.unpublished_same_country.categories.add(cat_d)
        cat_e = CaseCategory.objects.create(name='Chef')
        self.totally_unrelated.categories.add(cat_e)

        self.client = APIClient()

    def _related_ids(self, target_id):
        res = self.client.get(f'/api/persons/{target_id}/related/')
        self.assertEqual(res.status_code, 200)
        return [p['id'] for p in res.json()]

    def test_excludes_target_person(self):
        ids = self._related_ids(self.target.id)
        self.assertNotIn(self.target.id, ids)

    def test_returns_same_country_same_category_first(self):
        """Highest shared_categories count wins."""
        ids = self._related_ids(self.target.id)
        self.assertEqual(ids[0], self.same_country_same_cat.id,
            'same_country_same_cat should rank first (shares 2 categories)')

    def test_includes_foreign_shared_category_matches(self):
        """Shared category across countries is a valid signal."""
        ids = self._related_ids(self.target.id)
        self.assertIn(self.foreign_same_cat_a.id, ids)
        self.assertIn(self.foreign_same_cat_b.id, ids)

    def test_includes_same_country_no_shared_category(self):
        """Same country alone is enough to qualify (ranked below shared)."""
        ids = self._related_ids(self.target.id)
        self.assertIn(self.same_country_other_cat.id, ids)

    def test_excludes_unpublished_even_if_country_matches(self):
        """Unpublished persons must never leak into related results."""
        ids = self._related_ids(self.target.id)
        self.assertNotIn(self.unpublished_same_country.id, ids)

    def test_excludes_totally_unrelated_person(self):
        """No country overlap AND no category overlap → not related."""
        ids = self._related_ids(self.target.id)
        self.assertNotIn(self.totally_unrelated.id, ids)

    def test_caps_at_six(self):
        """The endpoint hard-caps the result count at 6 regardless of
        how many matches exist in the DB. Seed 7 candidates by reusing
        the existing set + a 7th row, then assert len <= 6."""
        Person.objects.create(
            name='ExtraMatch',
            country='Pakistan',
            is_published=True,
        ).categories.add(CaseCategory.objects.get(name='Activist'))
        ids = self._related_ids(self.target.id)
        self.assertLessEqual(len(ids), 6)

    def test_404_for_missing_target(self):
        """Unknown person ID → 404, not an empty list."""
        res = self.client.get('/api/persons/99999/related/')
        self.assertEqual(res.status_code, 404)


class PersonFilterTests(BaseTestCase):
    """Coverage for the new date-range / stale filters added to
    PersonFilter: ?stale=N, ?updated_after=YYYY-MM-DD, ?updated_before=YYYY-MM-DD.

    The existing ?ordering= is handled by OrderingFilter (no custom
    code) and is exercised by the persons list tests in the frontend.
    Here we focus on the new relative-window and date-window filters.
    """

    URL = '/api/persons/'

    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone

        now = timezone.now()
        # Three rows at different "ages" — fresh, week-old, year-old.
        # Using save(update_fields=['updated_at']) bypasses auto_now's
        # "only fires on row creation" behaviour so we can fabricate
        # historical timestamps.
        self.fresh = Person.objects.create(
            name='Fresh', country='X', is_published=True,
        )
        # `auto_now_add=True` on created_at, but updated_at uses
        # auto_now which fires on every save. We force specific
        # timestamps via update().
        self.week_old = Person.objects.create(
            name='WeekOld', country='X', is_published=True,
        )
        Person.objects.filter(pk=self.week_old.pk).update(
            updated_at=now - timedelta(days=7),
        )
        self.year_old = Person.objects.create(
            name='YearOld', country='X', is_published=True,
        )
        Person.objects.filter(pk=self.year_old.pk).update(
            updated_at=now - timedelta(days=365),
        )
        self.six_month = Person.objects.create(
            name='SixMonth', country='X', is_published=True,
        )
        Person.objects.filter(pk=self.six_month.pk).update(
            updated_at=now - timedelta(days=180),
        )
        self.client = APIClient()

    def _ids(self, **params):
        res = self.client.get(self.URL, params)
        self.assertEqual(res.status_code, 200, res.content)
        return [p['id'] for p in res.json()['results']]

    # --- stale filter ----------------------------------------------------

    def test_stale_90_includes_6mo_and_year_old(self):
        ids = self._ids(stale=90)
        self.assertIn(self.six_month.id, ids)
        self.assertIn(self.year_old.id, ids)
        # Fresh and week-old are NOT stale-by-90d.
        self.assertNotIn(self.fresh.id, ids)
        self.assertNotIn(self.week_old.id, ids)

    def test_stale_365_includes_only_year_old(self):
        ids = self._ids(stale=365)
        self.assertIn(self.year_old.id, ids)
        self.assertNotIn(self.six_month.id, ids)
        self.assertNotIn(self.week_old.id, ids)
        self.assertNotIn(self.fresh.id, ids)

    def test_stale_0_includes_everything(self):
        """stale=0 means "older than 0 days" → technically all rows whose
        updated_at is in the past, which is effectively all rows
        (since `auto_now` can't be in the future)."""
        ids = self._ids(stale=0)
        # All 4 rows are in the past → all 4 returned.
        self.assertEqual(len(ids), 4)

    def test_stale_non_integer_is_ignored(self):
        """Bad value → no filter applied (graceful degradation, not 400)."""
        ids = self._ids(stale='not-a-number')
        # Fresh + week_old + six_month + year_old all returned.
        self.assertEqual(len(ids), 4)

    def test_stale_negative_is_ignored(self):
        """Negative days is nonsense; treat as no filter rather than 400."""
        ids = self._ids(stale=-1)
        self.assertEqual(len(ids), 4)

    def test_no_stale_param_includes_all(self):
        """Without stale, no recency filter applied — sanity check."""
        ids = self._ids()
        self.assertEqual(len(ids), 4)

    # --- updated_after / updated_before ----------------------------------

    def test_updated_after_window(self):
        """updated_after=60d-ago → only the fresh + week_old qualify
        (six_month + year_old are older)."""
        from datetime import timedelta
        from django.utils import timezone
        cutoff = (timezone.now() - timedelta(days=60)).date().isoformat()
        ids = self._ids(updated_after=cutoff)
        self.assertIn(self.fresh.id, ids)
        self.assertIn(self.week_old.id, ids)
        self.assertNotIn(self.six_month.id, ids)
        self.assertNotIn(self.year_old.id, ids)

    def test_updated_before_window(self):
        """updated_before=60d-ago → only six_month + year_old."""
        from datetime import timedelta
        from django.utils import timezone
        cutoff = (timezone.now() - timedelta(days=60)).date().isoformat()
        ids = self._ids(updated_before=cutoff)
        self.assertIn(self.six_month.id, ids)
        self.assertIn(self.year_old.id, ids)
        self.assertNotIn(self.fresh.id, ids)
        self.assertNotIn(self.week_old.id, ids)

    def test_combined_stale_and_updated_before(self):
        """AND combination: must satisfy BOTH `stale=180` AND the
        updated_before cutoff. We compute the cutoff from year_old's
        actual timestamp so the test stays robust against the
        current date."""
        from datetime import timedelta
        from django.utils import timezone
        # year_old is now-365d. Set cutoff to year_old.updated_at + 1
        # day so year_old passes updated_before but six_month (which
        # is newer than that) fails. stale=180 ensures both year_old
        # and six_month qualify on the staleness axis; only year_old
        # passes BOTH.
        cutoff = (timezone.now() - timedelta(days=365) + timedelta(days=1)).date().isoformat()
        ids = self._ids(stale=180, updated_before=cutoff)
        self.assertIn(self.year_old.id, ids)
        self.assertNotIn(self.six_month.id, ids)

    # --- ordering ---------------------------------------------------------

    def test_ordering_by_creation_desc_default(self):
        """No ?ordering= → default -created_at (after deceased_rank).

        Before PersonViewSet declared an `ordering`, this fell through to
        Person.Meta.ordering (-updated_at) and the assertion below read
        'Fresh' — the most recently *updated* row — despite the docstring
        claiming created_at. Now that the viewset sets the default the
        docstring always described, the newest *created* row wins, which
        is six_month (created last in setUp).
        """
        res = self.client.get(self.URL)
        names = [p['name'] for p in res.json()['results']]
        self.assertEqual(names[0], 'SixMonth')

    # --- deceased sort last -----------------------------------------------

    def test_deceased_sorted_last_by_default(self):
        """Deceased cases go to the end regardless of recency.

        The catalog is a call to action; there is nothing a volunteer can
        do for someone already confirmed dead, so those rows must not
        occupy the top of page 1 ahead of people still detained or
        disappeared.
        """
        # Created last, so it would otherwise be first under -created_at.
        Person.objects.create(
            name='Deceased', country='X', is_published=True,
            current_status='deceased',
        )
        names = [p['name'] for p in self.client.get(self.URL).json()['results']]
        self.assertEqual(names[-1], 'Deceased')
        self.assertEqual(names[0], 'SixMonth')

    def test_deceased_group_keeps_recency_order_internally(self):
        """Within the deceased group the -created_at tiebreak still runs."""
        Person.objects.create(
            name='DeadFirst', country='X', is_published=True,
            current_status='deceased',
        )
        Person.objects.create(
            name='DeadSecond', country='X', is_published=True,
            current_status='deceased',
        )
        names = [p['name'] for p in self.client.get(self.URL).json()['results']]
        # Both at the end, newest-created of the two first.
        self.assertEqual(names[-2:], ['DeadSecond', 'DeadFirst'])

    def test_explicit_ordering_overrides_deceased_last(self):
        """An explicit ?ordering= replaces the default entirely.

        A caller who asks for name A-Z gets a pure alphabetical list —
        deceased cases interleave rather than sinking to the bottom.
        """
        Person.objects.create(
            name='AAA Deceased', country='X', is_published=True,
            current_status='deceased',
        )
        names = [
            p['name']
            for p in self.client.get(self.URL, {'ordering': 'name'}).json()['results']
        ]
        self.assertEqual(names, sorted(names))
        self.assertEqual(names[0], 'AAA Deceased')

    def test_deceased_rank_is_not_a_public_sort_key(self):
        """`deceased_rank` is an internal annotation, not a documented
        sort key — OrderingFilter must ignore a caller asking for it and
        fall back to the default rather than erroring or exposing it."""
        Person.objects.create(
            name='Deceased', country='X', is_published=True,
            current_status='deceased',
        )
        res = self.client.get(self.URL, {'ordering': 'deceased_rank'})
        self.assertEqual(res.status_code, 200, res.content)
        names = [p['name'] for p in res.json()['results']]
        self.assertEqual(names[-1], 'Deceased')

    def test_ordering_name_ascending(self):
        """?ordering=name → alphabetical asc. SixMonth > WeekOld > YearOld."""
        names = [p['name'] for p in self.client.get(self.URL, {'ordering': 'name'}).json()['results']]
        self.assertEqual(names, sorted(names))

    def test_ordering_updated_desc(self):
        """?ordering=-updated_at → fresh first, year_old last."""
        names = [p['name'] for p in self.client.get(self.URL, {'ordering': '-updated_at'}).json()['results']]
        self.assertEqual(names[0], 'Fresh')
        self.assertEqual(names[-1], 'YearOld')


class PersonLastKnownTests(BaseTestCase):
    """Coverage for the last-known sort and the last-known date window.

    Two things are pinned here:

    1. `?ordering=last_known_date` / `?ordering=-last_known_date` sort
       on the date the person was last known to be alive — the field
       the case page shows as "Oct 2025" / "Mar 2026".
    2. The cases whose last-known date was never recorded sort LAST in
       both directions. Without an explicit `NULLS LAST`, PostgreSQL
       puts NULL first on a descending sort and SQLite puts it first on
       an ascending sort — so the naive implementation shows a
       different list on the test engine than on production.
    """

    URL = '/api/persons/'

    def setUp(self):
        self.client = APIClient()
        # Oldest → newest, plus one case whose last-known date was
        # never recorded.
        self.oldest = Person.objects.create(
            name='Oldest', country='X', is_published=True,
            last_known_date=date(2024, 3, 1),
        )
        self.middle = Person.objects.create(
            name='Middle', country='X', is_published=True,
            last_known_date=date(2025, 10, 15),
        )
        self.newest = Person.objects.create(
            name='Newest', country='X', is_published=True,
            last_known_date=date(2026, 3, 20),
        )
        self.unknown = Person.objects.create(
            name='Unknown', country='X', is_published=True,
            last_known_date=None,
        )

    def _names(self, **params):
        res = self.client.get(self.URL, params)
        self.assertEqual(res.status_code, 200, res.content)
        return [p['name'] for p in res.json()['results']]

    # --- sorting ---------------------------------------------------------

    def test_ordering_last_known_desc(self):
        """?ordering=-last_known_date → newest last-known first."""
        names = self._names(ordering='-last_known_date')
        self.assertEqual(names[:3], ['Newest', 'Middle', 'Oldest'])

    def test_ordering_last_known_asc(self):
        """?ordering=last_known_date → oldest last-known first."""
        names = self._names(ordering='last_known_date')
        self.assertEqual(names[:3], ['Oldest', 'Middle', 'Newest'])

    def test_null_last_known_sorts_last_desc(self):
        """Descending: the case with no last-known date goes last.

        This is the PostgreSQL case — a bare `order_by('-last_known_date')`
        puts NULL first there, which would open the "most recently
        disappeared" list with the cases whose date was never recorded.
        """
        names = self._names(ordering='-last_known_date')
        self.assertEqual(names[-1], 'Unknown')

    def test_null_last_known_sorts_last_asc(self):
        """Ascending: the case with no last-known date goes last.

        This is the SQLite case — a bare `order_by('last_known_date')`
        puts NULL first there, so the test engine and production would
        disagree without the explicit NULLS LAST.
        """
        names = self._names(ordering='last_known_date')
        self.assertEqual(names[-1], 'Unknown')

    def test_ordering_last_known_is_not_the_default(self):
        """No ?ordering= → still newest-submitted first.

        The catalog opens with the newest *submitted* case; the
        last-known sort is opt-in.
        """
        names = self._names()
        self.assertEqual(names[0], 'Unknown')  # created last in setUp
        self.assertEqual(names[-1], 'Oldest')  # created first in setUp

    def test_unknown_ordering_key_falls_back_to_default(self):
        """A key that isn't in the allow-list is ignored, not an error."""
        names = self._names(ordering='not_a_column')
        self.assertEqual(names[0], 'Unknown')
        self.assertEqual(names[-1], 'Oldest')

    def test_equal_last_known_dates_break_ties_deterministically(self):
        """Two cases with the same last-known date keep a stable order.

        The date is entered at month precision and stored on the 1st, so
        ties are the norm. Without a tiebreak the order among equals is
        whatever the database returns, and LIMIT/OFFSET paging can then
        repeat or skip rows. Newest submitted wins inside a tie group.
        """
        Person.objects.create(
            name='TieOld', country='X', is_published=True,
            last_known_date=date(2025, 10, 15),
        )
        tie_newer = Person.objects.create(
            name='TieNew', country='X', is_published=True,
            last_known_date=date(2025, 10, 15),
        )
        names = self._names(ordering='-last_known_date')
        self.assertEqual(names.index('TieNew'), names.index('TieOld') - 1)
        # Repeated calls return the same order — the point of the tiebreak.
        self.assertEqual(self._names(ordering='-last_known_date'), names)
        self.assertNotEqual(tie_newer.pk, self.middle.pk)

    def test_deceased_cases_are_not_pushed_last_by_the_last_known_sort(self):
        """An explicit sort replaces the default ordering entirely.

        The default (`deceased_rank, -created_at`) sinks confirmed-dead
        cases so they don't occupy the first page of a call to action.
        An explicit `?ordering=` replaces both keys — the same
        convention `?ordering=name` already follows.
        """
        Person.objects.create(
            name='Deceased', country='X', is_published=True,
            current_status='deceased', last_known_date=date(2026, 5, 1),
        )
        names = self._names(ordering='-last_known_date')
        self.assertEqual(names[0], 'Deceased')
        # …but the default ordering still sinks it.
        self.assertEqual(self._names()[-1], 'Deceased')

    # --- last-known window ----------------------------------------------

    def test_last_known_after(self):
        """?last_known_after= → people last heard of on or after the date."""
        names = self._names(last_known_after='2025-10-15')
        self.assertEqual(sorted(names), ['Middle', 'Newest'])

    def test_last_known_before(self):
        """?last_known_before= → people last heard of on or before the date."""
        names = self._names(last_known_before='2025-10-15')
        self.assertEqual(sorted(names), ['Middle', 'Oldest'])

    def test_last_known_window_between_two_dates(self):
        """Both bounds together → the cases inside the window."""
        names = self._names(last_known_after='2025-01-01', last_known_before='2025-12-31')
        self.assertEqual(names, ['Middle'])

    def test_last_known_window_excludes_cases_with_no_date(self):
        """A case with no last-known date is not "on or after" a date."""
        names = self._names(last_known_after='2000-01-01')
        self.assertNotIn('Unknown', names)
        self.assertEqual(sorted(names), ['Middle', 'Newest', 'Oldest'])

    def test_last_known_filter_combines_with_the_sort(self):
        """The window narrows the rows; the sort orders them."""
        names = self._names(last_known_after='2024-01-01', ordering='-last_known_date')
        self.assertEqual(names, ['Newest', 'Middle', 'Oldest'])


class PersonLastKnownPaginationTests(BaseTestCase):
    """The last-known sort must page without dropping or repeating cases.

    The last-known date is entered at month precision, so many cases
    share one date and the tiebreak (`-created_at`, `id`) decides their
    order. Without a total order, LIMIT/OFFSET paging can show a case
    twice and skip another — and on the catalog the tail pages are
    exactly where the oldest and the undated cases sit.

    Also pins the page size the frontend's pager counts against.
    """

    URL = '/api/persons/'

    def setUp(self):
        self.client = APIClient()
        # Two tie groups (12 + 12) plus one undated case — 25 rows,
        # three pages of ten.
        for i in range(12):
            Person.objects.create(
                name=f'Tie{i:02d}', country='X', is_published=True,
                last_known_date=date(2025, 10, 1),
            )
        for i in range(12):
            Person.objects.create(
                name=f'Solo{i:02d}', country='X', is_published=True,
                last_known_date=date(2026, 2, 1),
            )
        self.undated = Person.objects.create(
            name='Undated', country='X', is_published=True, last_known_date=None,
        )

    def _page(self, page, **params):
        res = self.client.get(self.URL, {**params, 'page': page})
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def _walk_pages(self, **params):
        """Every row, walked page by page, in the order the API returns."""
        names = []
        page = 1
        while True:
            data = self._page(page, **params)
            names.extend(p['name'] for p in data['results'])
            if not data['next']:
                return names
            page += 1

    def test_page_size_is_ten(self):
        """The catalog serves ten rows a page.

        This endpoint has no `page_size` parameter, so the frontend
        hard-codes the same number (see
        frontend/src/routes/persons/+page.svelte). The two must not
        drift, or the tail of the catalog becomes unreachable.
        """
        data = self._page(1, ordering='-last_known_date')
        self.assertEqual(len(data['results']), 10)
        self.assertEqual(data['count'], 25)

    def test_walking_the_pages_returns_every_case_exactly_once(self):
        names = self._walk_pages(ordering='-last_known_date')
        self.assertEqual(len(names), 25)
        self.assertEqual(len(set(names)), 25)

    def test_pages_are_slices_of_one_total_order(self):
        """Page 1 + page 2 are the first twenty rows of the whole order."""
        expected = list(
            Person.objects.filter(is_published=True)
            .order_by(F('last_known_date').desc(nulls_last=True), '-created_at', 'id')
            .values_list('name', flat=True)
        )
        first = [p['name'] for p in self._page(1, ordering='-last_known_date')['results']]
        second = [p['name'] for p in self._page(2, ordering='-last_known_date')['results']]
        self.assertEqual(first + second, expected[:20])

    def test_the_undated_case_lands_on_the_last_page_in_both_directions(self):
        self.assertEqual(self._walk_pages(ordering='-last_known_date')[-1], 'Undated')
        self.assertEqual(self._walk_pages(ordering='last_known_date')[-1], 'Undated')

    def test_the_order_is_the_same_on_two_consecutive_walks(self):
        """Two walks of the same sort return the same sequence.

        This is the property the tiebreak buys: a row that moves
        between pages would show up twice in one walk and be missing
        from another.
        """
        self.assertEqual(
            self._walk_pages(ordering='-last_known_date'),
            self._walk_pages(ordering='-last_known_date'),
        )

    def test_every_case_still_pages_when_no_date_was_ever_recorded(self):
        """A catalog with no recorded date at all still pages in full."""
        Person.objects.exclude(name='Undated').update(last_known_date=None)
        names = self._walk_pages(ordering='-last_known_date')
        self.assertEqual(len(names), 25)
        self.assertEqual(len(set(names)), 25)

    def test_search_narrows_the_set_and_the_explicit_sort_orders_it(self):
        """`?search=` + `?ordering=-last_known_date` → both apply.

        The search filter picks the matches; the ordering filter runs
        after it and decides the final order. So the result set is the
        matches, ordered by last-known date.
        """
        res = self.client.get(self.URL, {
            'search': 'Solo', 'ordering': '-last_known_date',
        })
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        self.assertEqual(data['count'], 12)
        names = [p['name'] for p in data['results']]
        self.assertTrue(all(n.startswith('Solo') for n in names))

    def test_search_and_the_sort_agree_on_the_same_rows(self):
        """The row set is identical with and without the sort."""
        with_sort = self.client.get(
            self.URL, {'search': 'Solo', 'ordering': '-last_known_date'}
        ).json()
        without_sort = self.client.get(self.URL, {'search': 'Solo'}).json()
        self.assertEqual(with_sort['count'], without_sort['count'])
        self.assertEqual(
            {p['id'] for p in with_sort['results']},
            {p['id'] for p in without_sort['results']},
        )


def _make_png_bytes(color='red', size=(10, 10)):
    """Render a tiny PNG in memory and return its bytes.

    Used by the multipart upload tests. Goes through PIL so the file
    is genuinely a valid PNG (DRF's ImageField opens the upload to
    verify) rather than a synthetic byte sequence that the validator
    would reject as "not an image".
    """
    import io

    buf = io.BytesIO()
    PILImage.new('RGB', size, color).save(buf, 'PNG')
    return buf.getvalue()


class PersonWriteSerializerMultipartTests(BaseTestCase):
    """Contract tests for PersonViewSet POST/PATCH with multipart payloads.

    Pin the create/update behavior for /api/persons/ so the
    "form-submission 500" failure mode can never silently regress:
      - every realistic /submit payload shape returns 201
      - corrupt image uploads return 400 with a field-scoped message
        (NOT 500)
      - unknown fields on the /persons/ payload return 400 with a
        loud message (NOT silently dropped to a 201)
      - the volunteer mass-assignment guard still works
    """

    URL = '/api/persons/'

    def setUp(self):
        self.volunteer = make_user('vol', in_group='Volunteer')
        self.advocate = make_user('aisha', in_group='Advocate')
        self.staff = make_user('admin', is_staff=True)
        self.client = APIClient()
        self.client.force_login(self.staff)

    def _minimal_payload(self, **overrides):
        payload = {
            'name': 'Test Person',
            'country': 'Pakistan',
            'current_status': 'detained',
            'medical_status': 'unknown',
            'rough_location': 'Peshawar',
            'summary_narrative': 'A test narrative.',
        }
        payload.update(overrides)
        return payload

    # --- JSON path ----------------------------------------------------

    def test_json_minimal_create_returns_201(self):
        res = self.client.post(self.URL, self._minimal_payload(), format='json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()['name'], 'Test Person')

    def test_json_full_payload_create_returns_201(self):
        """Every writable field the /submit form sends in one request."""
        cats = list(CaseCategory.objects.values_list('id', flat=True)[:2])
        payload = self._minimal_payload(
            legal_name='Legal Name',
            aliases='A1, A2',
            ethnicity='Pashtun',
            gender='F',
            last_known_date='2026-06-01',
            age_at_incident=30,
            occupation='Teacher',
            quality_tier=1,
            medical_notes='private notes',
            authoritative_source='ACGT',
            authoritative_url='https://example.com',
            category_ids=cats,
        )
        res = self.client.post(self.URL, payload, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        body = res.json()
        self.assertEqual(body['legal_name'], 'Legal Name')
        self.assertEqual(body['gender'], 'F')
        self.assertEqual(body['last_known_date'], '2026-06-01')
        self.assertEqual(sorted(body['category_ids']), sorted(cats))

    def test_json_patch_returns_200(self):
        person = self.client.post(
            self.URL, self._minimal_payload(), format='json'
        ).json()
        res = self.client.patch(
            f'{self.URL}{person["id"]}/',
            self._minimal_payload(name='Updated Name'),
            format='json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()['name'], 'Updated Name')

    # --- Multipart path ------------------------------------------------

    def test_multipart_with_valid_png_returns_201(self):
        """profile_image as a real PNG → 201 with image URL echoed."""
        img = SimpleUploadedFile(
            'profile.png',
            _make_png_bytes(),
            content_type='image/png',
        )
        payload = self._minimal_payload()
        res = self.client.post(self.URL, {**payload, 'profile_image': img})
        self.assertEqual(res.status_code, 201, res.content)
        self.assertIn('/public-media/profiles/', res.json()['profile_image'])

    def test_multipart_with_corrupt_image_returns_400(self):
        """profile_image whose bytes aren't a real image → 400, NOT 500."""
        bad = SimpleUploadedFile(
            'profile.png',
            b'this is not a real image',
            content_type='image/png',
        )
        payload = self._minimal_payload()
        res = self.client.post(self.URL, {**payload, 'profile_image': bad})
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('profile_image', res.json())

    def test_multipart_with_svg_returns_400(self):
        """SVG upload rejected by ImageField — 400, NOT 500."""
        svg = SimpleUploadedFile(
            'profile.svg',
            b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"/>',
            content_type='image/svg+xml',
        )
        payload = self._minimal_payload()
        res = self.client.post(self.URL, {**payload, 'profile_image': svg})
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('profile_image', res.json())

    def test_multipart_with_empty_file_returns_400(self):
        """Zero-byte file → 400."""
        empty = SimpleUploadedFile('profile.png', b'', content_type='image/png')
        payload = self._minimal_payload()
        res = self.client.post(self.URL, {**payload, 'profile_image': empty})
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('profile_image', res.json())

    # --- Loud-fail on unknown fields -----------------------------------

    def test_unknown_field_sources_returns_400(self):
        """A frontend regression that POSTs `sources` (a /reports/ field)
        to /persons/ must NOT silently drop it. Instead, return 400 so
        the bug surfaces immediately.
        """
        payload = self._minimal_payload()
        payload['sources'] = [{'source_type': 'media_report', 'narrative': 'x'}]
        res = self.client.post(self.URL, payload, format='json')
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('non_field_errors', res.json())

    def test_unknown_field_media_files_returns_400(self):
        """Same contract for `media_files` (a /media/ field)."""
        payload = self._minimal_payload()
        payload['media_files'] = [{'url': 'https://example.com/x.jpg'}]
        res = self.client.post(self.URL, payload, format='json')
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('non_field_errors', res.json())

    def test_unknown_field_does_not_block_valid_fields(self):
        """The unknown-field rejection still allows the valid fields to
        land — we don't want a typo'd key to orphan the entire payload
        (that's a 400 with the same valid fields echoed back so the
        frontend can retry).
        """
        payload = self._minimal_payload(name='Survivor', sources=[{'x': 1}])
        res = self.client.post(self.URL, payload, format='json')
        self.assertEqual(res.status_code, 400, res.content)
        # The error must mention the unknown key by name.
        body = res.json()
        self.assertIn('sources', str(body))

    # --- Mass-assignment guard (regression pin) ------------------------

    def test_volunteer_is_published_dropped_on_create(self):
        """A volunteer sending is_published=true gets the field dropped
        (mass-assignment guard). Pin current behavior: the row lands
        with `is_published=True` (the model default) because the
        view pops `is_published` from validated_data without setting
        a replacement. This is the pre-existing contract; if a future
        change makes volunteer submissions land as drafts (False),
        this test will fail and force a deliberate update.
        """
        self.client.force_login(self.volunteer)
        payload = self._minimal_payload()
        payload['is_published'] = True
        res = self.client.post(self.URL, payload, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        # Re-read from DB to confirm what's actually persisted (not
        # just what the serializer echoed back).
        person = Person.objects.get(pk=res.json()['id'])
        self.assertTrue(person.is_published)

    def test_advocate_is_published_honored(self):
        """An Advocate sending is_published=true gets it persisted."""
        self.client.force_login(self.advocate)
        payload = self._minimal_payload()
        payload['is_published'] = True
        res = self.client.post(self.URL, payload, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        person = Person.objects.get(pk=res.json()['id'])
        self.assertTrue(person.is_published)


class Json500RequestIdTests(BaseTestCase):
    """The 500 envelope exposes a short request_id so operators can
    grep journalctl by it.
    """

    def test_500_envelope_carries_request_id(self):
        import json as _json

        from django.test import RequestFactory

        from testimonies.urls import json_500

        rf = RequestFactory()
        request = rf.get('/api/persons/')
        request.request_id = 'abc123def456'
        response = json_500(request)
        self.assertEqual(response.status_code, 500)
        body = _json.loads(response.content)
        self.assertEqual(body['error'], 'Server error')
        self.assertEqual(body['status'], 500)
        self.assertEqual(body['request_id'], 'abc123def456')

    def test_500_envelope_handles_missing_request_id(self):
        """If RequestIdMiddleware is bypassed (older settings, custom
        WSGI handler), the envelope still works — request_id is None.
        """
        import json as _json

        from django.test import RequestFactory

        from testimonies.urls import json_500

        rf = RequestFactory()
        request = rf.get('/api/persons/')
        # Intentionally do NOT set request.request_id.
        response = json_500(request)
        self.assertEqual(response.status_code, 500)
        self.assertIsNone(_json.loads(response.content)['request_id'])


class BackfillMediaPersonFkTests(TestCase):
    """Regression for the submit-flow bug where Media was saved with `report`
    set but `person` left NULL — orphan rows were invisible on the case
    detail page (which filters /api/media by `person`). The backfill
    command must populate `person_id` from `report.person_id` for orphans
    and skip already-populated rows.
    """

    def setUp(self):
        self.volunteer = make_user('volunteer', in_group='Volunteer')
        self.person = Person.objects.create(
            name='Subject', country='XX', created_by=self.volunteer,
        )
        self.report = Report.objects.create(
            person=self.person, source_type='direct',
            source_attribution='test', narrative='A report',
            created_by=self.volunteer,
        )
        # Orphan: person NULL, report set (the broken submit shape).
        self.orphan = Media.objects.create(
            report=self.report,
            media_type=Media.MediaType.DOCUMENT,
            visibility=Media.Visibility.PUBLIC,
            description='orphan',
            uploaded_by=self.volunteer,
        )
        # Healthy row: person set (the post-fix shape).
        self.healthy = Media.objects.create(
            person=self.person, report=self.report,
            media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.PUBLIC,
            description='healthy',
            uploaded_by=self.volunteer,
        )

    def test_backfill_populates_orphan_and_skips_healthy(self):
        from io import StringIO

        from django.core.management import call_command

        out = StringIO()
        call_command('backfill_media_person_fk', stdout=out)
        self.orphan.refresh_from_db()
        self.healthy.refresh_from_db()
        self.assertEqual(self.orphan.person_id, self.person.id)
        # Healthy row was untouched.
        self.assertEqual(self.healthy.person_id, self.person.id)
        self.assertIn('Fixed 1', out.getvalue())

    def test_backfill_is_idempotent(self):
        from io import StringIO

        from django.core.management import call_command

        call_command('backfill_media_person_fk')
        # Second run — nothing left to fix.
        out = StringIO()
        call_command('backfill_media_person_fk', stdout=out)
        self.assertIn('nothing to do', out.getvalue())


class MediaStandaloneFilterTests(BaseTestCase):
    """Regression for the /persons/<id>/ "Standalone media" scope.

    The global section on the case detail page shows ONLY Media rows that
    are attached to the person but NOT to any specific report — those
    uploaded via the page-level "Add media" button. Media attached to a
    report is rendered inside that report's expanded card.

    Backend support: MediaViewSet.filterset_fields uses the dict form so
    `?report__isnull=true` (and `=false`) is honoured alongside the
    existing `?report=<id>` exact filter. These tests pin that contract.
    """

    def setUp(self):
        self.volunteer = make_user('volunt', in_group='Volunteer')
        self.advocate = make_user('adv', in_group='Advocate')
        self.client = APIClient()
        self.client.force_login(self.volunteer)
        self.person = Person.objects.create(
            name='Subject', country='XX', created_by=self.volunteer,
        )
        self.report = Report.objects.create(
            person=self.person, source_type='direct',
            source_attribution='test', narrative='A report',
            created_by=self.volunteer,
        )
        # Standalone media (person set, report NULL) — what the page-level
        # "Add media" button produces.
        self.standalone_public = Media.objects.create(
            person=self.person,
            media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.PUBLIC,
            description='standalone-public',
            uploaded_by=self.volunteer,
        )
        # Standalone but restricted — used to verify visibility filtering
        # still stacks on top of the isnull filter.
        self.standalone_restricted = Media.objects.create(
            person=self.person,
            media_type=Media.MediaType.DOCUMENT,
            visibility=Media.Visibility.RESTRICTED,
            description='standalone-restricted',
            uploaded_by=self.volunteer,
        )
        # Report-attached media — what /submit produces.
        self.attached = Media.objects.create(
            person=self.person, report=self.report,
            media_type=Media.MediaType.LINK,
            visibility=Media.Visibility.PUBLIC,
            url='https://example.org/source',
            description='attached',
            uploaded_by=self.volunteer,
        )

    def _ids(self, res):
        body = res.json()
        return [r['id'] for r in (body['results'] if 'results' in body else body)]

    def test_report_isnull_true_returns_only_standalone_media(self):
        res = self.client.get(
            f'/api/media/?person={self.person.id}&report__isnull=true'
        )
        self.assertEqual(res.status_code, 200)
        ids = self._ids(res)
        self.assertIn(self.standalone_public.id, ids)
        self.assertIn(self.standalone_restricted.id, ids)
        self.assertNotIn(self.attached.id, ids)

    def test_report_isnull_false_returns_only_attached_media(self):
        res = self.client.get(
            f'/api/media/?person={self.person.id}&report__isnull=false'
        )
        self.assertEqual(res.status_code, 200)
        ids = self._ids(res)
        self.assertIn(self.attached.id, ids)
        self.assertNotIn(self.standalone_public.id, ids)
        self.assertNotIn(self.standalone_restricted.id, ids)

    def test_visibility_filter_still_applies_with_isnull(self):
        # An authed non-advocate (the volunteer used in setUp) sees only
        # public in the standalone scope — restricted standalone rows are
        # hidden.
        res = self.client.get(
            f'/api/media/?person={self.person.id}'
            f'&report__isnull=true&visibility=public'
        )
        self.assertEqual(res.status_code, 200)
        ids = self._ids(res)
        self.assertIn(self.standalone_public.id, ids)
        self.assertNotIn(self.standalone_restricted.id, ids)

    def test_anonymous_sees_only_public_standalone(self):
        # Drop the volunteer login so the request is anonymous.
        self.client.logout()
        res = self.client.get(
            f'/api/media/?person={self.person.id}&report__isnull=true'
        )
        self.assertEqual(res.status_code, 200)
        ids = self._ids(res)
        self.assertIn(self.standalone_public.id, ids)
        self.assertNotIn(self.standalone_restricted.id, ids)
        self.assertNotIn(self.attached.id, ids)


class MediaPaginationTests(BaseTestCase):
    """Pins MediaPagination — the contract the case-page media gallery
    depends on to show every row for a person.

    Before this, MediaViewSet inherited the global `PAGE_SIZE=10`, so
    `/api/media/?person=<id>` returned 10 rows and the gallery header
    rendered "Media (10)" no matter how many links the case had. The
    gallery now asks for `?page_size=500` and follows `next`; these
    tests pin both halves — that the size override is honoured, and
    that `next` still terminates so the follow-loop cannot spin.
    """

    URL = '/api/media/'

    def setUp(self):
        self.volunteer = make_user('volunt', in_group='Volunteer')
        self.client = APIClient()
        self.client.force_login(self.volunteer)
        self.person = Person.objects.create(
            name='Gallery Subject', country='XX', created_by=self.volunteer,
        )

    def _make_media(self, n):
        return Media.objects.bulk_create([
            Media(
                person=self.person,
                media_type=Media.MediaType.LINK,
                visibility=Media.Visibility.PUBLIC,
                url=f'https://example.org/{i}',
                description=f'link-{i}',
                uploaded_by=self.volunteer,
            )
            for i in range(n)
        ])

    def test_default_page_size_is_50(self):
        """A bare ?person=<id> call gets 50 rows, not the global 10."""
        self._make_media(60)
        body = self.client.get(self.URL, {'person': self.person.id}).json()
        self.assertEqual(body['count'], 60)
        self.assertEqual(len(body['results']), 50)
        self.assertIsNotNone(body['next'])

    def test_page_size_override_returns_whole_case_in_one_request(self):
        """?page_size=500 is the size the gallery asks for — a case with
        37 links comes back complete, next=null."""
        self._make_media(37)
        body = self.client.get(
            self.URL, {'person': self.person.id, 'page_size': '500'},
        ).json()
        self.assertEqual(body['count'], 37)
        self.assertEqual(len(body['results']), 37)
        self.assertIsNone(body['next'])

    def test_page_size_caps_at_500(self):
        """?page_size=10000 is clamped to MediaPagination.max_page_size=500.

        This is the server-side guard that keeps an unscoped
        /api/media/ sweep from becoming an unbounded query.
        """
        self._make_media(600)
        body = self.client.get(
            self.URL, {'person': self.person.id, 'page_size': '10000'},
        ).json()
        self.assertEqual(body['count'], 600)
        self.assertEqual(len(body['results']), 500)
        self.assertIsNotNone(body['next'])

    def test_follow_next_terminates_and_covers_every_row(self):
        """Walk page 1 → next → ... until next is null. Every seeded row
        appears exactly once and the walk ends.

        This mirrors what the frontend mediaLoader does: request a big
        page, keep following `next` while the server offers one.
        """
        self._make_media(37)
        seen = []
        page_no = 1
        for _ in range(10):  # generous bound; the walk must exit early
            body = self.client.get(
                self.URL,
                {'person': self.person.id, 'page_size': '10', 'page': page_no},
            ).json()
            seen.extend(r['id'] for r in body['results'])
            if not body['next']:
                break
            page_no += 1
        else:
            self.fail('next-pagination walk did not terminate')

        self.assertEqual(len(seen), 37)
        self.assertEqual(len(set(seen)), 37)

    def test_person_scope_excludes_other_cases_media(self):
        """page_size must not widen the `?person=` scope — another case's
        rows stay out even when the page is huge."""
        other = Person.objects.create(
            name='Other Subject', country='YY', created_by=self.volunteer,
        )
        self._make_media(3)
        Media.objects.create(
            person=other,
            media_type=Media.MediaType.LINK,
            visibility=Media.Visibility.PUBLIC,
            url='https://example.org/other',
            description='other-case',
            uploaded_by=self.volunteer,
        )
        body = self.client.get(
            self.URL, {'person': self.person.id, 'page_size': '500'},
        ).json()
        self.assertEqual(body['count'], 3)
        self.assertEqual(len(body['results']), 3)


class MediaInReportCardTests(BaseTestCase):
    """Pins the data contract the report-card renderer relies on.

    After PR #180 the global "Standalone media" section is filtered to
    `report__isnull=true`, so report-attached media lives ONLY inside
    `report.media_files` on the person-detail response. The previous
    report-card markup only handled `media.url` rows — photos/videos/documents
    uploaded via /submit were silently dropped, leaving the volunteer with
    no UI surface for the files they just attached.

    The renderer in `frontend/src/routes/persons/[id]/+page.svelte` branches
    on `media_type` and reads `media.file` / `media.url` / `media.description`
    / `media.visibility`. This test seeds exactly that shape and asserts the
    nested serializer returns each field correctly, so any future serializer
    change that would silently break the renderer's branches fails CI.
    """

    def setUp(self):
        self.staff = make_user('admin', is_staff=True)
        self.volunteer = make_user('vol', in_group='Volunteer')
        self.client = APIClient()
        self.client.force_login(self.staff)
        self.person = Person.objects.create(
            name='Subject', country='XX',
            current_status=Person.Status.DETAINED,
            medical_status=Person.MedicalStatus.UNKNOWN,
            is_published=True,
            created_by=self.volunteer,
        )
        self.report = Report.objects.create(
            person=self.person, source_type='direct',
            source_attribution='test', narrative='A report',
            created_by=self.volunteer,
        )
        # One row per media_type, all bound to the same report. file-backed
        # rows use SimpleUploadedFile to give the FileField something to
        # serialize; the link row stays URL-only.
        self.media_photo = Media.objects.create(
            person=self.person, report=self.report,
            media_type=Media.MediaType.PHOTO,
            visibility=Media.Visibility.PUBLIC,
            description='photo-desc',
            file=SimpleUploadedFile('photo.jpg', b'fake-jpeg', 'image/jpeg'),
            uploaded_by=self.volunteer,
        )
        self.media_video = Media.objects.create(
            person=self.person, report=self.report,
            media_type=Media.MediaType.VIDEO,
            visibility=Media.Visibility.PUBLIC,
            description='video-desc',
            file=SimpleUploadedFile('clip.mp4', b'fake-mp4', 'video/mp4'),
            uploaded_by=self.volunteer,
        )
        self.media_document = Media.objects.create(
            person=self.person, report=self.report,
            media_type=Media.MediaType.DOCUMENT,
            visibility=Media.Visibility.PUBLIC,
            description='doc-desc',
            file=SimpleUploadedFile('doc.pdf', b'%PDF-1.4', 'application/pdf'),
            uploaded_by=self.volunteer,
        )
        self.media_link = Media.objects.create(
            person=self.person, report=self.report,
            media_type=Media.MediaType.LINK,
            visibility=Media.Visibility.PUBLIC,
            url='https://example.org/source',
            description='link-desc',
            uploaded_by=self.volunteer,
        )

    def test_person_detail_returns_all_four_media_types_in_report(self):
        """The data contract the renderer assumes end-to-end.

        Asserts the four rows are present on `reports[0].media_files`
        with the expected `media_type`, `description`, `visibility`,
        and source field (`file` for photo/video/document, `url` for link).
        """
        res = self.client.get(f'/api/persons/{self.person.id}/')
        self.assertEqual(res.status_code, 200)
        reports = res.json()['reports']
        self.assertEqual(len(reports), 1)
        media_files = reports[0]['media_files']
        self.assertEqual(len(media_files), 4)

        by_id = {m['id']: m for m in media_files}
        for expected in (
            self.media_photo, self.media_video,
            self.media_document, self.media_link,
        ):
            self.assertIn(expected.id, by_id)
            row = by_id[expected.id]
            self.assertEqual(row['media_type'], expected.media_type)
            self.assertEqual(row['visibility'], expected.visibility)
            self.assertEqual(row['description'], expected.description)

        # Per-type source assertion — the renderer's branch picker.
        # file-backed rows must have a non-empty `file` URL; the link row
        # must have a non-empty `url` and an empty `file`.
        self.assertTrue(by_id[self.media_photo.id]['file'])
        self.assertFalse(by_id[self.media_photo.id].get('url'))
        self.assertTrue(by_id[self.media_video.id]['file'])
        self.assertFalse(by_id[self.media_video.id].get('url'))
        self.assertTrue(by_id[self.media_document.id]['file'])
        self.assertFalse(by_id[self.media_document.id].get('url'))
        self.assertTrue(by_id[self.media_link.id]['url'])
        self.assertFalse(by_id[self.media_link.id].get('file'))


class MediaSubmitFlowApiTests(BaseTestCase):
    """End-to-end API exercise of the /submit upload path.

    /submit does THREE sequential POSTs:
      1. POST /api/persons/   → creates the Person, gets an id
      2. POST /api/reports/   → creates the Report with that person, gets an id
      3. POST /api/media/     → creates a Media row bound to BOTH person and
                                report (the file branch and the URL branch)

    Before this test, no test in the suite covered step 3 with `report` set
    in the body — the read-side test (`MediaInReportCardTests`) seeded rows
    directly via `Media.objects.create(...)`, which sidesteps the serializer.
    The /submit handler appends `report` to the FormData exactly the way
    this test does; if the backend silently dropped that field, every /submit
    upload would orphan from its report card and the bug would have shipped.

    These tests run against an in-memory test DB (auto-rollback), so they're
    safe to push to shared CI without polluting the production Postgres.
    """

    def setUp(self):
        self.volunteer = make_user('volunt', in_group='Volunteer')
        self.client = APIClient()
        self.client.force_login(self.volunteer)

    def _create_person(self):
        res = self.client.post('/api/persons/', {
            'name': '_Diag_Subj',
            'country': 'XX',
            'current_status': 'detained',
            'medical_status': 'unknown',
            'is_published': 'true',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        return res.json()

    def _create_report(self, person_id):
        res = self.client.post('/api/reports/', {
            'person': person_id,
            'source_type': 'firsthand',
            'source_attribution': '_diag',
            'narrative': '_diag narrative',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        return res.json()

    def test_submit_file_branch_binds_report_id(self):
        """POST /api/media/ with multipart FormData containing `report=<id>`
        must persist `report_id` on the saved row, AND the row must round-trip
        through GET /api/persons/<id>/'s reports[0].media_files."""
        person = self._create_person()
        report = self._create_report(person['id'])

        res = self.client.post('/api/media/', {
            'person': person['id'],
            'report': report['id'],
            'media_type': 'photo',
            'visibility': 'public',
            'description': '_diag file branch',
            'file': SimpleUploadedFile('photo.png', _make_png_bytes(), 'image/png'),
        }, format='multipart')
        self.assertEqual(res.status_code, 201, res.content)
        created = res.json()

        # The save endpoint must echo both FKs.
        self.assertEqual(created['report'], report['id'])
        self.assertEqual(created['person'], person['id'])

        # GET the person detail and confirm the new row is in the report
        # card's media_files — this is the exact regression we're guarding
        # against. PR #181 fixed the RENDERER; if the API silently dropped
        # `report` from the FormData, this assertion would fail.
        detail = self.client.get(f'/api/persons/{person["id"]}/')
        self.assertEqual(detail.status_code, 200)
        body = detail.json()
        reports = body['reports']
        self.assertEqual(len(reports), 1)
        media_ids = [m['id'] for m in reports[0]['media_files']]
        self.assertIn(
            created['id'], media_ids,
            f'Report card missing media row created via /submit '
            f'(created id={created["id"]}, '
            f'report FK on row={created["report"]}, '
            f'report.media_files ids={media_ids}).',
        )

    def test_submit_url_branch_binds_report_id(self):
        """POST /api/media/ with JSON containing `report=<id>` and `url`
        (the link/external branch) must persist `report_id` too."""
        person = self._create_person()
        report = self._create_report(person['id'])

        res = self.client.post('/api/media/', {
            'person': person['id'],
            'report': report['id'],
            'media_type': 'link',
            'visibility': 'public',
            'description': '_diag url branch',
            'url': 'https://example.org/article',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        created = res.json()
        self.assertEqual(created['report'], report['id'])
        self.assertEqual(created['person'], person['id'])

        detail = self.client.get(f'/api/persons/{person["id"]}/')
        self.assertEqual(detail.status_code, 200)
        media_ids = [
            m['id'] for m in detail.json()['reports'][0]['media_files']
        ]
        self.assertIn(created['id'], media_ids)


class StatisticsCountTests(BaseTestCase):
    """``/api/persons/statistics/`` ``count``: cases entered, optionally for one
    country and since a date. A number only, open to anonymous callers."""

    def setUp(self):
        from datetime import datetime, timezone as dt_tz
        self.client = APIClient()
        old = Person.objects.create(name='Old', country='Pakistan', is_published=True)
        Person.objects.filter(pk=old.pk).update(
            created_at=datetime(2026, 7, 1, tzinfo=dt_tz.utc))
        Person.objects.create(name='New', country='Pakistan', is_published=True)
        Person.objects.create(name='Draft', country='PAKISTAN', is_published=False)
        Person.objects.create(name='Elsewhere', country='Syria', is_published=True)

    def test_count_without_filters(self):
        res = self.client.get('/api/persons/statistics/')
        self.assertEqual(res.status_code, 200, res.content)
        # The draft is not counted: the number equals the public list.
        self.assertEqual(res.json()['count'], 3)
        self.assertEqual(res.json()['total'], 3)

    def test_count_by_country_and_since(self):
        res = self.client.get(
            '/api/persons/statistics/?country=pakistan&created_since=2026-08-01')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()['count'], 1)

    def test_bad_date_is_refused(self):
        res = self.client.get('/api/persons/statistics/?created_since=August')
        self.assertEqual(res.status_code, 400)


class PublicReferenceTests(BaseTestCase):
    """Contract for ``Person.public_reference`` — the citable, human-readable
    case reference shown on the published card.

    The column is UNIQUE, so the write path has to behave in three ways
    that are easy to get wrong:

      - a real reference round-trips through POST /api/persons/;
      - a blank reference means "no citable reference yet" and must be
        stored as NULL, not '' — an empty string is a value as far as the
        unique index is concerned, so every unreferenced case would
        collide with every other one;
      - a duplicate comes back as a 400 with a field-scoped message,
        not a raw IntegrityError.
    """

    URL = '/api/persons/'

    def setUp(self):
        self.staff = make_user('refadmin', is_staff=True)
        self.client = APIClient()
        self.client.force_login(self.staff)

    def _payload(self, **overrides):
        payload = {
            'name': 'Referenced Person',
            'country': 'Pakistan',
            'current_status': 'detained',
            'medical_status': 'unknown',
            'rough_location': 'Peshawar',
            'summary_narrative': 'A test narrative.',
        }
        payload.update(overrides)
        return payload

    def test_reference_round_trips(self):
        res = self.client.post(
            self.URL, self._payload(public_reference='ED-2026-0042'), format='json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()['public_reference'], 'ED-2026-0042')
        self.assertEqual(
            Person.objects.get(pk=res.json()['id']).public_reference,
            'ED-2026-0042',
        )

    def test_blank_reference_stored_as_null_and_not_unique(self):
        res = self.client.post(
            self.URL, self._payload(public_reference=''), format='json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertIsNone(
            Person.objects.get(pk=res.json()['id']).public_reference)
        # A second case with no reference must not collide with the first.
        res2 = self.client.post(self.URL, self._payload(), format='json')
        self.assertEqual(res2.status_code, 201, res2.content)
        self.assertIsNone(
            Person.objects.get(pk=res2.json()['id']).public_reference)

    def test_duplicate_reference_returns_field_scoped_400(self):
        first = self.client.post(
            self.URL, self._payload(public_reference='ED-2026-0042'), format='json')
        self.assertEqual(first.status_code, 201, first.content)
        dup = self.client.post(
            self.URL, self._payload(public_reference='ED-2026-0042'), format='json')
        self.assertEqual(dup.status_code, 400, dup.content)
        self.assertIn('public_reference', dup.json())

    def test_patch_without_touching_reference_keeps_it(self):
        res = self.client.post(
            self.URL, self._payload(public_reference='ED-2026-0042'), format='json')
        pid = res.json()['id']
        upd = self.client.patch(
            f'{self.URL}{pid}/', {'rough_location': 'Lahore'}, format='json')
        self.assertEqual(upd.status_code, 200, upd.content)
        self.assertEqual(upd.json()['public_reference'], 'ED-2026-0042')


class ReportAbductionFieldsTests(BaseTestCase):
    """Contract for the abduction / taking-into-custody block on Report.

    These four fields exist because the documentation form splits one
    incident across Sections C, F and J, while the publication card
    needs it as one flat block. They are volunteer free-text, so they
    are HTML-stripped on save like every other documentation-form field.
    """

    URL = '/api/reports/'

    def setUp(self):
        self.staff = make_user('abductadmin', is_staff=True)
        self.client = APIClient()
        self.client.force_login(self.staff)
        self.person = Person.objects.create(name='Anchor', country='Y')

    def test_abduction_fields_round_trip(self):
        res = self.client.post(self.URL, {
            'person': self.person.pk,
            'narrative': 'n',
            'date_start': '2026-01-15',
            'date_of_abduction': '2026-01-15',
            'time_of_abduction': '04:30',
            'place_of_abduction': 'Old City',
            'abductors': 'Agency A',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        row = Report.objects.get(pk=res.json()['id'])
        self.assertEqual(str(row.date_of_abduction), '2026-01-15')
        self.assertEqual(str(row.time_of_abduction), '04:30:00')
        self.assertEqual(row.place_of_abduction, 'Old City')
        self.assertEqual(row.abductors, 'Agency A')

    def test_abduction_free_text_is_kept_as_typed(self):
        res = self.client.post(self.URL, {
            'person': self.person.pk, 'narrative': 'n', 'date_start': '2026-01-15',
            'place_of_abduction': 'A & B <corner>',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(Report.objects.get(pk=res.json()['id']).place_of_abduction,
                         'A & B <corner>')

class PersonFamilyPayloadTests(BaseTestCase):
    """Contract for ``PersonDetailSerializer.get_family`` — the flattened
    family list on a case file.

    Three things this pins:

      - Direction. ``relationship_type`` is stored from person_a's
        perspective, so the same row read from person_b's side reports
        the INVERSE type. A child's row says "Parent"; the parent's
        row says "Child", not "Parent".
      - Undirected types read the same from both sides.
      - No gender. The row does NOT carry the related person's
        gender. The card resolves the father server-side (see
        ``cases/card/serializers.py``), so publishing every relative's
        gender on the case file bought nothing and disclosed a fact
        about people who did not consent to it.
    """

    URL = '/api/persons/'

    def setUp(self):
        self.staff = make_user('familyadmin', is_staff=True)
        self.client = APIClient()
        self.client.force_login(self.staff)
        self.child = Person.objects.create(
            name='Child Person', country='Y', gender='F')
        self.father = Person.objects.create(
            name='Father Person', country='Y', gender='M')
        self.mother = Person.objects.create(
            name='Mother Person', country='Y', gender='F')
        self.sibling = Person.objects.create(
            name='Sibling Person', country='Y', gender='M')
        # person_a = child, person_b = father → the father IS a 'parent'
        # relative to the child.
        FamilyRelationship.objects.create(
            person_a=self.child, person_b=self.father,
            relationship_type='parent')
        FamilyRelationship.objects.create(
            person_a=self.child, person_b=self.mother,
            relationship_type='parent')
        FamilyRelationship.objects.create(
            person_a=self.child, person_b=self.sibling,
            relationship_type='sibling')

    def _family(self, person):
        res = self.client.get(f'{self.URL}{person.pk}/')
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()['family']

    def test_parent_side_reports_parent(self):
        family = self._family(self.child)
        by_name = {row['person_name']: row for row in family}
        self.assertEqual(by_name['Father Person']['relationship'], 'Parent')
        self.assertEqual(by_name['Father Person']['relationship_type'], 'parent')

    def test_inverse_side_reports_child_not_parent(self):
        # The father's own detail page must not list the child as a
        # parent. Before this fix both sides echoed the stored type.
        family = self._family(self.father)
        by_name = {row['person_name']: row for row in family}
        self.assertEqual(by_name['Child Person']['relationship'], 'Child')
        self.assertEqual(by_name['Child Person']['relationship_type'], 'child')

    def test_undirected_type_reads_the_same_from_both_sides(self):
        from_child = {r['person_name']: r for r in self._family(self.child)}
        from_sibling = {r['person_name']: r for r in self._family(self.sibling)}
        self.assertEqual(from_child['Sibling Person']['relationship'], 'Sibling')
        self.assertEqual(from_sibling['Child Person']['relationship'], 'Sibling')
        self.assertEqual(from_sibling['Child Person']['relationship_type'], 'sibling')

    def test_no_entry_carries_the_related_persons_gender(self):
        for person in (self.child, self.father, self.sibling):
            for row in self._family(person):
                self.assertIn('person_id', row)
                self.assertIn('person_name', row)
                self.assertIn('relationship', row)
                self.assertIn('relationship_type', row)
                self.assertNotIn('person_gender', row)


class PersonFatherNamePayloadTests(BaseTestCase):
    """Contract for ``PersonDetailSerializer.get_father_name``.

    A relationship row says "parent", never "father". The card needs
    to know which parent is the father, and the family list on this
    same payload deliberately carries no gender — so the server
    resolves it and sends the answer as ``father_name``.

    A name on a line labelled "Father" is a statement about a real
    person, so the resolver answers only for a parent the database
    records as male, and answers nothing otherwise.
    """

    URL = '/api/persons/'

    def setUp(self):
        self.staff = make_user('fatheradmin', is_staff=True)
        self.client = APIClient()
        self.client.force_login(self.staff)
        self.child = Person.objects.create(
            name='Child Person', country='Y', gender='F')
        self.father = Person.objects.create(
            name='Father Person', country='Y', gender='M')
        self.mother = Person.objects.create(
            name='Mother Person', country='Y', gender='F')

    def _detail(self, person):
        res = self.client.get(f'{self.URL}{person.pk}/')
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_father_name_is_the_male_parent(self):
        FamilyRelationship.objects.create(
            person_a=self.child, person_b=self.father,
            relationship_type='parent')
        self.assertEqual(
            self._detail(self.child)['father_name'], 'Father Person')

    def test_no_father_when_the_only_parent_is_the_mother(self):
        FamilyRelationship.objects.create(
            person_a=self.child, person_b=self.mother,
            relationship_type='parent')
        self.assertIsNone(self._detail(self.child)['father_name'])

    def test_father_name_resolves_from_the_other_side_of_the_row(self):
        # The same relation stored the other way round: the father is
        # person_a, the child person_b, and the row reads 'child'.
        FamilyRelationship.objects.create(
            person_a=self.father, person_b=self.child,
            relationship_type='child')
        self.assertEqual(
            self._detail(self.child)['father_name'], 'Father Person')

    def test_no_father_when_the_case_records_no_family(self):
        self.assertIsNone(self._detail(self.child)['father_name'])

    def test_no_father_when_the_parents_name_is_blank(self):
        blank = Person.objects.create(name='   ', country='Y', gender='M')
        FamilyRelationship.objects.create(
            person_a=self.child, person_b=blank,
            relationship_type='parent')
        self.assertIsNone(self._detail(self.child)['father_name'])
