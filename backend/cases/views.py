import logging
import posixpath
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, F, IntegerField, Max, Prefetch, Q, When
from django.http import (
    FileResponse, HttpResponse, HttpResponseForbidden, HttpResponseNotFound,
    HttpResponsePermanentRedirect,
)
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django_filters import rest_framework as filters
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import (OpenApiParameter, OpenApiResponse, extend_schema,
                                   inline_serializer)
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from . import adoption, audit
from .adoption import AdoptionStateSerializer
from .attention import AttentionEntrySerializer, attention_entries
from .card.serializers import CaseCardPayloadSerializer
from .countries import aggregate_countries, country_q
from .files import lock_case_of, stored_names
from .models import AuditLog, CaseCategory, CaseEvent, FamilyRelationship, Media, Person, Report, Source
from .ordering import PersonOrderingFilter
from .permissions import IsAdvocate, IsVolunteer, IsVolunteerRole
from .publication import (
    Publication, free_text_q, internal_report_q, located_q, named_q,
    public_sort_columns, report_is_internal,
)
from .roles import request_is_advocate
from .search import PersonSearchFilter
from .serializers import (
    AuditLogSerializer,
    CaseCategorySerializer,
    FamilyRelationshipSerializer,
    MediaSerializer,
    PersonDetailSerializer,
    PersonListSerializer,
    PersonWriteSerializer,
    ReportInternalWriteSerializer,
    ReportSerializer,
    SourceSerializer,
)
from .statuses import ENDED_STATUSES
from .storage import (
    PROTECTED_PREFIX, SENSITIVE_PREFIX, media_storage_router, profile_storage_router,
)
from .throttles import WITH_ACTION_LIMITS
from .viewsets import CaseModelViewSet
from .visibility import (
    can_view_private, media_prefetch, person_detail_prefetches, reports_prefetch,
    visible_media, visible_persons, visible_relationships, visible_reports,
    visible_sources,
)

logger = logging.getLogger(__name__)


def _snapshot(person):
    """The columns of a case and its categories, to name what an edit changed."""
    values = {f.name: getattr(person, f.attname) for f in Person._meta.concrete_fields
              if f.name not in ('updated_at', 'profile_image_original')}
    values['profile_image'] = person.profile_image.name if person.profile_image else ''
    return {**values, 'categories': sorted(c.pk for c in person.categories.all())}


class PersonFilter(filters.FilterSet):
    country = filters.CharFilter(method='filter_country')
    status = filters.CharFilter(field_name='current_status')
    category = filters.ModelMultipleChoiceFilter(
        field_name='categories',
        queryset=CaseCategory.objects.all(),
    )
    quality = filters.NumberFilter(field_name='quality_tier')
    name = filters.CharFilter(method='filter_name')

    # --- Recency / staleness filters -----------------------------------
    # `stale` is a relative-day window ("show me cases not touched in
    # 90+ days") rather than an absolute date — that's what HR
    # advocates actually use. Internally we resolve it to
    # updated_at < now() - N days in `filter_stale` below. The
    # absolute `updated_after` / `updated_before` filters are kept
    # for power users who want exact date windows (e.g., "everything
    # between 2024-01-01 and 2024-03-31"); both can be combined
    # with `stale` — the AND is intentional.
    # `CharFilter` rather than `NumberFilter` because we want the
    # `filter_stale` method to receive the raw value and decide
    # what's valid (negative, non-numeric → ignore gracefully). Using
    # `NumberFilter` runs DRF's int validator before the method fires
    # and returns 400 for "abc", which we don't want — the filter
    # should be opt-in, never error out the whole list call.
    stale = filters.CharFilter(method='filter_stale')
    updated_after = filters.DateFilter(field_name='updated_at', lookup_expr='gte')
    updated_before = filters.DateFilter(field_name='updated_at', lookup_expr='lte')

    # --- Last-known window ----------------------------------------------
    # A window on `last_known_date` — "people we last had word of
    # after March 2026". Unlike `updated_after` / `updated_before`,
    # which date our *record-keeping*, these date the *situation*:
    # the last time the person was known to be alive.
    #
    # Both bounds are inclusive and both exclude rows with no
    # last-known date at all (a NULL is not "on or after March 2026").
    last_known_after = filters.DateFilter(field_name='last_known_date', lookup_expr='gte')
    last_known_before = filters.DateFilter(field_name='last_known_date', lookup_expr='lte')

    class Meta:
        model = Person
        fields = ['country', 'current_status', 'medical_status',
                  'quality_tier', 'gender', 'is_published']

    # The public must not find a case by a value that is withheld from it.
    def filter_country(self, queryset, name, value):
        if not can_view_private(self.request):
            queryset = queryset.filter(located_q())
        return queryset.filter(country_q(value))

    def filter_name(self, queryset, name, value):
        if not can_view_private(self.request):
            queryset = queryset.filter(named_q())
        return queryset.filter(name__icontains=value)

    def filter_stale(self, queryset, name, value):
        """`?stale=N` → persons with updated_at older than N days.

        Stale is computed against updated_at (last edit), not
        last_known_date (the date the case actually occurred) — the
        former tells you whether the record has been touched recently,
        which is what "abandoned case" means in advocate workflows.
        `last_known_date` is a property of the situation, not of our
        record-keeping; the `last_known_after` / `last_known_before`
        filters are the ones that window on it.
        """
        if value is None or value == '':
            return queryset
        try:
            days = int(value)
        except (TypeError, ValueError):
            return queryset
        if days < 0:
            return queryset
        try:
            cutoff = timezone.now() - timedelta(days=days)
        except OverflowError:
            return queryset.none()  # older than the calendar goes
        return queryset.filter(updated_at__lt=cutoff)


# Fields on Person whose edits auto-write a CaseEvent row in
# `PersonViewSet.perform_update`. One row per changed field per save.
# All five are surfaced in the public person-detail timeline (the
# "Status history" feed on the case page). A future PR can extend
# this tuple without touching perform_update's diff logic.
_STATUS_HISTORY_FIELDS = (
    'current_status',
    'medical_status',
    'current_status_date',
    'current_status_source',
    'current_status_verification',
)


