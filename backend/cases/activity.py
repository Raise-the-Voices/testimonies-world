"""
Activity feed — the recent, non-sensitive things that happened in the case
database, for a dashboard to show.

Mounted at GET /api/activity/ via router.register in
backend/testimonies/urls.py. It is a read-only list of normalised entries:
one entry per thing that happened, each with the same handful of keys, so a
consumer can sort them together without knowing which table each came from.

Why a separate viewset and not an @action on PersonViewSet?
  The feed aggregates Person + Report + CaseUpdate + Testimonial — none of
  which are children of Person. Hanging the action off PersonViewSet would
  be a category error. A dedicated viewset with IsAuthenticated matches the
  repo's pattern for cross-cutting, role-aware payloads (cf. the dashboard
  aggregator in cases/dashboard.py, and session_info in urls.py, which is
  also a sibling to the router rather than nested under one resource).

THE TIMESTAMP RULE
  Every entry is dated by the moment the row was WRITTEN, never by the
  moment the thing it describes happened:
    - Person.created_at        — when the case file was entered
    - Report.created_at        — when the report was added
    - CaseUpdate.created_at    — when the update was filed
    - Testimonial.published_at — when it went public
  Those are all DateTimeField columns, so they carry a time of day and can
  answer "2h ago" and "today".

  The bare DateField columns — Report.date_start, CaseUpdate.update_date,
  CaseEvent.event_date — deliberately do NOT date an entry. They say when
  the incident happened, which may be long before anyone wrote it down.
  A back-dated import would otherwise land at the top of a "what happened
  today" feed. The staleness of a case (how long since its last report)
  is a different fact and is computed elsewhere, from date_start, by the
  watchdog endpoint.

WHAT IS NOT IN THE FEED
  - AuditLog: it records who VIEWED and EDITED what. A feed of page views
    is noise, and the details column can echo case narratives.
  - CaseworkRecord: it is advocate-only and its notes carry unredacted
    detail about family contacts and sources. It is not volunteer-safe.
  - Anything private: the feed carries a person's masked display name (the
    same projection the public Case Information Card uses) and never the
    full name, the aliases, the date of birth, the rough location or the
    private reports. See cases/card/serializers.py for the masking rules.

Everybody sees the same public entries. The names of the people who wrote them
(`actor_name`, `actor_initials`, `title`) go to the team only.
"""

from django.db.models import Q
from drf_spectacular.utils import (OpenApiParameter, OpenApiResponse,
                                   extend_schema, inline_serializer)
from rest_framework import permissions, serializers, viewsets
from rest_framework.response import Response

from .models import CaseUpdate, Person, Report, Testimonial
from .publication import Publication, internal_report_q, public_q
from .visibility import can_view_private, public_persons


# How many entries the feed returns at once. A dashboard shows a handful
# and a "See everything" page asks for more, so the default is small and
# the ceiling is a page size rather than the whole table.
DEFAULT_LIMIT = 20
MAX_LIMIT = 100

# The kinds of thing that can be in the feed. A consumer switches on this
# to pick the wording of a line ("added a report" / "opened a case"), so
# the set is closed: a new kind is a new value here and a new wording in
# every consumer.
KIND_CASE_OPENED = 'case_opened'
KIND_REPORT_ADDED = 'report_added'
KIND_CASE_UPDATED = 'case_updated'
KIND_TESTIMONIAL_PUBLISHED = 'testimonial_published'

KINDS = (
    KIND_CASE_OPENED,
    KIND_REPORT_ADDED,
    KIND_CASE_UPDATED,
    KIND_TESTIMONIAL_PUBLISHED,
)


def _display_name(person):
    """The name as the public card and case page show it."""
    return Publication(person).display_name or 'A case'


def _actor_name(user):
    """The name of the person who did the thing, as the feed shows it.

    Only for the team. A user with no name set falls back to the username.
    """
    if user is None:
        return None
    name = (user.get_full_name() or '').strip()
    return name or user.get_username()


def _initials(name):
    """The letters on a badge: the first letter of each of the first three
    words of a name, the way VolKit's own badges read them."""
    if not name:
        return None
    return ''.join(word[0] for word in name.split()[:3] if word).upper()


