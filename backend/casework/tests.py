"""
Tests for the casework notification system.

These are not unit tests of the model alone — they exercise the
end-to-end behavior through the views + notifications module, because
that's the surface that matters and that's where the rules live.
"""

from datetime import date
from unittest import mock
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection
from django.test import SimpleTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from testimonies.test_base import BaseTestCase

from .models import CaseworkRecord, Notification, UserPreference
from . import notifications

from cases.models import AuditLog, Person


User = get_user_model()


def make_user(username, *, in_group=None, email=None, is_staff=False):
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


class RecipientRulesTests(BaseTestCase):
    def setUp(self):
        self.adv1 = make_user('aisha', in_group='Advocate', email='aisha@example.org')
        self.adv2 = make_user('maya', in_group='Advocate', email='maya@example.org')
        self.staff = make_user('admin', is_staff=True, email='admin@example.org')
        self.volunteer = make_user('vol', in_group='Volunteer', email='vol@example.org')

    def test_actor_is_excluded_from_recipients(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='test',
            date=date(2026, 9, 2),
            performed_by=self.adv1,
        )
        event = notifications.build_create_event(record, self.adv1)
        notifications.emit_event(event)
        recipients = Notification.objects.filter(casework=record).values_list('recipient__username', flat=True)
        self.assertIn('maya', recipients)
        self.assertIn('admin', recipients)
        self.assertNotIn('aisha', recipients)
        self.assertNotIn('vol', recipients)

    def test_volunteers_are_not_recipients(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='test',
            date=date(2026, 9, 2),
            performed_by=self.adv1,
        )
        notifications.emit_event(notifications.build_create_event(record, self.adv1))
        usernames = Notification.objects.filter(casework=record).values_list('recipient__username', flat=True)
        self.assertNotIn('vol', usernames)

    def test_email_opt_out_blocks_email_but_still_records_inapp(self):
        pref, _ = UserPreference.objects.get_or_create(user=self.adv2)
        pref.notify_email = False
        pref.save()

        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='test',
            date=date(2026, 9, 2),
            performed_by=self.adv1,
        )
        notifications.emit_event(notifications.build_create_event(record, self.adv1))

        row = Notification.objects.get(casework=record, recipient=self.adv2)
        self.assertFalse(row.emailed_at)
        self.assertFalse(row.is_read)

    def test_24h_suppression_blocks_repeat_email(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='test',
            date=date(2026, 9, 2),
            performed_by=self.adv1,
        )
        # First event — email goes out (mocked so no real SMTP). TestCase
        # wraps the test in a transaction that never commits, so capture
        # on_commit callbacks explicitly with the helper.
        with patch('casework.notifications.send_mail') as send:
            with self.captureOnCommitCallbacks(execute=True):
                notifications.emit_event(notifications.build_create_event(record, self.adv1))
            self.assertEqual(send.call_count, 1)
            for row in Notification.objects.filter(casework=record, recipient=self.adv2):
                Notification.objects.filter(pk=row.pk).update(emailed_at=timezone.now())
        # Second event within 24h — email suppressed.
        record.description = 'updated'
        record.save()
        with patch('casework.notifications.send_mail') as send:
            with self.captureOnCommitCallbacks(execute=True):
                notifications.emit_event(
                    notifications.build_update_event(record, self.adv2, became_done=False)
                )
            self.assertEqual(send.call_count, 0)

    def test_status_done_bypasses_24h_suppression(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='test',
            date=date(2026, 9, 2),
            performed_by=self.adv1,
        )
        with patch('casework.notifications.send_mail') as send:
            with self.captureOnCommitCallbacks(execute=True):
                notifications.emit_event(notifications.build_create_event(record, self.adv1))
            self.assertEqual(send.call_count, 1)
            Notification.objects.filter(casework=record).update(emailed_at=timezone.now())
        record.status = CaseworkRecord.Status.DONE
        record.save()
        with patch('casework.notifications.send_mail') as send:
            with self.captureOnCommitCallbacks(execute=True):
                notifications.emit_event(
                    notifications.build_update_event(record, self.adv2, became_done=True)
                )
            self.assertEqual(send.call_count, 1)


