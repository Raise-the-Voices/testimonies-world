from urllib.parse import urljoin

from django.conf import settings
from django.db import transaction
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import (
    AuditLog, CaseCategory, CaseEvent, CaseUpdate,
    FamilyRelationship, Media, Person, Report, Source,
)
from .sanitizers import sanitize_text, sanitize_url
from .visibility import can_view_private, media_tiers

# Fields that are always excluded from public API responses
PRIVATE_PERSON_FIELDS = ['medical_notes', 'precise_location']
PRIVATE_REPORT_FIELDS = ['reporter_name', 'reporter_contact', 'precise_location']

# Section M — internal risk / security fields. Stripped from every
# response unless the requester is in the Advocate group or is_staff.
# `internal_notes` is the most sensitive of these and warrants the
# strongest gate; `risk_*` are gated identically for simplicity
# (one gate, one audit trail).
INTERNAL_REPORT_FIELDS = [
    'risk_level', 'risk_concerns', 'risk_concerns_other',
    'internal_notes',
]

# Relationship-type display labels, keyed by the stored slug. Derived
# from the model's TextChoices so a new type shows up here without a
# second edit.
RELATIONSHIP_TYPE_LABELS = dict(FamilyRelationship.RelationType.choices)

# The types whose meaning reverses when the row is read from the other
# side. `relationship_type` describes person_b relative to person_a,
# so from person_b's perspective person_a is the inverse. Undirected
# types (sibling, spouse, other) read the same from both sides.
INVERSE_RELATIONSHIP_TYPE = {
    'parent': 'child',
    'child': 'parent',
}


def father_name(person) -> str | None:
    """The name of the person's father, or None.

    `FamilyRelationship.relationship_type` describes person_b relative
    to person_a, so the parent has to be read from the correct side:
    a 'parent' row where the subject is person_a, or a 'child' row
    where the subject is person_b.

    The relation only says "parent" — it is not gendered — so the
    related Person's gender decides whether that parent is the father
    or the mother. Anything that is not male answers None: naming a
    mother "Father" would put a wrong name on a line about a real
    person.

    Both relationship sides are prefetched by the viewset
    (`relationships_as_a__person_b` and `relationships_as_b__person_a`),
    so this costs no extra queries.

    Used by the case-file payload (`get_father_name` below) and by the
    publication-facing card export (`cases/card/serializers.py`), so
    both read the same record the same way.
    """
    candidates = []
    for relation in person.relationships_as_a.all():
        if relation.relationship_type == 'parent':
            candidates.append(relation.person_b)
    for relation in person.relationships_as_b.all():
        if relation.relationship_type == 'child':
            candidates.append(relation.person_a)
    for parent in candidates:
        if parent.gender == Person.Gender.MALE:
            name = (parent.name or '').strip()
            return name or None
    return None


def _can_view_internal(request) -> bool:
    """True if `request.user` may see Section M (internal) fields.

    Permission table:
      - Anonymous:           no
      - Authenticated, no role: no
      - Volunteer group:    no (volunteers handle cases; they shouldn't
                            see the same risk metadata that exposes
                            source identity in a retaliation scenario)
      - Advocate group:     yes
      - is_staff (Admin):   yes

    The mirror check lives in the frontend (`canViewInternal(user)`);
    the backend must agree or a savvy volunteer could pull internal
    data with curl.

    The role check is memoized on the request object for the lifetime
    of the request. Without this cache, `to_representation` running
    per Report would issue a fresh `user.groups.filter(...).exists()`
    query per row — busting the /api/reports/ query-count budget
    (test_report_list_under_10_queries was 15 queries without the
    cache, 8 with it). The cache key uses `_tw_internal_view`
    rather than `_can_view_internal` to avoid shadowing the function
    name on the request.
    """
    cached = getattr(request, '_tw_internal_view', None)
    if cached is not None:
        return cached
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        result = False
    elif user.is_staff:
        result = True
    else:
        # `user.groups.filter(...).exists()` is uncached; for a list
        # of 10 reports serialized by the same volunteer, this would
        # otherwise be 10 SQL round-trips.
        result = user.groups.filter(name='Advocate').exists()
    request._tw_internal_view = result
    return result