class PersonViewSet(CaseModelViewSet):
    """Person CRUD.

    Read access (list / retrieve): anyone can read public cases, masked as
    the family asked (see publication.py). The team reads everything.

    Write access (create / update / destroy):
        - Must be authenticated (`IsAuthenticatedOrReadOnly`).
        - Must be a Volunteer, Advocate, or staff (`IsVolunteer`).
        - Deleting is for staff only.

    Delete is hard-delete (not soft) — Person has no provenance
    requirement like Contact does (see contacts/views.py). FKs are CASCADE
    in models.py, so deleting a Person removes its Reports (and any
    Media those Reports reference), its Media rows, and any
    FamilyRelationship rows on either end. Its files go to quarantine
    (cases/files.py).

    Every delete writes a single `AuditLog` row capturing the snapshot
    *before* the row vanishes, so the deletion is traceable even after
    the Person row is gone.

    Filtering (django-filter):
      ?search=           field-weighted text search over identity fields
                          only — name, legal_name, aliases. Each match
                          is scored (name=100/25, legal_name=80/20,
                          aliases=60, exact vs substring); results are
                          ordered by `-search_score, deceased_rank,
                          -created_at`. Minimum 2 characters. `country`
                          has its own dropdown filter; `summary_narrative`
                          has its own FTS path (cases/search.py,
                          migration 0022). Searching for short substrings
                          like `pakis` or `moh` no longer leaks into the
                          country / narrative columns.
      ?country=          exact match (case-insensitive)
      ?current_status=   exact match
      ?medical_status=   exact match
      ?quality_tier=     exact match
      ?gender=           exact match
      ?is_published=     exact match (true|false)
      ?category=         repeatable, M2M match against CaseCategory
      ?stale=N           persons whose updated_at is older than N days
                          (relative window — advocates use this to flag
                          abandoned cases)
      ?updated_after=    updated_at >= YYYY-MM-DD
      ?updated_before=   updated_at <= YYYY-MM-DD
      ?last_known_after= last_known_date >= YYYY-MM-DD — people we
                          last had word of on or after that date
      ?last_known_before= last_known_date <= YYYY-MM-DD
      ?ordering=         any of: name, country, current_status,
                          updated_at, created_at, last_known_date
                          (prefix with '-' for descending). Default:
                          deceased cases last, then newest-submitted
                          first. An explicit ?ordering= replaces both
                          keys — a caller who asks for `name` gets a
                          pure A-Z list with deceased cases
                          interleaved. `last_known_date` sorts the
                          cases with no last-known date last in both
                          directions, so the list never opens with
                          the cases whose date was never recorded.
                          With ?search= and no explicit ?ordering=, the
                          best match comes first.
      ?page=N            paginated, PAGE_SIZE=10
    """

    filterset_class = PersonFilter
    # Override the project-default `SearchFilter` (which would search
    # country + summary_narrative too) with our field-weighted filter
    # that only scores identity fields. The ordering backend is
    # `PersonOrderingFilter` (not DRF's plain `OrderingFilter`) so that
    # `?ordering=last_known_date` sorts the cases whose last-known
    # date was never recorded to the end instead of the top — see
    # cases/ordering.py for why the two database backends disagree on
    # a bare `order_by`.
    #
    # Class references, not dotted-path strings: DRF auto-resolves
    # strings only on `api_settings.DEFAULT_FILTER_BACKENDS`. A string
    # value here is iterated as-is in `filter_queryset`, and the
    # subsequent `backend()` call raises `TypeError: 'str' object is
    # not callable` — which is exactly the failure mode on 2026-09-28
    # where every `/api/persons/` request 500'd.
    filter_backends = [DjangoFilterBackend, PersonSearchFilter, PersonOrderingFilter]
    ordering_fields = ['name', 'country', 'current_status',
                       'updated_at', 'created_at', 'last_known_date']
    # Default ordering for the catalog. `deceased_rank` (annotated in
    # get_queryset for the list action) sorts deceased cases to the end:
    # the catalog is a call to action, and there is nothing a volunteer
    # can do for someone already confirmed dead, so those rows shouldn't
    # occupy the first page ahead of people who are still detained or
    # disappeared. Within each of the two groups the previous default —
    # newest submitted first — is preserved.
    #
    # Not listed in `ordering_fields`: that list is the allow-list for
    # caller-supplied ?ordering=, and `deceased_rank` is an internal
    # annotation, not a documented sort key. DRF only validates
    # caller-supplied values against it, so the default below is
    # unaffected.
    ordering = ['deceased_rank', '-created_at', '-id']
    permission_classes = [permissions.IsAuthenticatedOrReadOnly, IsVolunteer]
    # `create` is the /submit form, the likeliest target for spam.
    throttle_scopes = {
        'create': 'submit',
        'update': 'mutation',
        'partial_update': 'mutation',
        'destroy': 'mutation',
        'adopt': 'mutation',
    }

    audit_target = 'person'

    def get_authenticate_header(self, request):
        # DRF answers a signed-out caller 403 when the authentication
        # class has no header to challenge with. The adopt endpoint
        # answers 401 instead, so a client can tell "not signed in" from
        # "signed in and not allowed". Session auth and its CSRF check
        # are unchanged; this only changes the status of that refusal.
        if getattr(self, 'action', None) == 'adopt':
            return 'Session'
        return super().get_authenticate_header(request)

    def get_queryset(self):
        # Prefetch reverse-FK chains that PersonDetailSerializer walks on
        # every retrieve. Without these, a single person-detail request
        # triggered ~5 follow-up queries (reports, media_files, both
        # relationship sides, and the related Person on the other end of
        # each relationship). The prefetches in visibility.py load only
        # the rows this request may see.
        #
        # `select_related('created_by')` collapses the FK to User
        # (rendered as `created_by` in both PersonListSerializer and
        # PersonDetailSerializer) into the same JOIN — without it,
        # every list/detail row triggers a User fetch.
        #
        # Heavy prefetches (`reports`, `reports__media_files`, the
        # two relationship sides) are gated on `self.action` because
        # the list-shape endpoints (`watchdog`, `related`,
        # `statistics`, `countries`) return PersonListSerializer
        # which only walks `categories` + `media_files`. Prefetching
        # reports/relationships on those endpoints was a per-page
        # tax with no consumer.
        #
        qs = visible_persons(self.request).select_related('created_by')
        # The `list` action renders `report_count` on
        # PersonListSerializer. We compute it in Python from the
        # `reports` prefetch in the serializer (see
        # PersonListSerializer.get_report_count) rather than
        # annotating here — `annotate(report_count=Count('reports'))`
        # adds a GROUP BY to the main SELECT that breaks
        # prefetch_related's batching for the other prefetches
        # (Django can't fold a per-row report JOIN into the same
        # query plan that the 'reports' / 'reports__media_files' /
        # 'media_files' / 'relationships_*' prefetches need to
        # traverse, so they degrade to per-row queries).
        if self.action == 'attention':
            pass  # loads what it shows after its own limit
        elif self.action in ('watchdog', 'related', 'statistics', 'countries'):
            # List-shape endpoints return PersonListSerializer which
            # walks categories + media_files + (for related) reports
            # (for get_report_count + get_days_since_last_report). The
            # watchdog annotation (`annotate(last_report_date=Max(...))`)
            # also reads the reports table, so we prefetch reports
            # there too. Skip reports__media_files and the two
            # relationship sides — those are detail-only.
            qs = qs.prefetch_related('categories')
            if self.action in ('watchdog', 'related'):
                qs = qs.prefetch_related(reports_prefetch(self.request))
        elif self.action == 'list':
            qs = qs.prefetch_related('categories', reports_prefetch(self.request))
        else:
            # retrieve / create / update / partial_update /
            # destroy — PersonDetailSerializer walks everything.
            qs = qs.prefetch_related(*person_detail_prefetches(self.request))

        # Sort key backing the `ordering` attribute above. Annotated for
        # EVERY action, not just `list`: GenericAPIView.get_object() runs
        # `filter_queryset(get_queryset())` too, so `retrieve`, `update`,
        # `partial_update` and `destroy` all push the default ordering
        # through OrderingFilter. Scoping this to `self.action == 'list'`
        # raises FieldError on every detail route — the annotation has to
        # exist anywhere the ordering might be applied.
        #
        # A CASE expression adds no GROUP BY of its own, so unlike the
        # Count() annotation discussed above it does not break the
        # prefetch batching. Where `watchdog` / `related` layer their own
        # aggregates on top, Django folds this column into their GROUP BY
        # harmlessly — it is functionally dependent on current_status, and
        # the primary key is already in the grouping.
        if not can_view_private(self.request):
            qs = qs.annotate(**public_sort_columns())
        return qs.annotate(
            deceased_rank=Case(
                When(current_status=Person.Status.DECEASED, then=1),
                default=0,
                output_field=IntegerField(),
            ),
        )

    def perform_destroy(self, instance):
        if not self.request.user.is_staff:
            raise PermissionDenied('Only staff can delete a case.')
        self._audit(AuditLog.Action.DELETED, instance, audit.contents_of_case(instance))
        instance.delete()

    def get_serializer_class(self):
        # The card action answers with its own masked projection, not
        # with the person detail shape — see cases/card/serializers.py.
        if self.action == 'card':
            return CaseCardPayloadSerializer
        if self.action == 'list':
            return PersonListSerializer
        if self.action in ('create', 'update', 'partial_update'):
            return PersonWriteSerializer
        return PersonDetailSerializer

    def perform_create(self, serializer):
        # Only staff and advocates decide on publication. A volunteer's case is
        # published by default, but may be entered as a draft.
        user = self.request.user
        if not request_is_advocate(self.request) and serializer.validated_data.get('is_published'):
            serializer.validated_data.pop('is_published')
        try:
            instance = serializer.save(created_by=user)
        except (OSError, IOError) as exc:
            # `profile_image` write to PUBLIC_MEDIA_ROOT can fail
            # with disk-full / read-only / missing-dir. Convert to a
            # 400 with a field-scoped message instead of a 500 — the
            # volunteer can retry, or an admin can fix storage.
            logger.exception(
                'PersonViewSet.perform_create: profile_image write failed',
            )
            raise serializers.ValidationError({
                'profile_image': (
                    'Could not save the image. '
                    'Try again or contact an admin if the problem persists.'
                ),
            }) from exc
        except IntegrityError as exc:
            # Last-resort DB conflict that slipped past the serializer
            # validators (race not foreseen; a future unique constraint
            # we forgot to migrate; etc.). Convert to a clean 400.
            logger.exception('PersonViewSet.perform_create: IntegrityError')
            raise serializers.ValidationError({
                'non_field_errors': (
                    'Could not save due to a data conflict. '
                    'Refresh the page and try again.'
                ),
            }) from exc
        self._audit(AuditLog.Action.EDITED, instance, 'created')
        if getattr(instance, '_first_report_id', None):
            audit.record(self.request, AuditLog.Action.EDITED, 'report',
                         instance._first_report_id, 'created with the case')

    def perform_update(self, serializer):
        # Same `is_published` guard as perform_create. A volunteer
        # who somehow PATCHes the published flag silently has it
        # dropped instead of 403-ing — fail-open on this field because
        # the alternative breaks the /submit flow which legitimately
        # sends other writable fields alongside it.
        user = self.request.user
        if not request_is_advocate(self.request):
            serializer.validated_data.pop('is_published', None)
        # Status-change capture: every edit that touches one of the
        # status-ish fields writes a CaseEvent row. The whole block is
        # in a transaction so a DB failure on either side rolls back.
        # We diff after save() (rather than comparing validated_data to
        # the instance) because validated_data only carries the fields
        # the caller sent — an unchanged field would diff against the
        # new value via the instance attribute, which is the right
        # comparison.
        old_values = {
            f: getattr(serializer.instance, f)
            for f in _STATUS_HISTORY_FIELDS
        }
        before = _snapshot(serializer.instance)
        try:
            with transaction.atomic():
                instance = serializer.save()
                new_values = {
                    f: getattr(instance, f) for f in _STATUS_HISTORY_FIELDS
                }
                for field in _STATUS_HISTORY_FIELDS:
                    if old_values[field] != new_values[field]:
                        CaseEvent.objects.create(
                            person=instance,
                            event_kind=CaseEvent.EventKind.STATUS_CHANGE,
                            event_date=timezone.now().date(),
                            description=f'{field}: {old_values[field]} → {new_values[field]}',
                            source='auto',
                            created_by=user,
                        )
                # Audit-log the update (audit H-2). Inside the atomic block
                # so the audit + CaseEvent rows either both land or both
                # roll back together with the save.
                self._audit(AuditLog.Action.EDITED, instance,
                            audit.changed_fields(before, _snapshot(instance)))
        except (OSError, IOError) as exc:
            # `profile_image` write to PUBLIC_MEDIA_ROOT can fail
            # with disk-full / read-only / missing-dir. Convert to a
            # 400 with a field-scoped message instead of a 500 — the
            # volunteer can retry, or an admin can fix storage.
            logger.exception(
                'PersonViewSet.perform_update: profile_image write failed',
            )
            raise serializers.ValidationError({
                'profile_image': (
                    'Could not save the image. '
                    'Try again or contact an admin if the problem persists.'
                ),
            }) from exc
        except IntegrityError as exc:
            logger.exception('PersonViewSet.perform_update: IntegrityError')
            raise serializers.ValidationError({
                'non_field_errors': (
                    'Could not save due to a data conflict. '
                    'Refresh the page and try again.'
                ),
            }) from exc

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        self._audit(AuditLog.Action.VIEWED, instance, '')
        return Response(self.get_serializer(instance).data)

    @extend_schema(exclude=True)
    @action(detail=True, methods=['get'], url_path='photo-original',
            permission_classes=[IsAdvocate])
    def photo_original(self, request, pk=None):
        """The untouched portrait, with its hidden data."""
        person = self.get_object()
        self._audit(AuditLog.Action.DOWNLOADED, person, 'original portrait')
        return send_original(profile_storage_router(), person.profile_image_original)

    @extend_schema(
        responses={200: PersonListSerializer(many=True)},
        description=(
            'Persons ordered by urgency: never reported on first, then the '
            'longest without a report. Closed cases are left out. At most 50.'
        ),
    )
    @action(detail=False, methods=['get'])
    def watchdog(self, request):
        """Persons ordered by urgency — days since last report, weighted by critical status."""
        counted = None if can_view_private(request) else ~internal_report_q('reports__')
        persons = (
            self.get_queryset()
            .annotate(last_report_date=Max('reports__date_start', filter=counted))
            .exclude(current_status__in=ENDED_STATUSES)
            .order_by(F('last_report_date').asc(nulls_first=True), 'pk')[:50]
        )
        serializer = PersonListSerializer(persons, many=True, context={'request': request})
        return Response(serializer.data)

    @extend_schema(
        responses={
            200: OpenApiResponse(
                description='Aggregated counts by status / country / category / medical status.',
                response=inline_serializer(
                    name='StatisticsResponse',
                    fields={
                        'total': serializers.IntegerField(),
                        'by_status': serializers.DictField(child=serializers.IntegerField()),
                        'by_country': serializers.ListField(child=inline_serializer(
                            name='StatisticsCountryCount',
                            fields={
                                'country': serializers.CharField(),
                                'count': serializers.IntegerField(),
                            },
                        )),
                        'by_category': inline_serializer(
                            name='CategoryCount',
                            fields={
                                'name': serializers.CharField(),
                                'count': serializers.IntegerField(),
                            },
                            many=True,
                        ),
                        'by_medical': serializers.DictField(child=serializers.IntegerField()),
                    },
                ),
            ),
        },
    )
    @action(detail=False, methods=['get'])
    def statistics(self, request):
        """Aggregate statistics for dashboard."""
        # The same cases as the list: public ones for a visitor, all for the team.
        qs = visible_persons(request)
        # `count` answers "how many cases were entered", optionally for one
        # country (?country=) and since a date (?created_since=YYYY-MM-DD).
        counted = PersonFilter(
            {'country': request.query_params.get('country', '').strip()},
            queryset=qs, request=request).qs
        since = request.query_params.get('created_since')
        if since:
            try:
                since_date = parse_date(since)
            except ValueError:  # the right shape, but no such day
                since_date = None
            if since_date is None:
                return Response({'created_since': 'Use YYYY-MM-DD.'}, status=400)
            counted = counted.filter(created_at__date__gte=since_date)
        return Response({
            'total': qs.count(),
            'count': counted.count(),
            'by_status': dict(
                qs.values_list('current_status').annotate(c=Count('id')).values_list('current_status', 'c')
            ),
            'by_country': aggregate_countries(self._located(qs)),
            'by_category': list(
                CaseCategory.objects.annotate(
                    count=Count('person', filter=Q(person__in=qs))
                ).values('name', 'count').order_by('-count')
            ),
            'by_medical': dict(
                qs.values_list('medical_status').annotate(c=Count('id')).values_list('medical_status', 'c')
            ),
        })

    def _located(self, queryset):
        """Without the cases whose country the public must not learn."""
        if can_view_private(self.request):
            return queryset
        return queryset.filter(located_q())

    @extend_schema(
        responses=inline_serializer(
            name='CountryCountEntry',
            fields={
                'country': serializers.CharField(),
                'count': serializers.IntegerField(),
            },
            many=True,
        ),
        description=(
            'List of countries with case counts. Counts are dynamic — when '
            'other filters are present, counts reflect the filtered subset. '
            'The `country` filter itself is ignored (the dropdown always '
            'shows every country regardless of which is selected).'
        ),
    )
    @action(detail=False, methods=['get'])
    def countries(self, request):
        """List of countries with case counts — case-insensitive merge.

        Counts are dynamic: when other filters are active in the query
        string (current_status, medical_status, quality_tier, gender,
        category, etc.), counts reflect the filtered subset. The `country`
        filter itself is intentionally excluded so the dropdown keeps
        showing every country regardless of which one is selected.
        """
        qs = visible_persons(request)

        # Apply every query param EXCEPT `country` (we're aggregating by
        # country — applying a country filter would only return that
        # country). Empty values are skipped so the absence of a filter
        # behaves as "no filter".
        filter_params = {
            k: v for k, v in request.query_params.items()
            if k != 'country' and v
        }
        if filter_params:
            qs = PersonFilter(filter_params, queryset=qs, request=request).qs

        rows = aggregate_countries(self._located(qs))
        return Response([
            {'country': name, 'count': count}
            for name, count in rows
        ])

    @extend_schema(
        responses=inline_serializer(
            name='RelatedPersonsResponse',
            fields={
                # Reuse PersonListSerializer shape. Inline definition
                # would duplicate PersonListSerializer's fields — the
                # serializer referenced here is the same class the
                # /watchdog and /statistics actions return, so the
                # generated TS client types line up across endpoints.
                'results': PersonListSerializer(many=True),
            },
        ),
        description=(
            'Top related persons for the given person ID. Heuristic: '
            'published persons who share the same country OR at least '
            'one category with the target, ranked by shared-category '
            'count (descending), then same-country (descending), then '
            'most-recently-updated. The target person is excluded. '
            'Results are capped at 6.'
        ),
    )
    @action(detail=True, methods=['get'])
    def related(self, request, pk=None):
        """Top-N persons related to this one.

        Why "country OR shared category" rather than AND:
          Same-country alone is a meaningful but weak signal — two
          citizens of a country often have nothing in common. Same-
          category alone is a meaningful but weak signal — "journalist"
          is shared by journalists everywhere. Combining with OR widens
          the candidate set without forcing an artificial intersection,
          and ranking by both scores gives the strongest relationships
          the top slots. (AND would over-filter and return empty sets
          for niche categories in countries with few published persons.)

        Limits:
          - Top 6 (UI sweet spot for a sidebar — more would push the
            layout past one row on desktop).
          - Same N for any role; this endpoint isn't role-gated because
            the heuristic is the same regardless of who's asking
            (authenticated vs not affects `is_published` filter only,
            which PersonViewSet.get_queryset already handles).
        """
        target = self.get_object()

        # Pull the M2M values once so the subquery in the annotation
        # doesn't have to re-evaluate the categories list per row.
        # .all() triggers the M2M fetch; values_list('pk', flat=True)
        # gives a plain list usable in a subquery filter.
        target_category_ids = list(target.categories.values_list('pk', flat=True))

        qs = self.get_queryset().exclude(pk=target.pk)

        # Pre-filter: same country OR shared category. Without this,
        # the annotation could produce zeros for totally unrelated
        # persons — and "no related cases" is what we want for
        # unrelated matches anyway.
        same_country = Q(country=target.country)
        if not target.country:
            same_country = Q(pk__in=[])
        elif not can_view_private(request):
            # Being listed here must not give a withheld country away.
            same_country &= located_q()
            if Publication(target).precision == 'withheld':
                same_country = Q(pk__in=[])
        qs = qs.filter(same_country | Q(categories__in=target_category_ids))

        # Annotate with the two scoring columns. The conditional
        # expression lets same_country sort work even when the target
        # has no country set (returns 0 for every row, no break).
        qs = qs.annotate(
            same_country=Case(
                When(same_country, then=1),
                default=0,
                output_field=IntegerField(),
            ),
            shared_categories=Count(
                'categories',
                filter=Q(categories__in=target_category_ids),
                distinct=True,
            ),
        ).distinct()

        # Rank: most-shared-categories first, then same-country, then
        # recency. The .distinct() above collapses the M2M JOIN
        # duplicates the annotation would otherwise produce.
        qs = qs.order_by('-shared_categories', '-same_country', '-updated_at')[:6]

        serializer = PersonListSerializer(qs, many=True, context={'request': request})
        return Response(serializer.data)

    @extend_schema(
        responses={200: CaseCardPayloadSerializer},
        description=(
            'The masked Case Information Card for this person — the '
            'publication-facing projection of the case, ready to render '
            'as a poster. The card publishes what the public case page '
            'already publishes; private reports and non-public media '
            'never contribute, and a flag that has been filled in is '
            'honoured as written (an explicit "no", "anonymous" or "do '
            'not disclose" withholds what it names). An unpublished case '
            'is a 404 for anonymous callers, matching the rest of the '
            'public catalog. `exportable` is computed server-side and '
            'says whether the case may be shared as an image; '
            '`withheld` names what was taken out of the card.'
        ),
    )
    @action(
        detail=True, methods=['get'], url_path='card',
        serializer_class=CaseCardPayloadSerializer,
    )
    def card(self, request, pk=None):
        """Case Information Card — the shareable projection of a case.

        A separate endpoint rather than a flag on the person detail
        response because the card is the ONE payload that leaves the
        platform: it gets rendered to an image and shared. Building it
        in the browser would mean shipping the advocate's view of the
        record — precise locations, medical notes, source names — to
        whoever renders the poster. The masking rules live in
        `cases/card/serializers.py`; the payload never contains a
        field that has not been cleared for publication.
        """
        person = self.get_object()
        # Every read of a case card is an audit row, like every other
        # retrieve on a sensitive viewset (see PersonViewSet.retrieve).
        self._audit(AuditLog.Action.VIEWED, person, 'card')
        serializer = CaseCardPayloadSerializer(
            person, context={'request': request},
        )
        return Response(serializer.data)

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name='limit',
                type=int,
                required=False,
                description=(
                    'At most this many entries. Omitted, less than 1, more '
                    'than 500, or not a number: at most 500.'
                ),
            ),
        ],
        responses={
            200: OpenApiResponse(
                description='The cases that need a voice.',
                response=inline_serializer(
                    name='AttentionFeedResponse',
                    fields={
                        'count': serializers.IntegerField(
                            help_text='Every qualifying case, whatever the limit.',
                        ),
                        'entries': AttentionEntrySerializer(many=True),
                    },
                ),
            ),
        },
        description=(
            'Every open, published case, the one that has gone longest '
            'without a public report first (a case never reported on comes '
            'first of all). Readable without a sign-in. Each entry is the '
            'projection the public Case Information Card publishes: the '
            'same display name, the same disclosed location and the same '
            'withheld list, so it follows each case\'s public identity and '
            'location levels (a blank level publishes what the public case '
            'page does). The advocate\'s own record, the aliases, the date '
            'of birth and the precise location are not in it. `count` is '
            'every qualifying case; `limit` caps `entries` only.'
        ),
    )
    @action(detail=False, methods=['get'], url_path='attention')
    def attention(self, request):
        """The cases that need a voice — stale, open, as the public card says.

        A separate action rather than another viewset because this IS a
        list of persons: it shares the published-only scoping, the role
        rules and the queryset of the person endpoints. What differs is
        the projection — the public card's, not the advocate's own record.

        The rules live in cases/attention.py.
        """
        entries, count = attention_entries(request, self.get_queryset())
        return Response({'count': count, 'entries': entries})

    @extend_schema(
        request=None,
        responses={
            200: AdoptionStateSerializer,
            204: OpenApiResponse(description='Released (or nobody held it).'),
            403: OpenApiResponse(description='Held by someone else; only the holder or staff may release.'),
            409: OpenApiResponse(description='Held by someone else and still active.'),
        },
        description=(
            'A volunteer\'s claim on a case: "I am responsible for following '
            'this case". GET reads the state, POST adopts (or renews, if '
            'the caller already holds it), DELETE releases. One adopter per '
            'case; an adoption holds for ADOPTION_DAYS from the last '
            'renewal, worked out on read. Volunteer role or higher.'
        ),
    )
    @action(
        detail=True, methods=['get', 'post', 'delete'], url_path='adopt',
        permission_classes=[IsVolunteerRole],
    )
    def adopt(self, request, pk=None):
        """Read, take, renew or release the adoption of this case.

        The rules live in cases/adoption.py.
        """
        person = self.get_object()
        if request.method == 'POST':
            try:
                row = adoption.adopt(person, request.user)
            except adoption.AdoptionConflict as held:
                state = adoption.state_for(held.args[0], request.user)
                return Response(
                    {'detail': 'Someone else is following this case.', **state},
                    status=409,
                )
            return Response(adoption.state_for(row, request.user))
        if request.method == 'DELETE':
            try:
                adoption.release(person, request.user)
            except PermissionError:
                raise PermissionDenied('Only the person following this case, or staff, can let go of it.')
            return Response(status=204)
        row = getattr(person, 'adoption', None)
        return Response(adoption.state_for(row, request.user))