class SeenByTests(BaseTestCase):
    def setUp(self):
        self.author = make_user('aisha', in_group='Advocate')
        self.viewer = make_user('maya', in_group='Advocate')
        self.outsider = make_user('vol', in_group='Volunteer')

    def test_seen_by_records_to_author_only(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='test',
            date=date(2026, 9, 2),
            performed_by=self.author,
        )
        notifications.record_seen_by(record, self.viewer)
        rows = Notification.objects.filter(casework=record, kind=Notification.Kind.RECORD_SEEN)
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.first().recipient, self.author)

    def test_seen_by_idempotent_for_same_viewer(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='test',
            date=date(2026, 9, 2),
            performed_by=self.author,
        )
        notifications.record_seen_by(record, self.viewer)
        notifications.record_seen_by(record, self.viewer)
        self.assertEqual(
            Notification.objects.filter(casework=record, kind=Notification.Kind.RECORD_SEEN).count(),
            1,
        )

    def test_seen_by_skipped_for_non_eligible_viewer(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='test',
            date=date(2026, 9, 2),
            performed_by=self.author,
        )
        notifications.record_seen_by(record, self.outsider)
        self.assertEqual(
            Notification.objects.filter(casework=record, kind=Notification.Kind.RECORD_SEEN).count(),
            0,
        )


class MarkReadOwnershipTests(BaseTestCase):
    def setUp(self):
        self.alice = make_user('alice', in_group='Advocate')
        self.bob = make_user('bob', in_group='Advocate')

    def test_user_cannot_mark_anothers_notification(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='test',
            date=date(2026, 9, 2),
        )
        notif = Notification.objects.create(
            recipient=self.alice,
            kind=Notification.Kind.RECORD_CREATED,
            casework=record,
            actor=self.bob,
        )
        self.assertFalse(notifications.mark_read(notif, self.bob))
        notif.refresh_from_db()
        self.assertFalse(notif.is_read)

    def test_owner_can_mark_read(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='test',
            date=date(2026, 9, 2),
        )
        notif = Notification.objects.create(
            recipient=self.alice,
            kind=Notification.Kind.RECORD_CREATED,
            casework=record,
            actor=self.bob,
        )
        self.assertTrue(notifications.mark_read(notif, self.alice))
        notif.refresh_from_db()
        self.assertTrue(notif.is_read)