class SanitizingModelSerializerMixin:
    """Strips all HTML from declared text fields and validates URL
    fields on input. Use alongside `serializers.ModelSerializer`.

    Class attributes:
      text_fields — list of field names whose values are plain text.
      url_fields  — list of field names whose values are URLs.

    Both lists apply on every `validate()` call. The sanitization
    runs BEFORE `serializer.save()` so the database never sees raw
    HTML — the only XSS-safe path is "value was sanitized before
    write". On PATCH, only the fields present in `attrs` are
    sanitized, so omitted fields keep their existing value.

    Why not bleach on output too: a defense-in-depth re-strip on
    `to_representation` would be cheaper to add later than to bolt
    on now, and the in-place sanitization at the input boundary
    is sufficient as long as every write path goes through a
    serializer (i.e. no raw `Model.objects.create(...)` calls in
    the viewsets). The audit log on Person/Report/Media/Casework/
    Contact is written via the originating serializer's path, so
    direct-DB writes aren't a known gap.
    """

    # Silence drf-spectacular: it would otherwise pick up the
    # class docstring and inject it as the description for every
    # serializer that uses this mixin (since the mixin appears
    # in the serializer's MRO). The description is more useful
    # per-serializer (set in each Meta), so we hide the mixin's
    # own doc from the schema generator.
    __doc__ = None

    text_fields: list = []
    url_fields: list = []

    def validate(self, attrs):
        attrs = super().validate(attrs)
        for f in self.text_fields:
            if f in attrs and isinstance(attrs[f], str):
                attrs[f] = sanitize_text(attrs[f])
        for f in self.url_fields:
            if f in attrs and attrs[f]:
                attrs[f] = sanitize_url(attrs[f])
        return attrs


def _absolute_media_url(relative_url: str, request=None) -> str:
    """Resolve a Django FileField .url (which is host-relative, e.g.
    '/media/profiles/foo.jpg') to a fully-qualified absolute URL.

    Order of preference:
      1. settings.SITE_URL — the *public* URL the user sees in their
         browser bar, including any base-path prefix (/testimonies
         on the demo + production deploy). Built first so the result
         is independent of the SCRIPT_NAME asymmetry between the
         frontend (which sets it via PUBLIC_BASE_PATH) and the backend
         (which intentionally runs at root behind nginx — see
         scripts/nginx/rtv-cases and docker/nginx.conf). An operator
         who sets SCRIPT_NAME=/testimonies on the backend in an
         attempt to "match" the frontend will trip the bug this
         prefers SITE_URL to avoid: build_absolute_uri() doesn't add
         SCRIPT_NAME, so generated URLs would point at
         https://host/media/... and break under nginx's
         location /media/ matching on the prefixed path.
      2. request.build_absolute_uri() — falls back when SITE_URL is
         unset (e.g. local dev that never touched the env var).
         Correct behind a correctly-configured nginx proxy (Host and
         X-Forwarded-Host both forwarded), and the only path that
         produces the right scheme on a same-origin deploy.
      3. Raise. A relative URL silently rendered into a page is a
         foot-gun: it works on the page's host but breaks the moment
         the same JSON is consumed from a different origin (an admin
         tool, a CDN, a third-party embed). Failing loud is safer.
    """
    if not relative_url:
        return relative_url
    site_url = getattr(settings, 'SITE_URL', '') or ''
    if site_url:
        # urljoin treats the second arg as relative-to-base when the
        # first arg lacks a scheme; with the trailing-slash guard on
        # SITE_URL this composes '/media/...' onto 'https://host/' as
        # expected. This works for both site-root deploys (SITE_URL
        # = 'https://cases.raisethevoices.org') and sub-path deploys
        # (SITE_URL = 'https://cases.raisethevoices.org/testimonies').
        base = site_url if site_url.endswith('/') else site_url + '/'
        return urljoin(base, relative_url.lstrip('/'))
    if request is not None:
        return request.build_absolute_uri(relative_url)
    raise RuntimeError(
        '_absolute_media_url: no request and no SITE_URL configured — '
        'cannot produce an absolute URL for '
        f'{relative_url!r}. Set SITE_URL in the environment.'
    )


class CaseCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = CaseCategory
        fields = '__all__'


class _VisibleMediaListSerializer(serializers.ListSerializer):
    """Drops media tiers the requester may not see.

    The viewsets already prefetch only visible rows. This covers nested
    media rendered without that prefetch, such as the response to a PATCH.
    """

    def to_representation(self, data):
        tiers = media_tiers(self.context.get('request'))
        rows = data.all() if hasattr(data, 'all') else data
        return super().to_representation(
            [media for media in rows if media.visibility in tiers])