class ReportSearchFilter(SearchFilter):
    """A visitor searches only the text a visitor can read."""

    def filter_queryset(self, request, queryset, view):
        if self.get_search_terms(request) and not can_view_private(request):
            queryset = queryset.filter(free_text_q('person__'))
        return super().filter_queryset(request, queryset, view)


class ReportFilter(filters.FilterSet):
    """Filter for `/api/reports/` used by the global `/reports` page.

    Adds explicit `date_from` / `date_to` lookups on `date_start` (the
    event date, NOT `created_at` — the latter would include back-dated
    imports in the wrong bucket). The `filterset_fields = [...]` shortcut
    only generates exact-match filters; lookup suffixes like
    `date_start__gte` are not auto-generated, so they need to be declared
    here. Query-param names (`date_from` / `date_to`) are cleaner than
    the raw `date_start__gte` / `date_start__lte` lookups and let the
    frontend stay agnostic to the underlying field name.
    """

    date_from = filters.DateFilter(field_name='date_start', lookup_expr='gte')
    date_to = filters.DateFilter(field_name='date_start', lookup_expr='lte')

    # Any other id is refused, so this must only accept cases the requester may see.
    person = filters.ModelChoiceFilter(queryset=visible_persons)

    class Meta:
        model = Report
        fields = ['person', 'source_type', 'is_private']