class APIEndpointTests(BaseTestCase):
    def setUp(self):
        self.alice = make_user('alice', in_group='Advocate')
        self.bob = make_user('bob', in_group='Advocate')
        self.client = APIClient()
        self.client.force_login(self.alice)

    def test_unread_count_endpoint(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='x',
            date=date(2026, 9, 2),
            performed_by=self.bob,
        )
        Notification.objects.create(
            recipient=self.alice,
            kind=Notification.Kind.RECORD_CREATED,
            casework=record,
            actor=self.bob,
        )
        res = self.client.get('/api/notifications/unread-count/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['count'], 1)

    def test_mark_one_read_endpoint(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='x',
            date=date(2026, 9, 2),
            performed_by=self.bob,
        )
        notif = Notification.objects.create(
            recipient=self.alice,
            kind=Notification.Kind.RECORD_CREATED,
            casework=record,
            actor=self.bob,
        )
        res = self.client.post(f'/api/notifications/{notif.pk}/read/')
        self.assertEqual(res.status_code, 200)
        notif.refresh_from_db()
        self.assertTrue(notif.is_read)

    def test_mark_all_read_endpoint(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='x',
            date=date(2026, 9, 2),
            performed_by=self.bob,
        )
        for _ in range(3):
            Notification.objects.create(
                recipient=self.alice,
                kind=Notification.Kind.RECORD_CREATED,
                casework=record,
                actor=self.bob,
            )
        res = self.client.post('/api/notifications/read-all/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Notification.objects.filter(recipient=self.alice, is_read=False).count(), 0)

    def test_preferences_endpoint_roundtrip(self):
        res = self.client.get('/api/preferences/')
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()['notify_email'])

        res = self.client.post('/api/preferences/', {'notify_email': False}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()['notify_email'])

    def test_cannot_read_anothers_notification(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='x',
            date=date(2026, 9, 2),
            performed_by=self.alice,
        )
        notif = Notification.objects.create(
            recipient=self.bob,
            kind=Notification.Kind.RECORD_CREATED,
            casework=record,
            actor=self.alice,
        )
        # Alice tries to mark Bob's notification — get_object_or_404 should 404.
        res = self.client.post(f'/api/notifications/{notif.pk}/read/')
        self.assertEqual(res.status_code, 404)
        notif.refresh_from_db()
        self.assertFalse(notif.is_read)


class SmtpConfigTests(SimpleTestCase):
    """Pure settings-introspection smoke tests for the EMAIL_* block.

    We don't open a real SMTP connection here — that would be slow,
    flaky, and would require live Migadu credentials. These tests guard
    against the failure mode where someone removes EMAIL_USE_SSL /
    EMAIL_TIMEOUT or accidentally sets EMAIL_USE_TLS and EMAIL_USE_SSL
    both to True at once.
    """

    # All Django settings overrides need to be cleared/restored or they
    # leak across tests. override_settings does that for us.
    def test_defaults_fall_back_to_console_and_sane_security(self):
        # When EMAIL_BACKEND isn't set in the env, dev defaults to console.
        # Django's test runner overrides this to locmem so test emails
        # are captured instead of printed to stdout — that's expected.
        self.assertIn(
            settings.EMAIL_BACKEND,
            (
                'django.core.mail.backends.console.EmailBackend',  # dev
                'django.core.mail.backends.locmem.EmailBackend',   # tests
            ),
            "EMAIL_BACKEND should default to console in dev or locmem "
            "under the test runner; got something else.",
        )
        # Defaults should be safe: a reasonable timeout, and at most one
        # of EMAIL_USE_TLS / EMAIL_USE_SSL set.
        self.assertIsNotNone(settings.EMAIL_TIMEOUT)
        self.assertGreater(settings.EMAIL_TIMEOUT, 0)
        self.assertFalse(
            settings.EMAIL_USE_TLS and settings.EMAIL_USE_SSL,
            "EMAIL_USE_TLS and EMAIL_USE_SSL must not both be True — "
            "they are mutually exclusive (STARTTLS vs implicit TLS).",
        )

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
        EMAIL_HOST='smtp.migadu.com',
        EMAIL_PORT=465,
        EMAIL_USE_SSL=True,
        EMAIL_USE_TLS=False,
        EMAIL_HOST_USER='noreply@migadu-domain.example',
        EMAIL_HOST_PASSWORD='placeholder-not-real',
    )
    def test_migadu_style_config_loads_cleanly(self):
        """When ops flips the switch in .env, the settings should land
        on the smtp backend pointed at Migadu with implicit SSL."""
        self.assertEqual(settings.EMAIL_BACKEND,
                         'django.core.mail.backends.smtp.EmailBackend')
        self.assertEqual(settings.EMAIL_HOST, 'smtp.migadu.com')
        self.assertEqual(settings.EMAIL_PORT, 465)
        self.assertTrue(settings.EMAIL_USE_SSL)
        self.assertFalse(settings.EMAIL_USE_TLS)
        self.assertEqual(settings.EMAIL_HOST_USER,
                         'noreply@migadu-domain.example')
        # Mutually exclusive — STARTTLS off when implicit SSL is on.
        self.assertFalse(settings.EMAIL_USE_TLS and settings.EMAIL_USE_SSL)

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
        EMAIL_HOST='smtp.migadu.com',
        EMAIL_PORT=587,
        EMAIL_USE_SSL=False,
        EMAIL_USE_TLS=True,
    )
    def test_migadu_fallback_port_587_uses_starttls(self):
        """If 465 is blocked on a network, Migadu also accepts 587 +
        STARTTLS — the settings must reflect that route."""
        self.assertEqual(settings.EMAIL_PORT, 587)
        self.assertTrue(settings.EMAIL_USE_TLS)
        self.assertFalse(settings.EMAIL_USE_SSL)


class CaseworkPerformedByGuardTests(BaseTestCase):
    """Mass-assignment guard: `performed_by` must be server-controlled.

    Without `read_only_fields = ['performed_by', ...]` on
    CaseworkRecordSerializer, an authenticated advocate could PATCH
    `{"performed_by": <other-id>}` to silently reassign authorship —
    a quiet takeover that the audit log wouldn't catch.
    """

    def setUp(self):
        self.alice = make_user('alice', in_group='Advocate')
        self.bob = make_user('bob', in_group='Advocate')
        self.client = APIClient()
        self.client.force_login(self.alice)

    def test_performed_by_is_not_writable_via_api(self):
        record = CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='x',
            date=date(2026, 9, 2),
            performed_by=self.alice,
        )
        # Try to reassign authorship to bob. The serializer should
        # silently drop performed_by since it's now read-only.
        res = self.client.patch(
            f'/api/casework/{record.pk}/',
            {'performed_by': self.bob.pk, 'description': 'silent takeover'},
            format='json',
        )
        self.assertEqual(res.status_code, 200)
        # Author must NOT have changed.
        self.assertEqual(
            CaseworkRecord.objects.get(pk=record.pk).performed_by,
            self.alice,
        )
        # Other fields are applied normally.
        self.assertEqual(
            CaseworkRecord.objects.get(pk=record.pk).description,
            'silent takeover',
        )