class MediaSerializer(SanitizingModelSerializerMixin, serializers.ModelSerializer):
    # Defense in depth: media descriptions can be rendered in case
    # galleries and search result rows.
    text_fields = ['description']

    class Meta:
        model = Media
        fields = '__all__'
        list_serializer_class = _VisibleMediaListSerializer
        read_only_fields = ['uploaded_by', 'created_at']


class SourceSerializer(SanitizingModelSerializerMixin, serializers.ModelSerializer):
    """A single source attached to a Report.

    Writable via nested create on `ReportSerializer.sources` (so the
    volunteer can submit a report + N sources in one POST), and also
    exposed standalone at `/sources/`. Field shape mirrors the primary
    Report source_* fields so the volunteer form doesn't need to teach
    two vocabularies.
    """

    # Source narrative is free-text that may end up rendered in case
    # pages or exports; sanitize like Report's narrative.
    text_fields = ['narrative', 'source_attribution']

    # `report` is writable so the standalone /sources/ endpoint
    # actually works for staff/Advocate (was read-only in the prior
    # version, which made the endpoint unusable AND matched the
    # audit's H-4 concern by side effect — a volunteer couldn't
    # bind a foreign report, but no one could bind anything). The
    # queryset is filtered per-request below so a volunteer can only
    # point at reports they authored.
    report = serializers.PrimaryKeyRelatedField(queryset=Report.objects.none())

    class Meta:
        model = Source
        fields = [
            'id', 'report', 'source_type', 'source_attribution',
            'date_start', 'narrative', 'is_private', 'created_at',
        ]
        read_only_fields = ['id', 'created_at']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Audit H-4: the report field's queryset is filtered per-request
        # to what the user is allowed to attach sources to. Staff /
        # Advocate group may attach to any report. Volunteers may
        # attach only to reports they authored. A volunteer POSTing
        # {report: <foreign>} gets 400 with "invalid pk" — clearer
        # than a 403 + leaked existence.
        request = self.context.get('request')
        if request and request.user.is_authenticated:
            user = request.user
            qs = Report.objects.all()
            if not (user.is_staff or user.groups.filter(name='Advocate').exists()):
                qs = qs.filter(created_by=user)
            self.fields['report'].queryset = qs


