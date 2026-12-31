"""
Dashboard aggregator — single endpoint that returns a role-scoped
overview for the /dashboard page in the SvelteKit frontend.

Mounted at GET /api/dashboard/ via router.register in
backend/testimonies/urls.py. Returns a hand-rolled dict (no pagination)
because the dashboard consumes it as one cohesive payload, not a
paginated list.

Why a separate viewset and not @action on PersonViewSet?
  The dashboard aggregates Person + Report + CaseworkRecord + Notification
  + AuditLog — none of which are children of Person. Hanging the action
  off PersonViewSet would be a category error. A dedicated viewset with
  IsAuthenticated matches the repo's pattern for cross-cutting,
  role-aware payloads (cf. session_info in urls.py, which is also a
  sibling to the router, not nested under one resource).

Role scoping (matches the existing repo convention):
  staff     — sees all activity, all casework, full summary
  advocate  — sees all casework, their own activity plus
              casework-tagged activity for context
  volunteer — sees only their own activity and their own casework
  no role   — reported as `volunteer`, sees public cases and no casework
"""
from django.db.models import Count, Q
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import permissions, serializers, viewsets
from rest_framework.response import Response

from .attention import STALE_AFTER_DAYS, stale_cases
from .audit import add_target_labels
from .models import AuditLog
from .publication import Publication
from .roles import is_advocate, is_team
from .serializers import PersonListSerializer
from .visibility import (
    can_view_private, reports_prefetch, visible_persons, visible_reports,
)
from casework.models import CaseworkRecord, Notification


def _scope_for(user) -> str:
    """Role label for the frontend."""
    if user.is_staff:
        return 'staff'
    return 'advocate' if is_advocate(user) else 'volunteer'


def _by_status_counts(qs):
    """Counts by Person.current_status for the published set. Used both
    on the existing /api/persons/statistics/ endpoint and here so the
    dashboard's status breakdown stays consistent with the public stats
    page."""
    return dict(
        qs.values_list('current_status')
        .annotate(c=Count('id'))
        .values_list('current_status', 'c')
    )


def _activity_qs(user):
    """AuditLog rows visible to this user. Staff sees everything;
    advocates see their own activity plus anything tagged 'casework';
    volunteers see only their own activity."""
    if user.is_staff:
        return AuditLog.objects.all()
    if is_advocate(user):
        return AuditLog.objects.filter(
            Q(user=user) | Q(target_type='casework')
        )
    return AuditLog.objects.filter(user=user)


def _casework_qs(user):
    """All casework for advocates and staff, a volunteer's own otherwise."""
    if is_advocate(user):
        return CaseworkRecord.objects.all()
    if is_team(user):
        return CaseworkRecord.objects.filter(performed_by=user)
    return CaseworkRecord.objects.none()