class CaseworkAuditLogTests(BaseTestCase):
    """Coverage for AuditLog wiring on CaseworkRecordViewSet.

    The other viewsets (Person / Report / Media / Contact) had partial
    audit coverage; CaseworkRecord had none. These tests pin the new
    contract: create + update + retrieve + destroy all write audit rows,
    with VIEWED for retrieves.
    """

    def setUp(self):
        self.alice = make_user('alice', in_group='Advocate')
        self.bob = make_user('bob', in_group='Advocate')
        self.client = APIClient()
        self.client.force_login(self.alice)

    def _create_record(self):
        return CaseworkRecord.objects.create(
            action_type=CaseworkRecord.ActionType.OUTREACH,
            description='x',
            date=date(2026, 9, 2),
            performed_by=self.bob,
        )

    def test_create_writes_edited_audit_row(self):
        res = self.client.post('/api/casework/', {
            'action_type': CaseworkRecord.ActionType.OUTREACH,
            'description': 'a record',
            'date': '2026-09-02',
        })
        self.assertEqual(res.status_code, 201)
        rid = res.json()['id']
        rows = AuditLog.objects.filter(
            target_type='casework', target_id=rid,
            action=AuditLog.Action.EDITED,
        )
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.first().user, self.alice)
        self.assertEqual(rows.first().details, 'created')

    def test_update_writes_edited_audit_row(self):
        record = self._create_record()
        self.client.patch(
            f'/api/casework/{record.pk}/', {'description': 'updated'},
        )
        rows = AuditLog.objects.filter(
            target_type='casework', target_id=record.pk,
            action=AuditLog.Action.EDITED,
        )
        self.assertGreaterEqual(rows.count(), 1)
        self.assertEqual(rows.last().details, 'updated')

    def test_retrieve_writes_viewed_audit_row(self):
        record = self._create_record()
        self.client.get(f'/api/casework/{record.pk}/')
        rows = AuditLog.objects.filter(
            target_type='casework', target_id=record.pk,
            action=AuditLog.Action.VIEWED,
        )
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.first().user, self.alice)

    def test_destroy_writes_deleted_audit_row(self):
        # The other viewsetsets already audited destroys; casework
        # was the silent outlier. Pin it.
        record = self._create_record()
        self.client.delete(f'/api/casework/{record.pk}/')
        self.assertFalse(CaseworkRecord.objects.filter(pk=record.pk).exists())
        rows = AuditLog.objects.filter(
            target_type='casework', target_id=record.pk,
            action=AuditLog.Action.DELETED,
        )
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.first().user, self.alice)


class CaseworkPermissionGateTests(SimpleTestCase):
    """Pin the CaseworkRecordViewSet permission_classes contract.

    Audit C-1 (casework/views.py:32-33, Sept 2026): a duplicate
    `permission_classes = [permissions.IsAuthenticated]` reassigned
    the value, silently dropping `IsAdvocate`. Any authenticated
    volunteer could read every CaseworkRecord row (notes/next_steps
    often contain PII about family contacts) and create/update/delete
    them.

    The pre-existing code intent is `IsAdvocate` — see the comment
    block at casework/views.py:27-31. A regression test on the
    class attribute catches the reintroduction at import time,
    before any HTTP request is needed.
    """

    def test_casework_permission_classes_require_advocate(self):
        from rest_framework import permissions

        from cases.permissions import IsAdvocate

        from .views import CaseworkRecordViewSet

        # Class attribute — what DRF reads for the viewset's default
        # permission gate. Note: the attribute is *replaced*, not
        # mutated, so `is` and `==` are both safe.
        self.assertEqual(
            CaseworkRecordViewSet.permission_classes,
            [permissions.IsAuthenticated, IsAdvocate],
            'CaseworkRecordViewSet.permission_classes must require '
            'IsAdvocate. A second `permission_classes = [...]` '
            'assignment in casework/views.py silently overrides the '
            'first; see audit C-1.',
        )