class _NestedSourceSerializer(SourceSerializer):
    """SourceSerializer variant used only inside ReportSerializer.sources.

    The parent ReportSerializer.create() auto-binds `report` to each
    row inside the same transaction (see ReportSerializer.create). The
    client cannot know the report id at submission time, so the nested
    payload omits the FK. Making `report` required here would 400 every
    nested submit even though the parent is going to set it anyway.

    Standalone POST /api/sources/ still uses the strict SourceSerializer
    where `report` remains required.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['report'].required = False


class ReportSerializer(SanitizingModelSerializerMixin, serializers.ModelSerializer):
    # `narrative` is the canonical human-rights testimony; `reporter_*`
    # and `precise_location` are private. All are free-text and could
    # be rendered in a future HTML view, so all are sanitized.
    # Documentation-form additions (Sections C-J, L-M) introduced many
    # new TextFields — every one is included below so volunteer /
    # advocate free-form input is HTML-stripped before save.
    text_fields = [
        # Legacy free-text fields
        'narrative', 'suspected_reason', 'official_reason',
        'reporter_contact', 'source_attribution', 'reporter_name',
        # Section C / F / G / I / J
        'detention_information',
        'source_verification_notes',
        'current_legal_status',
        # Abduction / taking-into-custody event block
        'abductors',
        'place_of_abduction',
        # Section L / M
        'verification_reason',
        'unverified_information_remaining',
        'internal_notes',
    ]
    media_files = MediaSerializer(many=True, read_only=True)
    # Writable nested: volunteers can submit N sources alongside the
    # report in one POST. Standalone /sources/ endpoint also works for
    # adding more sources later. Atomic — see `create()` below.
    # Uses _NestedSourceSerializer (not SourceSerializer) because the
    # parent auto-binds `report` in create() — see the subclass docstring.
    sources = _NestedSourceSerializer(many=True, required=False)

    class Meta:
        model = Report
        fields = '__all__'
        # Audit H-5: Section M (risk_level, risk_concerns,
        # risk_concerns_other, internal_notes) is moved to a dedicated
        # admin-only endpoint (ReportViewSet.internal_update, gated to
        # IsAdvocate). On the volunteer-facing serializer these fields
        # are read-only — silently dropped on PATCH. Staff and
        # Advocate group members use the dedicated endpoint instead.
        read_only_fields = [
            'created_by', 'created_at', 'updated_at',
            'risk_level', 'risk_concerns', 'risk_concerns_other',
            'internal_notes',
        ]

    def create(self, validated_data):
        # Writable `sources` requires an explicit `.create()` — DRF's
        # default ModelSerializer.create() refuses nested writes
        # (asserts). Pop sources, save the Report, then create each
        # Source with the FK auto-set. Wrapped in a transaction so a
        # DB failure on either side rolls back — either every source
        # lands or none do, matching the contract the submit form
        # relies on.
        sources_data = validated_data.pop('sources', [])
        with transaction.atomic():
            report = super().create(validated_data)
            for source_data in sources_data:
                Source.objects.create(report=report, **source_data)
        return report

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')

        # Strip private fields unless the viewer is on the team. A signed-in
        # account with no role counts as public (see visibility.py).
        if not can_view_private(request):
            for field in PRIVATE_REPORT_FIELDS:
                data.pop(field, None)

        # Documentation-form gate: Section M (internal risk /
        # security) is stripped unless the requester is Advocate or
        # staff. Internal_notes in particular could expose the
        # identity of a confidential source.
        if not _can_view_internal(request):
            for field in INTERNAL_REPORT_FIELDS:
                data.pop(field, None)

        return data


class ReportInternalWriteSerializer(SanitizingModelSerializerMixin, serializers.ModelSerializer):
    """Dedicated write serializer for the Section M (risk + internal
    notes) fields. Used by ReportViewSet.internal_update — a
    separate endpoint gated to IsAdvocate (staff or Advocate group).

    Audit H-5: these fields were previously writable by any
    authenticated user via the volunteer ReportSerializer, even though
    the read side already stripped them for non-Advocates. Asymmetric
    gate. The new endpoint makes the rule symmetric and audit-clear:

      volunteer:     /api/reports/<id>/  PATCH  →  403 (Section M not writable)
      staff/advocate: /api/reports/<id>/internal/  PATCH  →  allowed

    Same model, same fields. Only Section M (risk_level,
    risk_concerns, risk_concerns_other, internal_notes) is writable
    here; the volunteer-facing fields are still in
    read_only_fields so this serializer is a strict superset of
    what the volunteer serializer accepts.
    """
    text_fields = ['internal_notes']

    class Meta:
        model = Report
        fields = [
            'risk_level', 'risk_concerns', 'risk_concerns_other',
            'internal_notes',
        ]
        read_only_fields = []


class PersonListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for list views."""
    categories = CaseCategorySerializer(many=True, read_only=True)
    # report_count is computed from the `reports` prefetch rather
    # than via .annotate() in the viewset. The annotate pattern
    # (annotate(report_count=Count('reports'))) adds a GROUP BY to
    # the main SELECT that breaks prefetch_related's batching for
    # the other prefetches — they degrade to per-row queries. With
    # this SerializerMethodField + the existing `reports` prefetch,
    # the count is O(1) per row using prefetched data.
    report_count = serializers.SerializerMethodField()
    # days_since_last_report: the model @property calls
    # `self.reports.order_by('-date_start').first()` per access —
    # one query per row. Compute it here from the prefetched
    # `reports` cache instead.
    days_since_last_report = serializers.SerializerMethodField()
    profile_image_url = serializers.SerializerMethodField()

    class Meta:
        model = Person
        exclude = ['medical_notes', 'precise_location']
        read_only_fields = ['created_by', 'created_at', 'updated_at']

    @extend_schema_field(serializers.URLField(allow_null=True))
    def get_profile_image_url(self, obj):
        if obj.profile_image:
            return _absolute_media_url(obj.profile_image.url, self.context.get('request'))
        # Iterate the prefetched `media_files` cache; a queryset
        # .filter() on a related manager would invalidate the cache
        # and trigger a per-row query.
        for media in obj.media_files.all():
            if (media.media_type == 'photo'
                    and media.visibility == 'public'
                    and media.url):
                return _absolute_media_url(media.url, self.context.get('request'))
        return None

    @extend_schema_field(serializers.IntegerField())
    def get_report_count(self, obj):
        # Computed from the prefetched `reports` cache; no query.
        # len() on a prefetched related manager is O(1) in Python
        # over the already-loaded rows.
        return len(obj.reports.all())

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_days_since_last_report(self, obj):
        # Find the latest report in the prefetched cache. The
        # model @property of the same name does
        # `self.reports.order_by('-date_start').first()` — that's a
        # per-row query. Iterating the prefetched manager is
        # O(reports-per-person) in Python over already-loaded rows.
        from django.utils import timezone
        latest_date = None
        for r in obj.reports.all():
            if r.date_start and (latest_date is None or r.date_start > latest_date):
                latest_date = r.date_start
        if latest_date is None:
            return None
        return (timezone.now().date() - latest_date).days