class SourceFilter(filters.FilterSet):
    report = filters.ModelChoiceFilter(queryset=visible_reports)

    class Meta:
        model = Source
        fields = ['report', 'source_type', 'is_private']


class MediaFilter(filters.FilterSet):
    person = filters.ModelChoiceFilter(queryset=visible_persons)
    report = filters.ModelChoiceFilter(queryset=visible_reports)

    class Meta:
        model = Media
        # Dict form so `report` exposes BOTH `?report=<id>` and
        # `?report__isnull=true|false` (standalone vs report-bound media,
        # used by the "Standalone media" section on /persons/<id>/).
        fields = {
            'person': ['exact'],
            'report': ['exact', 'isnull'],
            'media_type': ['exact'],
            'visibility': ['exact'],
        }


class ReportViewSet(CaseModelViewSet):
    """Report CRUD.

    Read access: anyone (anonymous included) can list + retrieve reports
    on **published** persons where `is_private=False`. The default
    `IsAuthenticatedOrReadOnly` already enforces write authentication.

    Write access (create / update / destroy):
        - Must be authenticated (`IsAuthenticatedOrReadOnly`).
        - Must be a Volunteer, Advocate, or staff (`IsVolunteer`).
        - For update / destroy on an existing row, must additionally be
          the report's author OR staff OR in the Advocate group.

    Filtering: `?search=` runs `SearchFilter` over `narrative` +
    `source_attribution`. `?source_type=`, `?person=`, `?is_private=`
    run `DjangoFilterBackend` via `ReportFilter`. `?date_from=` /
    `?date_to=` are added by `ReportFilter` for the global reports
    list page.

    Every change writes an `AuditLog` row with the actor and the changed fields.
    """

    audit_target = 'report'

    serializer_class = ReportSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly, IsVolunteer]
    filterset_class = ReportFilter
    filter_backends = [DjangoFilterBackend, ReportSearchFilter, OrderingFilter]
    search_fields = ['narrative', 'source_attribution']
    ordering_fields = ['date_start', 'created_at']
    throttle_scopes = {
        'create': 'submit_report',
        'update': 'mutation',
        'partial_update': 'mutation',
        'destroy': 'mutation',
    }

    def get_queryset(self):
        # media_files + sources reverse-FKs are iterated by their
        # nested serializers (ReportSerializer.media_files / .sources)
        # — without prefetch_related this is N+1 over every report in
        # the list. select_related('person') covers the FK lookup in
        # ReportSerializer's Person field; `created_by` is rendered by
        # the same serializer (read-only but still in the response) so
        # we add it to the same JOIN.
        return (
            visible_reports(self.request)
            .select_related('person', 'created_by')
            .prefetch_related(
                media_prefetch(self.request),
                Prefetch('sources', queryset=visible_sources(self.request)),
            )
        )

    # --- Authorship gate -------------------------------------------------

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        if self.is_private_row(instance):
            self._audit(AuditLog.Action.VIEWED, instance, 'private')
        return Response(self.get_serializer(instance).data)

    def is_private_row(self, instance):
        return report_is_internal(instance)

    def _user_can_modify(self, instance: Report) -> bool:
        """Staff and Advocates any report, a volunteer only their own."""
        return (request_is_advocate(self.request)
                or instance.created_by_id == self.request.user.id)

    # --- Write hooks -----------------------------------------------------

    def perform_create(self, serializer):
        instance = serializer.save(created_by=self.request.user)
        # A report by the case's adopter renews the adoption.
        adoption.renew_for_report(instance)
        self._audit(AuditLog.Action.EDITED, instance, 'created')

    def perform_update(self, serializer):
        # Authorship gate (must run BEFORE save() so the failure doesn't
        # partially apply).
        if not self._user_can_modify(serializer.instance):
            raise PermissionDenied(
                'Only the report author, an advocate, or staff can edit this report.'
            )
        # Capture the field-level delta so the audit row tells us what
        # actually changed, not just that something did.
        fields = [f.name for f in Report._meta.concrete_fields if f.name in serializer.fields]
        before = {f: getattr(serializer.instance, f) for f in fields}
        instance = serializer.save()
        after = {f: getattr(instance, f) for f in fields}
        self._audit(AuditLog.Action.EDITED, instance, audit.changed_fields(before, after))

    def perform_destroy(self, instance):
        # Authorship gate (DRF invokes perform_destroy with the already-
        # fetched instance, so we have access to it before the delete).
        if not self._user_can_modify(instance):
            raise PermissionDenied(
                'Only the report author, an advocate, or staff can delete this report.'
            )
        self._audit(AuditLog.Action.DELETED, instance, audit.contents_of_report(instance))
        instance.delete()

    # --- Section M (internal) update endpoint (audit H-5) --------------
    #
    # Section M fields (risk_level, risk_concerns, risk_concerns_other,
    # internal_notes) are the operator-only risk + internal-notes
    # columns. They were previously writable by any authenticated user
    # via the volunteer ReportSerializer even though the read side
    # stripped them for non-Advocates (asymmetric gate).
    #
    # This dedicated endpoint moves the write side to a route that is
    # explicitly gated to IsAdvocate (staff or Advocate group). The
    # volunteer ReportSerializer now has those fields in
    # read_only_fields so a volunteer PATCH silently drops them — the
    # same pattern used for `is_published`.
    @action(
        detail=True, methods=['patch', 'put'],
        permission_classes=[IsAdvocate],
        serializer_class=ReportInternalWriteSerializer,
        url_path='internal',
    )
    @transaction.atomic
    def internal_update(self, request, pk=None):
        """PATCH/PUT Section M fields. Staff or Advocate group only.

        Body: any subset of {risk_level, risk_concerns,
        risk_concerns_other, internal_notes}. Returns the updated row
        via the full ReportSerializer (the same read shape an
        Advocate sees from /api/reports/<id>/).
        """
        self.lock_row()
        instance = self.get_object()
        serializer = ReportInternalWriteSerializer(
            instance, data=request.data, partial=True,
            context={'request': request},
        )
        serializer.is_valid(raise_exception=True)
        fields = ReportInternalWriteSerializer.Meta.fields
        before = {f: getattr(instance, f) for f in fields}
        updated = serializer.save()
        after = {f: getattr(updated, f) for f in fields}
        self._audit(AuditLog.Action.EDITED, updated, audit.changed_fields(before, after))

        # Return the full report shape so the caller sees the Section
        # M fields they just wrote.
        return Response(ReportSerializer(updated, context={'request': request}).data)


