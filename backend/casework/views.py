from django.db.models import Prefetch
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from cases.models import AuditLog
from cases.permissions import IsAdvocate
from cases.viewsets import CaseModelViewSet

from . import notifications
from .models import CaseworkRecord, Notification, UserPreference
from .serializers import (
    CaseworkRecordSerializer,
    NotificationSerializer,
    UserPreferenceSerializer,
)


class CaseworkRecordViewSet(CaseModelViewSet):
    audit_target = 'casework'
    serializer_class = CaseworkRecordSerializer
    filterset_fields = ['action_type', 'status', 'performed_by']
    search_fields = ['description', 'notes', 'next_steps']
    ordering_fields = ['date', 'created_at', 'status']
    # The notes often name family contacts and sources.
    permission_classes = [permissions.IsAuthenticated, IsAdvocate]
    def get_queryset(self):
        # Only the kind that `CaseworkRecordSerializer.get_seen_by` reads.
        seen_prefetch = Prefetch(
            'notifications',
            queryset=Notification.objects.filter(
                kind=Notification.Kind.RECORD_SEEN,
                read_at__isnull=False,
            ).select_related('actor'),
        )
        return (
            CaseworkRecord.objects
            .prefetch_related('persons', seen_prefetch)
            .select_related('performed_by')
        )

    def is_private_row(self, instance):
        return True

    def perform_create(self, serializer):
        record = serializer.save(performed_by=self.request.user)
        self._audit(AuditLog.Action.EDITED, record, 'created')
        event = notifications.build_create_event(record, self.request.user)
        notifications.emit_event(event)
        notifications.record_seen_by(record, self.request.user)

    def perform_update(self, serializer):
        prior_status = serializer.instance.status if serializer.instance else None
        record = serializer.save()
        self._audit(AuditLog.Action.EDITED, record, 'updated')
        became_done = (
            prior_status != CaseworkRecord.Status.DONE
            and record.status == CaseworkRecord.Status.DONE
        )
        event = notifications.build_update_event(
            record, self.request.user, became_done=became_done
        )
        notifications.emit_event(event)
        notifications.record_seen_by(record, self.request.user)

    def perform_destroy(self, instance):
        self._audit(AuditLog.Action.DELETED, instance, '')
        instance.delete()

    def retrieve(self, request, *args, **kwargs):
        """GET a record. Side effect: mark the caller's own notifications
        on this record as read, and emit a 'seen by' notification to the
        author — the human-sense "verification" the feature is named for.
        Also writes an AuditLog.VIEWED row so casework-record views are
        in the same paper trail as Person / Report / Media views."""
        instance = self.get_object()
        self._audit(AuditLog.Action.VIEWED, instance, '')
        Notification.objects.filter(
            recipient=request.user,
            casework=instance,
            is_read=False,
        ).update(is_read=True, read_at=timezone.now())
        notifications.record_seen_by(instance, request.user)
        serializer = self.get_serializer(instance)
        return Response(serializer.data)


class NotificationViewSet(viewsets.ReadOnlyModelViewSet):
    """List, mark-read, read-all, unread-count. No write endpoint from
    the client other than 'mark read' — notifications are server-generated
    only."""
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]
    filterset_fields = ['is_read', 'kind']
    ordering_fields = ['created_at']
    # Required by drf-spectacular so it can resolve the queryset during
    # schema generation. We still override get_queryset() below to scope
    # by recipient=user, but the empty placeholder lets the introspector
    # walk the serializer fields without needing an auth context.
    queryset = Notification.objects.none()

    def get_queryset(self):
        qs = notifications.in_app(self.request.user).select_related(
            'actor', 'casework'
        ).prefetch_related('casework__persons')
        if self.request.query_params.get('unread') in ('1', 'true', 'True'):
            qs = qs.filter(is_read=False)
        return qs

    @extend_schema(
        request=None,
        responses=NotificationSerializer,
        description='Mark a single notification as read for the current user.',
    )
    @action(detail=True, methods=['post'], url_path='read')
    def mark_one_read(self, request, pk=None):
        notif = self.get_object()
        notifications.mark_read(notif, request.user)
        return Response(self.get_serializer(notif).data)

    @extend_schema(
        request=None,
        responses=inline_serializer(
            name='MarkAllReadResponse',
            fields={'updated': serializers.IntegerField()},
        ),
        description='Mark every unread notification as read for the current user.',
    )
    @action(detail=False, methods=['post'], url_path='read-all')
    def mark_all_read(self, request):
        count = notifications.mark_all_read(request.user)
        return Response({'updated': count})

    @extend_schema(
        responses=inline_serializer(
            name='UnreadCountResponse',
            fields={'count': serializers.IntegerField()},
        ),
        description='Count of unread notifications for the current user.',
    )
    @action(detail=False, methods=['get'], url_path='unread-count')
    def unread_count(self, request):
        return Response({'count': notifications.unread_count(request.user)})


class UserPreferenceViewSet(viewsets.ModelViewSet):
    """One row per user; we look it up by `me` rather than pk so the
    client never has to know its preference row id."""
    serializer_class = UserPreferenceSerializer
    permission_classes = [permissions.IsAuthenticated]
    # drf-spectacular requires either a queryset or get_queryset() override.
    # We override get_object() to scope by user, but the placeholder queryset
    # lets the schema introspector walk the serializer without auth.
    queryset = UserPreference.objects.none()

    def get_object(self):
        pref, _ = UserPreference.objects.get_or_create(user=self.request.user)
        return pref

    def list(self, request, *args, **kwargs):
        pref = self.get_object()
        return Response(UserPreferenceSerializer(pref).data)

    def update(self, request, *args, **kwargs):
        pref = self.get_object()
        serializer = UserPreferenceSerializer(pref, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def create(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)