class DashboardViewSet(viewsets.GenericViewSet):
    """Read-only aggregator for the /dashboard page. Single endpoint
    (list, GET only) returning a curated payload."""

    permission_classes = [permissions.IsAuthenticated]
    # drf-spectacular's schema generator insists every viewset expose
    # either a `queryset` attribute or a `get_queryset()` override —
    # even when `list()` is overridden to return a hand-rolled dict
    # that never touches a queryset. The introspection runs at the
    # viewset level, before per-method @extend_schema can intervene.
    # `AuditLog.objects.none()` is a no-op queryset that satisfies the
    # generator without affecting the response (list() builds the
    # payload from manual ORM calls and a Serializer call, never
    # calling `get_queryset`).
    queryset = AuditLog.objects.none()
    # No serializer_class — same reason: list() builds the payload by
    # hand, never calling `get_serializer`.

    @extend_schema(
        responses={
            200: OpenApiResponse(
                description='Role-scoped dashboard payload.',
                response=inline_serializer(
                    name='DashboardResponse',
                    fields={
                        'scope': serializers.ChoiceField(
                            choices=['staff', 'advocate', 'volunteer']
                        ),
                        'summary': inline_serializer(
                            name='DashboardSummary',
                            fields={
                                'open_cases': serializers.IntegerField(
                                    help_text='All cases this user may see.'
                                ),
                                'my_open_casework': serializers.IntegerField(
                                    help_text=(
                                        'Casework records visible to this '
                                        'user with status in (open, '
                                        'in_progress).'
                                    ),
                                ),
                                'unread_notifications': serializers.IntegerField(),
                                'stale_cases': serializers.IntegerField(
                                    help_text=(
                                        'Open public cases without a report in '
                                        f'the last {STALE_AFTER_DAYS} days, or '
                                        'without any report.'
                                    ),
                                ),
                            },
                        ),
                        'recent_persons': inline_serializer(
                            name='DashboardPerson',
                            fields={
                                'id': serializers.IntegerField(),
                                'name': serializers.CharField(),
                                'country': serializers.CharField(),
                                'current_status': serializers.CharField(),
                                'updated_at': serializers.DateTimeField(),
                                'profile_image_url': serializers.CharField(
                                    allow_null=True,
                                ),
                            },
                            many=True,
                        ),
                        'recent_reports': inline_serializer(
                            name='DashboardReport',
                            fields={
                                'id': serializers.IntegerField(),
                                'person': serializers.IntegerField(),
                                'person_name': serializers.CharField(),
                                'date_start': serializers.DateField(),
                                'source_type': serializers.CharField(),
                                'is_private': serializers.BooleanField(),
                            },
                            many=True,
                        ),
                        'recent_casework': inline_serializer(
                            name='DashboardCasework',
                            fields={
                                'id': serializers.IntegerField(),
                                'action_type': serializers.CharField(),
                                'status': serializers.CharField(),
                                'date': serializers.DateField(),
                                'description': serializers.CharField(),
                                'performed_by_name': serializers.CharField(
                                    allow_null=True,
                                ),
                                'person_ids': serializers.ListField(
                                    child=serializers.IntegerField(),
                                ),
                            },
                            many=True,
                        ),
                        'activity': inline_serializer(
                            name='DashboardActivityEntry',
                            fields={
                                'id': serializers.IntegerField(),
                                'timestamp': serializers.DateTimeField(),
                                'user': serializers.CharField(
                                    allow_null=True,
                                    help_text='Username, or null for anonymous.',
                                ),
                                'action': serializers.CharField(),
                                'target_type': serializers.CharField(),
                                'target_id': serializers.IntegerField(),
                                'target_label': serializers.CharField(
                                    help_text='Name of the person, or empty.'),
                                'details': serializers.CharField(),
                                'ip_address': serializers.CharField(
                                    allow_null=True,
                                ),
                            },
                            many=True,
                        ),
                        'by_status': serializers.DictField(
                            child=serializers.IntegerField(),
                            help_text=(
                                'Person count grouped by current_status '
                                '(detained, disappeared, released, '
                                'deceased, etc.). Mirrors '
                                '/api/persons/statistics/ for '
                                'consistency with the public stats page.'
                            ),
                        ),
                    },
                ),
            ),
        },
    )
    def list(self, request):
        user = request.user

        # Summary tiles ------------------------------------------------------------
        # The same count as the header of the Cases page.
        open_cases = visible_persons(request).count()
        published_qs = visible_persons(request).filter(is_published=True)

        my_open_casework = _casework_qs(user).filter(
            status__in=[CaseworkRecord.Status.OPEN, CaseworkRecord.Status.IN_PROGRESS],
        ).count()

        unread_notifications = Notification.objects.filter(
            recipient=user, is_read=False,
        ).exclude(digest_key=Notification.EMAIL_ONLY).count()

        # Recent items -------------------------------------------------------------
        recent_persons_qs = (
            published_qs
            .prefetch_related('categories', reports_prefetch(request))
            .order_by('-updated_at')[:5]
        )
        recent_persons_data = PersonListSerializer(
            recent_persons_qs, many=True, context={'request': request},
        ).data

        # `recent_reports`: lightweight payload (no narrative, no media
        # files). We deliberately avoid the full ReportSerializer to
        # keep the dashboard payload small — the user clicks through to
        # the person detail page to see the full report.
        recent_reports_data = [
            {
                'id': report.pk,
                'person': report.person_id,
                'person_name': (
                    report.person.name if can_view_private(request)
                    else Publication(report.person).display_name
                ),
                'date_start': report.date_start,
                'source_type': report.source_type,
                'is_private': report.is_private,
            }
            for report in visible_reports(request).select_related('person')
            .order_by('-created_at')[:5]
        ]

        # `recent_casework`: scoped to the user by the helper above.
        # Prefetch `persons` (M2M) and select_related `performed_by` (FK)
        # so the loop body is one batched query per relation instead
        # of 5 × 2 = 10 follow-up queries.
        recent_casework_qs = (
            _casework_qs(user)
            .select_related('performed_by')
            .prefetch_related('persons')
            .order_by('-updated_at')[:5]
        )
        recent_casework_data = [
            {
                'id': cw.id,
                'action_type': cw.action_type,
                'status': cw.status,
                'date': cw.date,
                'description': cw.description,
                'performed_by_name': (
                    cw.performed_by.get_full_name() or cw.performed_by.username
                    if cw.performed_by else None
                ),
                # Iterate the prefetched manager — .values_list() on
                # a prefetched related manager would bypass the
                # cache and issue a per-row query.
                'person_ids': [p.id for p in cw.persons.all()],
            }
            for cw in recent_casework_qs
        ]

        # `activity`: last 10 AuditLog rows scoped by role.
        activity_data = [
            {
                'id': row.pk,
                'timestamp': row.timestamp,
                'user': row.user.username if row.user else None,
                'action': row.action,
                'target_type': row.target_type,
                'target_id': row.target_id,
                'target_label': row.target_label,
                'details': row.details,
                'ip_address': row.ip_address,
            }
            for row in add_target_labels(
                request,
                _activity_qs(user).select_related('user').order_by('-timestamp')[:10])
        ]

        return Response({
            'scope': _scope_for(user),
            'summary': {
                'open_cases': open_cases,
                'my_open_casework': my_open_casework,
                'unread_notifications': unread_notifications,
                'stale_cases': stale_cases().count(),
            },
            'recent_persons': recent_persons_data,
            'recent_reports': recent_reports_data,
            'recent_casework': recent_casework_data,
            'activity': activity_data,
            'by_status': _by_status_counts(published_qs),
        })