class PersonDetailSerializer(serializers.ModelSerializer):
    """Full serializer with reports and media for detail views."""
    categories = CaseCategorySerializer(many=True, read_only=True)
    reports = serializers.SerializerMethodField()
    media_files = MediaSerializer(many=True, read_only=True)
    days_since_last_report = serializers.IntegerField(read_only=True)
    family = serializers.SerializerMethodField()
    father_name = serializers.SerializerMethodField()
    profile_image_url = serializers.SerializerMethodField()
    # Auto-captured history of edits to the status-ish fields on Person
    # (current_status, medical_status, current_status_date,
    # current_status_source, current_status_verification). Each
    # CaseEvent row with event_kind='status_change' is one diff
    # captured by PersonViewSet.perform_update. The prefetched
    # `timeline_events` reverse-FK is filtered in Python — the
    # underlying queryset is index-scanned (models.py:1063), so the
    # filtering is free. Anonymous viewers see this too — status
    # history is public timeline info.
    status_history = serializers.SerializerMethodField()

    class Meta:
        model = Person
        fields = '__all__'
        read_only_fields = ['created_by', 'created_at', 'updated_at']

    @extend_schema_field(serializers.URLField(allow_null=True))
    def get_profile_image_url(self, obj):
        if obj.profile_image:
            return _absolute_media_url(obj.profile_image.url, self.context.get('request'))
        # See PersonListSerializer.get_profile_image_url — iterate
        # the prefetched cache instead of issuing a new query.
        for media in obj.media_files.all():
            if (media.media_type == 'photo'
                    and media.visibility == 'public'
                    and media.url):
                return _absolute_media_url(media.url, self.context.get('request'))
        return None

    @extend_schema_field(ReportSerializer(many=True))
    def get_reports(self, obj):
        # Filter in Python: .filter() would discard the prefetched rows
        # together with their (visibility-limited) media and sources.
        reports = obj.reports.all()
        if not can_view_private(self.context.get('request')):
            reports = [r for r in reports if not r.is_private]
        return ReportSerializer(reports, many=True, context=self.context).data

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_days_since_last_report(self, obj):
        # Same logic as PersonListSerializer.get_days_since_last_report
        # — derive from the prefetched `reports` cache rather than
        # the model @property (which would issue a per-row query).
        from django.utils import timezone
        latest_date = None
        for r in obj.reports.all():
            if r.date_start and (latest_date is None or r.date_start > latest_date):
                latest_date = r.date_start
        if latest_date is None:
            return None
        return (timezone.now().date() - latest_date).days

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_family(self, obj):
        # The viewset prefetches `relationships_as_a__person_b` and
        # `relationships_as_b__person_a` — the related Persons are
        # already JOINed in. Chaining `.select_related('person_b')`
        # onto `obj.relationships_as_a` builds a new queryset that
        # bypasses the prefetched cache and re-queries per row. Just
        # iterate the prefetched managers directly.
        #
        # Direction: `relationship_type` is stored from person_a's
        # perspective — person_b is that type relative to person_a
        # (see FamilyRelationshipSerializer's docstring: "parent /
        # child allow either direction (direction carries meaning)").
        # So reading the row from person_b's side yields the INVERSE
        # type: a child's row reports their parent as 'Parent', and
        # the same row read from the parent's side reports the child
        # as 'Child', not 'Parent'.
        #
        # No gender. The card used to read a relative's gender from
        # here to label the row "Father" — but the card is built from
        # the masked card payload now (see cases/card/serializers.py),
        # which resolves the father server-side. Publishing the gender
        # of every relative on a public case file bought nothing and
        # disclosed a fact about someone who had not consented to it.
        result = []
        for rel in obj.relationships_as_a.all():
            result.append({
                'person_id': rel.person_b.id,
                'person_name': rel.person_b.name,
                'relationship': RELATIONSHIP_TYPE_LABELS.get(
                    rel.relationship_type, rel.relationship_type,
                ),
                'relationship_type': rel.relationship_type,
            })
        for rel in obj.relationships_as_b.all():
            # Seen from obj (person_b), person_a's relation to obj is
            # the inverse of obj's relation to person_a.
            rel_type = INVERSE_RELATIONSHIP_TYPE.get(
                rel.relationship_type, rel.relationship_type,
            )
            result.append({
                'person_id': rel.person_a.id,
                'person_name': rel.person_a.name,
                'relationship': RELATIONSHIP_TYPE_LABELS.get(rel_type, rel_type),
                'relationship_type': rel_type,
            })
        return result

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_father_name(self, obj):
        # The father's name, resolved from the relationship rows — the
        # same resolution the card export uses. The family list itself
        # carries no gender (see get_family), so this is the only way
        # a client can tell a father from a mother without guessing.
        #
        # It adds no disclosure: the father's name is already in the
        # `family` rows of this same payload.
        return father_name(obj)

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_status_history(self, obj):
        # Iterates the prefetched `timeline_events` cache — the
        # viewset prefetches `timeline_events` in get_queryset
        # (views.py), so this is one index scan + Python filter, no
        # per-row query. Anonymous viewers see the same shape; we
        # intentionally don't gate this behind auth — status history
        # is part of the public timeline, not PII.
        #
        # Schema hint: `CaseEventSerializer` (serializers.py:581)
        # lives below this class, so we can't reference it directly
        # in the @extend_schema_field decorator. The generic ListField
        # hint mirrors the pattern used by `get_family` above.
        events = [
            e for e in obj.timeline_events.all()
            if e.event_kind == CaseEvent.EventKind.STATUS_CHANGE
        ]
        return CaseEventSerializer(events, many=True, context=self.context).data

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')
        if not can_view_private(request):
            for field in PRIVATE_PERSON_FIELDS:
                data.pop(field, None)
        return data