class SourceViewSet(CaseModelViewSet):
    """Standalone CRUD for Report sources.

    Most sources are created via the nested `ReportSerializer.sources`
    slot during a Report POST. This viewset exists for (a) listing
    sources across reports, (b) adding a source to an existing report,
    and (c) editing/deleting an individual source row.

    Permission: same as Report — authenticated + Volunteer. Modifying
    an existing source requires being the source's report author,
    Advocate, or staff (mirrors Report authorship gate). Reads on
    private sources are gated the same way Report reads are.
    """

    audit_target = 'source'
    serializer_class = SourceSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly, IsVolunteer]
    filterset_class = SourceFilter
    ordering_fields = ['date_start', 'created_at']

    def get_queryset(self):
        return visible_sources(self.request).select_related(
            'report', 'report__person')

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        if self.is_private_row(instance):
            self._audit(AuditLog.Action.VIEWED, instance, 'private')
        return Response(self.get_serializer(instance).data)

    def is_private_row(self, instance):
        return instance.is_private or report_is_internal(instance.report)

    def _user_can_modify_source(self, report) -> bool:
        """A source belongs to whoever wrote its report."""
        return (request_is_advocate(self.request)
                or report.created_by_id == self.request.user.id)

    def perform_create(self, serializer):
        # Audit H-4: authorship/role gate, matching perform_update and
        # perform_destroy. Without this, a volunteer could POST
        # {report: <any_report_id>, ...} and attach a Source to any
        # report on the platform — a quiet privacy leak we caught when
        # reviewing the role surface. The helper is the same one
        # perform_update and perform_destroy use.
        report = serializer.validated_data.get('report')
        if report is None:
            # SourceSerializer declares `report` as required, so a
            # missing value here means a programmatic caller or a
            # future serializer regression. Fail loudly with 400
            # rather than creating an orphan row.
            raise ValidationError({'report': 'This field is required.'})
        if not self._user_can_modify_source(report):
            raise PermissionDenied(
                'Only the report author, an advocate, or staff '
                'can attach a source to this report.'
            )
        instance = serializer.save()
        self._audit(AuditLog.Action.EDITED, instance, 'created')

    def perform_update(self, serializer):
        if not self._user_can_modify_source(serializer.instance.report):
            raise PermissionDenied(
                'Only the report author, an advocate, or staff can edit this source.'
            )
        instance = serializer.save()
        self._audit(AuditLog.Action.EDITED, instance, 'updated')

    def perform_destroy(self, instance):
        if not self._user_can_modify_source(instance.report):
            raise PermissionDenied(
                'Only the report author, an advocate, or staff can delete this source.'
            )
        report_id = instance.report_id
        self._audit(AuditLog.Action.DELETED, instance, f'report_id={report_id}')
        instance.delete()