class ActivityEntrySerializer(serializers.Serializer):
    """One entry of the feed, as it goes over the wire.

    Read-only by construction: every field is read_only and the endpoint
    only answers GET.
    """

    id = serializers.CharField(read_only=True)
    kind = serializers.ChoiceField(read_only=True, choices=KINDS)
    title = serializers.CharField(read_only=True)
    detail = serializers.CharField(read_only=True, allow_null=True)
    actor_name = serializers.CharField(read_only=True, allow_null=True)
    actor_initials = serializers.CharField(read_only=True, allow_null=True)
    person_id = serializers.IntegerField(read_only=True, allow_null=True)
    person_name = serializers.CharField(read_only=True, allow_null=True)
    person_status = serializers.CharField(read_only=True, allow_null=True)
    url = serializers.CharField(read_only=True, allow_null=True)
    occurred_at = serializers.DateTimeField(read_only=True)


class ActivityViewSet(viewsets.GenericViewSet):
    """GET the recent activity. Read-only: the feed is generated by
    whatever else happens in the app, never written here."""

    permission_classes = [permissions.IsAuthenticated]
    # The feed is a capped digest, not a paged list: the response is
    # {"entries": [...]}, so the schema must not wrap it in the
    # {count, next, previous, results} envelope.
    pagination_class = None
    # drf-spectacular's schema generator insists every viewset expose
    # either a `queryset` attribute or a `get_queryset()` override —
    # even when `list()` returns a hand-rolled list that never touches a
    # queryset. The introspection runs at the viewset level, before
    # per-method @extend_schema can intervene. `Person.objects.none()` is a
    # no-op queryset that satisfies the generator without affecting the
    # response (list() builds the payload from manual ORM calls, never
    # calling `get_queryset`).
    queryset = Person.objects.none()

    def _entries(self, request, limit, kind=None):
        """The feed's entries, newest first.

        Each source is queried for the rows that are PUBLIC — a published
        case, a report on a published case, an update to a published case,
        a published testimonial — and for a few of the most recent ones
        only. The feed is a digest of the newest things, not a paginated
        walk over the whole history, so each source is capped and the
        entries are merged and trimmed afterwards.

        `kind` narrows the feed BEFORE the limit: only the sources of that
        kind are read, so `?kind=X&limit=N` returns up to N entries of
        kind X however many newer entries of other kinds there are.
        """
        # Sign-up is open, so volunteers are named to the team only.
        named = can_view_private(request)

        def actor_of(user):
            return _actor_name(user) if named else None

        def wanted(entry_kind):
            return kind is None or kind == entry_kind

        entries = []

        # --- Cases opened ---------------------------------------------------
        # A published case file, entered by somebody.
        cases = (
            public_persons()
            .select_related('created_by')
            .order_by('-created_at')[:limit]
        )
        for person in (cases if wanted(KIND_CASE_OPENED) else ()):
            actor = actor_of(person.created_by)
            entries.append({
                'id': f'case-{person.pk}',
                'kind': KIND_CASE_OPENED,
                'title': actor or 'Raise the Voices',
                'detail': 'opened a new case',
                'actor_name': actor,
                'actor_initials': _initials(actor),
                'person_id': person.pk,
                'person_name': _display_name(person),
                'person_status': person.current_status,
                'url': f'/persons/{person.pk}',
                'occurred_at': person.created_at,
            })

        # --- Reports added --------------------------------------------------
        # A report on a published case. The report's own subject is the
        # case, so the line names the case, not the report. A private
        # report is hidden from the public case page, so it is hidden
        # from the feed too — "the feed never carries a record that the
        # case's own page does not publish".
        reports = (
            Report.objects
            .filter(public_q('person__'))
            .exclude(internal_report_q())
            .select_related('person', 'created_by')
            .order_by('-created_at')[:limit]
        )
        for report in (reports if wanted(KIND_REPORT_ADDED) else ()):
            actor = actor_of(report.created_by)
            entries.append({
                'id': f'report-{report.pk}',
                'kind': KIND_REPORT_ADDED,
                'title': actor or 'Raise the Voices',
                'detail': 'added a report',
                'actor_name': actor,
                'actor_initials': _initials(actor),
                'person_id': report.person_id,
                'person_name': _display_name(report.person),
                'person_status': report.person.current_status,
                'url': f'/persons/{report.person_id}',
                'occurred_at': report.created_at,
            })

        # --- Case updates ---------------------------------------------------
        # A follow-up update on a published case file. Only the ones that
        # carry an update date are public; an update with no date is a
        # draft that has not been filed.
        updates = (
            CaseUpdate.objects
            .filter(public_q('person__'), update_date__isnull=False)
            .select_related('person', 'verified_by')
            .order_by('-created_at')[:limit]
        )
        for update in (updates if wanted(KIND_CASE_UPDATED) else ()):
            actor = actor_of(update.verified_by)
            entries.append({
                'id': f'update-{update.pk}',
                'kind': KIND_CASE_UPDATED,
                'title': actor or 'Raise the Voices',
                'detail': 'updated a case',
                'actor_name': actor,
                'actor_initials': _initials(actor),
                'person_id': update.person_id,
                'person_name': _display_name(update.person),
                'person_status': update.person.current_status,
                'url': f'/persons/{update.person_id}',
                'occurred_at': update.created_at,
            })

        # --- Testimonials published -----------------------------------------
        # A testimonial that went public. The person's name is the
        # testimonial's own title, which its author wrote for publication.
        testimonials = (
            Testimonial.objects
            .filter(Q(person__isnull=True) | public_q('person__'),
                    status=Testimonial.Status.PUBLISHED, published_at__isnull=False)
            # The list and detail of testimonials hide one whose case the
            # family refused, also when it is linked through its report.
            .exclude(report__person__consent_public_publication='no')
            .select_related('person', 'published_by')
            .order_by('-published_at')[:limit]
        )
        for testimonial in (testimonials if wanted(KIND_TESTIMONIAL_PUBLISHED) else ()):
            actor = actor_of(testimonial.published_by)
            entries.append({
                'id': f'testimonial-{testimonial.pk}',
                'kind': KIND_TESTIMONIAL_PUBLISHED,
                'title': actor or 'Raise the Voices',
                'detail': 'published a testimony',
                'actor_name': actor,
                'actor_initials': _initials(actor),
                'person_id': testimonial.person_id,
                'person_name': (
                    _display_name(testimonial.person)
                    if testimonial.person_id else None
                ),
                'person_status': (
                    testimonial.person.current_status
                    if testimonial.person_id else None
                ),
                'url': f'/testimonials/{testimonial.pk}',
                'occurred_at': testimonial.published_at,
            })

        # --- The newest first ------------------------------------------------
        # Each source was capped on its own, so the merge is trimmed to the
        # limit afterwards. The sort is on the timestamp the entry is dated
        # by, which is always the moment the row was written.
        entries.sort(key=lambda e: e['occurred_at'], reverse=True)
        return entries[:limit]

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name='limit',
                required=False,
                type=int,
                location=OpenApiParameter.QUERY,
                description=(
                    'How many entries to return. '
                    f'Default {DEFAULT_LIMIT}, at most {MAX_LIMIT}.'
                ),
            ),
            OpenApiParameter(
                name='kind',
                required=False,
                type=str,
                enum=list(KINDS),
                location=OpenApiParameter.QUERY,
                description='Only the entries of this kind.',
            ),
        ],
        responses={
            200: OpenApiResponse(
                description='The recent activity, newest first.',
                response=inline_serializer(
                    name='ActivityFeedResponse',
                    fields={
                        'entries': ActivityEntrySerializer(many=True),
                    },
                ),
            ),
        },
        description=(
            'Recent, non-sensitive activity from the case database: cases '
            'opened, reports added, case updates and published '
            'testimonials. Every entry is dated by when the row was '
            'written, not by when the thing it describes happened. The '
            'names shown are the same masked names the public Case '
            'Information Card publishes.'
        ),
    )
    def list(self, request):
        limit = request.query_params.get('limit')
        try:
            limit = int(limit) if limit is not None else DEFAULT_LIMIT
        except (TypeError, ValueError):
            limit = DEFAULT_LIMIT
        limit = max(1, min(limit, MAX_LIMIT))

        kind = request.query_params.get('kind') or None
        entries = self._entries(request, limit, kind)

        return Response({
            'entries': ActivityEntrySerializer(entries, many=True).data,
        })