class PersonWriteSerializer(SanitizingModelSerializerMixin, serializers.ModelSerializer):
    """Serializer for creating/updating persons."""
    # Defense in depth: sanitizes every free-text identity +
    # narrative + location field plus `authoritative_url` (URL
    # validator, http(s) only). The identity fields (`name`,
    # `aliases`, `legal_name`) are first-class PII and the most
    # likely XSS pivot if a future template renders them with
    # `|safe` or `mark_safe` — sanitizing at the input boundary
    # keeps the DB clean regardless of the render path.
    text_fields = [
        'name', 'legal_name', 'aliases', 'country', 'ethnicity',
        'rough_location', 'precise_location', 'medical_notes',
        'summary_narrative', 'authoritative_source',
        'public_reference',
        # Section K — the free-text list of items withheld from
        # publication. It is read back on the person record and it
        # decides what the case card may show, so it is stored as
        # plain text like every other documentation-form field.
        'information_restricted_from_publication',
    ]
    url_fields = ['authoritative_url']

    category_ids = serializers.PrimaryKeyRelatedField(
        queryset=CaseCategory.objects.all(),
        many=True, required=False, source='categories'
    )

    # Declared explicitly rather than left to the model default, for two
    # reasons. The column is UNIQUE, so a duplicate has to come back as a
    # 400 with a message the volunteer can act on — not a raw
    # IntegrityError from the DB. And a blank reference has to be stored
    # as NULL, not '': an empty string is a value as far as the unique
    # index is concerned, so every unreferenced case would collide with
    # every other one. `validate_public_reference` handles both.
    public_reference = serializers.CharField(
        max_length=32,
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text=(
            'Human-readable public case reference, e.g. "ED-2026-0042". '
            'Blank means the case has no citable reference yet.'
        ),
    )

    class Meta:
        model = Person
        exclude = ['categories']
        read_only_fields = ['created_by', 'created_at', 'updated_at']

    def validate_public_reference(self, value):
        """Normalize a blank reference to NULL and reject duplicates.

        The lookup mirrors the DB constraint exactly (exact match, not
        case-insensitive), so what passes here is what the unique index
        will accept — no false "already taken" on a value the database
        would have let through, and no surprise rejection on one it
        would not.
        """
        if value is None:
            return None
        # Sanitize here rather than relying only on the mixin's
        # `validate()`: that runs a moment later, so the duplicate check
        # would otherwise compare a different string than the one that
        # gets stored.
        value = sanitize_text(value)
        if not value:
            # Blank means "no citable reference yet" — the unique index
            # allows many NULLs, but only one ''.
            return None
        duplicates = Person.objects.filter(public_reference=value)
        if self.instance is not None:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise serializers.ValidationError(
                'A case with this public reference already exists.'
            )
        return value

    def validate(self, attrs):
        # Run the sanitizer first so text/url fields are still
        # cleaned on the way through. `super().validate()` is the
        # SanitizingModelSerializerMixin hook, which in turn calls
        # serializers.ModelSerializer.validate().
        attrs = super().validate(attrs)

        # Loud-fail on unknown fields. DRF's ModelSerializer silently
        # drops keys it doesn't recognize — that's been the source of
        # real bugs on this endpoint (a frontend that sent `sources`
        # or `media_files` got a 201 that ignored them, then the
        # missing-data failed downstream on /reports/ or /media/ with
        # a confusing 4xx/5xx). Compare the raw input against the
        # declared fields so an extra key never reaches
        # `serializer.save()` undetected.
        allowed_fields = set(self.fields.keys())
        unknown = [
            k for k in (self.initial_data or {})
            if k not in allowed_fields
        ]
        if unknown:
            raise serializers.ValidationError({
                'non_field_errors': [
                    f"Unknown field '{k}' on /persons/ payload. "
                    f'Remove it, or use the matching endpoint '
                    f'(/reports/ for sources, /media/ for media files).'
                    for k in unknown
                ],
            })
        return attrs