class MediaPagination(PageNumberPagination):
    """Pagination for the per-person media gallery.

    The global `PAGE_SIZE` is 10 (settings.py), which the person
    detail page inherited: it asked for `/api/media/?person=<id>`
    with no size hint and rendered whatever page 1 held, so a case
    with 37 links showed "Media (10)" and the other 27 were only
    reachable by guessing page numbers.

    `page_size_query_param` lets the gallery ask for a big page in
    one round trip; `max_page_size` stays as the server-side guard
    so an unscoped `/api/media/` sweep can't be turned into an
    unbounded query. Same shape and same reasoning as
    AuditLogPagination — per-viewset override rather than raising
    the global default, because the catalog list views are sized
    for a fold.
    """

    page_size = 50
    page_size_query_param = 'page_size'
    max_page_size = 500


class MediaViewSet(CaseModelViewSet):
    """Media CRUD.

    Reads are gated by visibility (see visibility.py): the public, signed
    in or not, sees only public; volunteers see public+restricted;
    advocates and staff see everything.

    Permission: `IsAuthenticatedOrReadOnly` — public media remains
    browsable without login (a person detail page with a public photo
    should work for anonymous viewers). Sensitive media is gated separately
    inside `perform_create` / `perform_update`: only advocates and staff
    can put a row in the `sensitive` tier. This blocks a volunteer from
    accidentally (or otherwise) marking evidence as sensitive, which
    would hide it from other volunteers mid-investigation.
    """

    audit_target = 'media'
    serializer_class = MediaSerializer
    # Per-viewset pagination so the person detail gallery can ask for
    # a page big enough to hold a whole case's media. See
    # MediaPagination above.
    pagination_class = MediaPagination
    filterset_class = MediaFilter
    ordering_fields = ['created_at']
    # Tightened to IsVolunteer to match PersonViewSet / ReportViewSet /
    # FamilyRelationshipViewSet. The previous IsAuthenticatedOrReadOnly
    # gate let any logged-in user (even an authenticated outsider with
    # no group) upload/edit/delete media. The sensitive-tier gate inside
    # perform_create / perform_update still applies on top of this.
    permission_classes = [permissions.IsAuthenticatedOrReadOnly, IsVolunteer]
    throttle_scopes = {
        'create': 'media_upload',
        'update': 'mutation',
        'partial_update': 'mutation',
        'destroy': 'mutation',
    }

    def get_queryset(self):
        # select_related the three FKs that MediaSerializer renders as
        # nested objects (person, report, uploaded_by) so a list view
        # doesn't trigger one query per row per FK.
        return visible_media(self.request).select_related(
            'person', 'report__person')

    def lock_row(self):
        # The case first, then the item: the order `cases.files` uses.
        media = self.get_object()
        lock_case_of(media)
        super().lock_row()

    def is_private_row(self, instance):
        return instance.visibility == Media.Visibility.SENSITIVE

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        if self.is_private_row(instance):
            self._audit(AuditLog.Action.VIEWED, instance, 'sensitive')
        return Response(self.get_serializer(instance).data)

    @extend_schema(exclude=True)
    @action(detail=True, methods=['get'], permission_classes=[IsAdvocate])
    def original(self, request, pk=None):
        """The untouched upload behind a cleaned public copy."""
        media = self.get_object()
        self._audit(AuditLog.Action.DOWNLOADED, media, 'original file')
        return send_original(media_storage_router(), media.original_file, media.original_name)

    def _check_sensitive_upload(self, serializer):
        # When updating, the field may be omitted (partial PATCH) — fall
        # back to the existing value so we don't reject a PATCH that
        # doesn't touch visibility at all.
        visibility = serializer.validated_data.get(
            'visibility',
            getattr(serializer.instance, 'visibility', None),
        )
        if visibility == Media.Visibility.SENSITIVE and not request_is_advocate(self.request):
            raise PermissionDenied(
                'Only advocates can upload or mark media as sensitive.'
            )

    def perform_create(self, serializer):
        self._check_sensitive_upload(serializer)
        instance = serializer.save(uploaded_by=self.request.user)
        # Audit-log the create (audit H-2). Co-located with the save
        # so a DB failure on either side surfaces as a 500.
        self._audit(AuditLog.Action.EDITED, instance, 'created')

    def perform_update(self, serializer):
        self._check_sensitive_upload(serializer)
        # Don't overwrite uploaded_by on edit.
        instance = serializer.save()
        # Audit-log the update (audit H-2).
        self._audit(AuditLog.Action.EDITED, instance, 'updated')

    def perform_destroy(self, instance):
        if not (request_is_advocate(self.request)
                or instance.uploaded_by_id == self.request.user.id):
            raise PermissionDenied('Only the uploader, an advocate, or staff can delete this item.')
        details = (
            f'visibility={instance.visibility}; '
            f'person_id={instance.person_id}; '
            f'report_id={instance.report_id}; files={stored_names(instance)}'
        )
        self._audit(AuditLog.Action.DELETED, instance, details)
        instance.delete()


class CaseCategoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = CaseCategory.objects.all()
    serializer_class = CaseCategorySerializer
    permission_classes = [permissions.AllowAny]


class FamilyRelationshipFilter(filters.FilterSet):
    """Filter for /api/relationships/.

    `relationship_type` is a plain equality filter; `person=X` matches
    rows where X is on either side (the model has both `person_a` and
    `person_b` FKs, so a default equality on either would silently
    miss the other side).
    """

    person = filters.NumberFilter(method='filter_person')

    def filter_person(self, queryset, name, value):
        return queryset.filter(Q(person_a_id=value) | Q(person_b_id=value))

    class Meta:
        model = FamilyRelationship
        fields = ['relationship_type']


class FamilyRelationshipViewSet(CaseModelViewSet):
    """Family-relationship CRUD.

    Reading: the public sees links between two public cases that show their
    full names. The team sees everything.

    Writing: Volunteer or higher. Deleting: Advocate or staff.
    Every change writes an `AuditLog` row.
    """

    audit_target = 'relationship'
    serializer_class = FamilyRelationshipSerializer
    filterset_class = FamilyRelationshipFilter
    ordering_fields = ['id']
    permission_classes = [permissions.IsAuthenticatedOrReadOnly, IsVolunteer]

    def get_queryset(self):
        return (
            visible_relationships(self.request)
            .select_related('person_a', 'person_b')
            .order_by('id')
        )

    def _save(self, serializer):
        """Two people linking the same pair at once wait for each other here,
        and the second one is checked against the first one's link."""
        people = [serializer.validated_data.get(side) or getattr(serializer.instance, side)
                  for side in ('person_a', 'person_b')]
        list(Person.objects.select_for_update(no_key=True)
             .filter(pk__in=[p.pk for p in people]).order_by('pk').values_list('pk'))
        serializer.validate(serializer.validated_data)
        return serializer.save()

    # --- Write hooks -----------------------------------------------------

    def perform_create(self, serializer):
        instance = self._save(serializer)
        self._audit(AuditLog.Action.EDITED, instance, 'created')

    def perform_update(self, serializer):
        fields = ('person_a_id', 'person_b_id', 'relationship_type', 'notes')
        before = {f: getattr(serializer.instance, f) for f in fields}
        instance = self._save(serializer)
        after = {f: getattr(instance, f) for f in fields}
        self._audit(AuditLog.Action.EDITED, instance, audit.changed_fields(before, after))

    def perform_destroy(self, instance):
        if not request_is_advocate(self.request):
            raise PermissionDenied('Only an advocate or staff can delete a family link.')
        details = (
            f'person_a_id={instance.person_a_id}; '
            f'person_b_id={instance.person_b_id}; '
            f'relationship_type={instance.relationship_type}'
        )
        self._audit(AuditLog.Action.DELETED, instance, details)
        instance.delete()