class DeliveryTests(BaseTestCase):
    """The e-mail and in-app channels do what each person chose."""

    def setUp(self):
        self.author = make_user('author', in_group='Advocate')
        self.reader = make_user('reader', in_group='Advocate')
        self.record = CaseworkRecord.objects.create(
            action_type='legal', description='d', date=date(2026, 1, 1),
            performed_by=self.author)
        self.client = APIClient()
        self.client.force_login(self.reader)

    def emit(self):
        with self.captureOnCommitCallbacks(execute=True):
            notifications.emit_event(
                notifications.build_create_event(self.record, self.author))
        return Notification.objects.get(recipient=self.reader)

    def test_a_failed_email_is_not_marked_as_sent(self):
        with mock.patch('casework.notifications.send_mail', side_effect=OSError('down')) as send, \
                self.assertLogs('casework.notifications', 'WARNING'):
            row = self.emit()
        self.assertFalse(send.call_args.kwargs['fail_silently'])
        self.assertIsNone(row.emailed_at)

    def test_nobody_without_an_address_is_marked(self):
        nowhere = make_user('nowhere', in_group='Advocate')
        type(nowhere).objects.filter(pk=nowhere.pk).update(email='')
        self.emit()
        self.assertIsNone(Notification.objects.get(recipient=nowhere).emailed_at)
        self.assertIsNotNone(Notification.objects.get(recipient=self.reader).emailed_at)

    def test_in_app_switched_off(self):
        UserPreference.objects.filter(user=self.reader).update(notify_inapp=False)
        self.assertIsNotNone(self.emit().emailed_at)
        self.assertEqual(self.client.get('/api/notifications/').json()['count'], 0)
        self.assertEqual(self.client.get('/api/notifications/unread-count/').json(), {'count': 0})
        self.assertEqual(
            self.client.get('/api/dashboard/').json()['summary']['unread_notifications'], 0)
        # Neither when somebody opens one's own record.
        UserPreference.objects.filter(user=self.author).update(notify_inapp=False)
        self.client.get(f'/api/casework/{self.record.pk}/')
        self.assertFalse(Notification.objects.filter(recipient=self.author).exists())

    def test_records_name_their_cases_in_one_query(self):
        def cost():
            with CaptureQueriesContext(connection) as queries:
                rows = self.client.get('/api/casework/').json()['results']
            return len(queries), rows

        def add(name):
            person = Person.objects.create(
                name=name, country='C', public_identity_level='anonymous')
            self.record.persons.add(person)
            return {'id': person.pk, 'name': name}

        expected = [add('A')]
        cost()
        few, rows = cost()
        self.assertEqual(rows[0]['person_names'], expected)
        expected += [add('B'), add('C')]
        CaseworkRecord.objects.create(
            action_type='legal', description='d', date=date(2026, 1, 1)).persons.set(
                Person.objects.all())
        many, rows = cost()
        self.assertEqual(many, few)
        names = next(r for r in rows if r['id'] == self.record.pk)['person_names']
        self.assertEqual(sorted(names, key=lambda n: n['id']), expected)
        self.assertEqual(rows[0]['performed_by_name'] or rows[1]['performed_by_name'], 'author')

    def test_who_did_it_and_for_whom(self):
        """The username stands in for a missing name, for people with a role."""
        for name, values in (('Open', {}), ('Draft', {'is_published': False}),
                             ('Hidden', {'public_identity_level': 'anonymous'})):
            self.record.persons.add(Person.objects.create(name=name, country='C', **values))
        self.emit()

        def row():
            return self.client.get('/api/notifications/').json()['results'][0]

        self.assertEqual(row()['actor_name'], 'author')
        self.assertCountEqual(row()['casework_persons'], ['Open', 'Draft', 'Hidden'])
        self.reader.groups.clear()
        self.assertEqual(row()['actor_name'], '')
        self.assertCountEqual(row()['casework_persons'], ['Open', 'Identity withheld'])

    def test_names_in_the_email_are_safe(self):
        person = Person.objects.create(name='A & <b>B</b>\nX', country='C')
        self.record.persons.add(person)
        event = notifications.build_create_event(self.record, self.author)
        subject, _, html = notifications.render_email(event, site_base='https://a.example')
        self.assertNotIn('\n', subject)
        self.assertIn('A &amp; &lt;b&gt;', html)

    def test_the_list_does_not_ask_per_record(self):
        def cost():
            with CaptureQueriesContext(connection) as queries:
                self.client.get('/api/casework/')
            return len(queries)

        self.client.get('/api/casework/')
        few = cost()
        for n in range(4):
            record = CaseworkRecord.objects.create(
                action_type='legal', description='d', date=date(2026, 1, 1),
                performed_by=self.author)
            row = notifications.record_seen_by(record, self.reader)
            notifications.mark_read(row, self.author)
        self.assertEqual(cost(), few)
        self.assertEqual(
            self.client.get(f'/api/casework/{record.pk}/').json()['seen_by'][0]['name'], 'reader')