class FamilyRelationshipSerializer(SanitizingModelSerializerMixin, serializers.ModelSerializer):
    """Family-relationship CRUD payload.

    Read shape: full row plus denormalised `person_a_name` /
    `person_b_name` so the frontend can render the list without
    resolving FK IDs separately.

    Write shape: accepts `person_a` and `person_b` as FK IDs (DRF
    `PrimaryKeyRelatedField` is the default for `IntegerField`-with-FK
    in `ModelSerializer`).

    Validation (see `validate`):
        - `person_a != person_b` — no self-link.
        - One row per ordered `(person_a, person_b)` pair, regardless
          of type — the model already enforces this via
          `UniqueConstraint(fields=['person_a','person_b'])` but we drop
          DRF's auto-validator (see `get_unique_together_validators`)
          so the volunteer sees a friendlier message.
        - For undirected types (`sibling`, `spouse`, `other`), the
          reverse-ordered pair is also rejected. `parent` / `child`
          allow either direction (direction carries meaning).
    """
    # NOTE: long docstring above is intentional — describes the
    # validation rules for the volunteer / advocate audience.
    # Sanitizing notes via SanitizingModelSerializerMixin (text_fields
    # below) is defense-in-depth; the field is rarely user-supplied
    # with markup, but we sanitize anyway for parity with other
    # text fields.
    text_fields = ['notes']

    person_a_name = serializers.CharField(source='person_a.name', read_only=True)
    person_b_name = serializers.CharField(source='person_b.name', read_only=True)

    class Meta:
        model = FamilyRelationship
        fields = [
            'id', 'person_a', 'person_b',
            'person_a_name', 'person_b_name',
            'relationship_type', 'notes',
        ]

    def get_unique_together_validators(self):
        # DRF's default UniqueTogetherValidator produces a generic
        # 'non_field_errors: the fields person_a, person_b must make
        # a unique set' that doesn't tell the volunteer what to fix.
        # Our `validate()` below produces a clearer message; suppress
        # the duplicate here so the user only sees ours.
        return []

    def validate(self, data):
        # On PATCH the missing fields fall back to the existing row —
        # otherwise `validate()` would reject an update that only
        # changes `notes`.
        instance = self.instance
        person_a = data.get('person_a', getattr(instance, 'person_a_id', None))
        person_b = data.get('person_b', getattr(instance, 'person_b_id', None))
        rel_type = data.get(
            'relationship_type',
            getattr(instance, 'relationship_type', None),
        )

        if person_a is not None and person_a == person_b:
            raise serializers.ValidationError(
                {'person_b': 'A person cannot be related to themselves.'}
            )

        if person_a and person_b:
            # Reject a second row on the same ordered pair regardless
            # of type. The model's UniqueConstraint already does this,
            # but a friendlier message helps the volunteer fix it.
            dup_qs = FamilyRelationship.objects.filter(
                person_a=person_a, person_b=person_b,
            )
            if instance:
                dup_qs = dup_qs.exclude(pk=instance.pk)
            if dup_qs.exists():
                raise serializers.ValidationError(
                    'A relationship already exists between these two persons.'
                )

            # For undirected types, also reject the reverse pair.
            if rel_type in ('sibling', 'spouse', 'other'):
                rev_qs = FamilyRelationship.objects.filter(
                    person_a=person_b, person_b=person_a,
                )
                if instance:
                    rev_qs = rev_qs.exclude(pk=instance.pk)
                if rev_qs.exists():
                    raise serializers.ValidationError(
                        f'A {rel_type} relationship already exists in the opposite direction.'
                    )

        return data