# --- Protected files --------------------------------------------------------
# Everything outside the public folder. nginx sends /media/ to Django, so this
# view decides about every byte.


def _send(storage, name, filename):
    try:
        return FileResponse(storage.open(name), filename=filename)
    except (FileNotFoundError, PermissionError):  # see files.HIDDEN
        logger.warning('Cannot open %s. Run repair_data.', name)
        return HttpResponseNotFound('This file cannot be opened at the moment.')


def send_original(storage, name, filename=None):
    if not name:
        return Response({'detail': 'There is no separate original.'}, status=404)
    response = _send(storage, name, filename or posixpath.basename(name))
    if response.status_code == 200:
        response.as_attachment = True
        response.set_headers(response.file_to_stream)
    return response


class MediaDownloadView(View):
    """``/media/<stored name>`` for signed-in people who may see the row.

    Any name without a row is a 404. Old ``/media/profiles/`` links are sent
    to the public folder, where portraits live now.
    """

    http_method_names = ['get', 'head', 'options']

    def get(self, request, path):
        name = posixpath.normpath(path)
        if name.startswith('profiles/'):
            return HttpResponsePermanentRedirect(f'{settings.PUBLIC_MEDIA_URL}{name}')
        if not request.user.is_authenticated:
            return HttpResponse('Authentication required.', status=401)
        if not name.startswith((PROTECTED_PREFIX, SENSITIVE_PREFIX)):
            return HttpResponseNotFound('Not found.')

        # Old imports can have two rows for one file. One visible row is enough.
        rows = Media.objects.filter(file=name)
        media = visible_media(request).filter(pk__in=rows.values('pk')).first()
        if media:
            if media.visibility == Media.Visibility.SENSITIVE:
                audit.record(request, AuditLog.Action.VIEWED, 'media', media.pk,
                             'sensitive file download')
            return _send(media.file.storage, name,
                         media.original_name or posixpath.basename(name))
        person = Person.objects.filter(profile_image=name).first()
        if person and can_view_private(request):
            return _send(person.profile_image.storage, name, posixpath.basename(name))
        if person or rows.exists():
            return HttpResponseForbidden('You do not have permission to view this media.')
        return HttpResponseNotFound('Not found.')


# --- Audit log ---------------------------------------------------------------


class AuditLogFilter(filters.FilterSet):
    """Custom filter set for AuditLog.

    django-filter's default exact-match filters cover `user__username`,
    `action`, and `target_type`. We add range filters on `timestamp`
    so the frontend can show "last 24h / last week / custom range"
    without dropping down to raw datetime strings.
    """

    timestamp_after = filters.IsoDateTimeFilter(
        field_name='timestamp', lookup_expr='gte',
    )
    timestamp_before = filters.IsoDateTimeFilter(
        field_name='timestamp', lookup_expr='lte',
    )

    class Meta:
        model = AuditLog
        fields = ['user__username', 'action', 'target_type']


class AuditLogPagination(PageNumberPagination):
    """Pagination tuned for the audit-log review page.

    Default page size is 25 (vs the global default of 10) so a reviewer
    scanning the last few weeks of activity sees a meaningful slice on
    page 1. `page_size_query_param='page_size'` lets the frontend ask
    for larger slices via `?page_size=N` (capped at `max_page_size=500`)
    so a single page can hold a week of activity at a glance without
    the user clicking "Next" 28 times.

    Why not just raise the global default? PersonViewSet and the rest
    of the API are sized for card-style list views where 10-25 rows
    fits a fold. The audit-log page is the only place that needs
    bigger pages, so the override stays scoped to this viewset.
    """

    page_size = 25
    page_size_query_param = 'page_size'
    max_page_size = 500


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only API for AuditLog rows.

    Permission: `IsAdminUser` (DRF built-in). Anonymous → 401,
    authenticated non-staff → 403, staff → 200. No write endpoints:
    audit rows are write-once by design (every row is created by an
    `_audit()` helper inside the originating viewset's perform_*
    method).

    Filters (via django-filter, all optional):
      ?user__username=...        exact match
      ?action=viewed|edited|...   exact match
      ?target_type=person|...    exact match
      ?timestamp_after=ISO       >= timestamp
      ?timestamp_before=ISO      <= timestamp
      ?search=...                text search over details, ip_address,
                                 user__username (DRF SearchFilter)
      ?ordering=timestamp        default is -timestamp
      ?page=N                    default page size 25
      ?page_size=N               override (capped at 500)
    """

    queryset = AuditLog.objects.select_related('user').order_by('-timestamp')
    serializer_class = AuditLogSerializer
    permission_classes = [permissions.IsAdminUser]
    filterset_class = AuditLogFilter
    pagination_class = AuditLogPagination
    search_fields = ['details', 'ip_address', 'user__username']
    ordering_fields = ['timestamp']
    ordering = ['-timestamp']  # default
    # Audit-log list/retrieve is staff-only but still PII-adjacent
    # (the `details` column echoes case narratives, IPs, and user
    # activity). 120/min is 2/sec — well above a human reviewer's
    # pace; blocks scrapers that sweep the entire log.
    throttle_classes = WITH_ACTION_LIMITS
    throttle_scopes = {
        'list': 'audit_log',
        'retrieve': 'audit_log',
    }

    def paginate_queryset(self, queryset):
        page = super().paginate_queryset(queryset)
        return page and audit.add_target_labels(self.request, page)

    def get_object(self):
        return audit.add_target_labels(self.request, [super().get_object()])[0]

    @extend_schema(
        description=(
            'Staff-only audit log. Paginated, filterable by user/action/'
            'target_type/timestamp range. Every CRUD op on a sensitive '
            'viewset writes a row here via the `_audit()` helper.'
        ),
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)


def logout_done(request):
    """GET /logout/done/: the page after signing out, with a link back."""
    back = request.GET.get('next', '')
    if not url_has_allowed_host_and_scheme(
            back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        back = '/'
    return render(request, 'account/logged_out.html', {'next': back})