class AuditLogSerializer(serializers.ModelSerializer):
    """Read-only serializer for the AuditLog API at /api/audit-logs/.

    Used by staff-only via AuditLogViewSet (IsAdminUser). The `user`
    field is rendered as a primary-key integer for predictability
    across the API surface — the frontend resolves the FK to a
    username by joining against the user list it already has, rather
    than us nesting a User object on every audit row (which would
    bloat list payloads and let stale username data leak into the
    audit response after a rename).

    If a user was deleted (SET_NULL) the FK is null — the frontend
    renders '—' for those rows.
    """

    class Meta:
        model = AuditLog
        fields = [
            'id',
            'timestamp',
            'user',
            'action',
            'target_type',
            'target_id',
            'details',
            'ip_address',
        ]
        read_only_fields = fields  # audit rows are write-once, never editable


class CaseEventSerializer(SanitizingModelSerializerMixin, serializers.ModelSerializer):
    """Section E — Timeline event on a case file.

    One row per dated event (detention / transfer / court hearing /
    release / status change / …). Both `event_kind` (structured
    enum) and `description` (free text) are exposed so the timeline
    can render rich chips on incoming records and fall back to text
    on legacy ones.

    The `person` field is the FK to Person; for nested reading
    (e.g. the case-detail page's "Timeline" section) the frontend
    can pass `person` as an ID. The optional `report` soft-link
    is also surfaced as an integer for predictability.
    """

    # Free-text defenses: `description` could be rendered under a
    # timeline heading; `source` is a credit / attribution line.
    text_fields = ['description', 'source']

    # Denormalised actor — exposes the username inline so the timeline
    # UI can render "by <username>" without resolving the FK separately.
    # NULL-safe: legacy rows + system actions show as `null`.
    created_by_username = serializers.CharField(
        source='created_by.username',
        read_only=True,
        allow_null=True,
        default=None,
    )

    class Meta:
        model = CaseEvent
        fields = [
            'id',
            'person',
            'report',
            'event_date',
            'event_kind',
            'description',
            'source',
            'verification',
            'created_at',
            'created_by',
            'created_by_username',
        ]
        read_only_fields = ['created_at', 'created_by', 'created_by_username']


class CaseUpdateSerializer(SanitizingModelSerializerMixin, serializers.ModelSerializer):
    """Section Q — Future Update on an entered case file.

    Distinct from `CaseEvent` (events about the person). This
    records events about the case file itself: new evidence
    arrived, status changed, verification improved.

    `verified_by` is FK-rendered as an integer; the frontend joins
    against the user list to display the name only when staff ask
    for the audit trail.
    """

    text_fields = ['new_information', 'source', 'evidence']

    class Meta:
        model = CaseUpdate
        fields = [
            'id',
            'person',
            'update_date',
            'new_information',
            'source',
            'evidence',
            'verification',
            'status_changes',
            'new_status',
            'website_updated',
            'verified_by',
            'verified_date',
            'created_at',
        ]
        read_only_fields = ['created_at']
