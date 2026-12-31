import copy
import json
from urllib.parse import urljoin

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.reverse import reverse
from rest_framework.utils import html

from . import publication
from .countries import normalize_country
from .files import check_item, check_portrait, media_is_public
from .models import (
    AuditLog, CaseCategory, CaseEvent,
    FamilyRelationship, Media, Person, Report, Source,
)
from .roles import request_is_advocate
from .sanitizers import sanitize_url
from .storage import PROFILE_PREFIX, PUBLIC_PREFIX
from .visibility import can_view_private, media_tiers, person_name

# Section M, internal risk and security notes: Advocates and staff only.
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


def days_since(dates) -> int | None:
    """Days since the latest of these dates; undated entries do not count."""
    latest = max((d for d in dates if d), default=None)
    return max((timezone.now().date() - latest).days, 0) if latest else None


def father_name(person, public=False) -> str | None:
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

    Both sides are prefetched by the viewset. With `public`, a father
    whose own case is not public under his full name is left out.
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
            case = publication.Publication(parent)
            if public and not (case.is_public and case.named):
                return None
            name = (parent.name or '').strip()
            return name or None
    return None


def refuse_loosening(serializer, attrs):
    """Volunteers may record and tighten what a family allows. Showing more
    than before is for Advocates and staff."""
    request = serializer.context.get('request')
    if serializer.instance is None or request is None or request_is_advocate(request):
        return
    fields = publication.loosened_fields(serializer.instance, attrs)
    if fields:
        raise serializers.ValidationError({
            field: 'Only an advocate or an administrator can make this less strict.'
            for field in fields})


class HttpUrlFieldsMixin:
    """Accept http(s) addresses only in the serializer's `url_fields`."""

    # Keeps this text out of the API schema of every subclass.
    __doc__ = None

    url_fields: list = []

    def validate(self, attrs):
        attrs = super().validate(attrs)
        for f in self.url_fields:
            if attrs.get(f):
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


def _stored_url(url, name, request=None):
    """Address of a portrait or original. Only the public folder has a
    /testimonies/ address; protected files are fetched from the site root."""
    if name.startswith(PROFILE_PREFIX) or request is None:
        return _absolute_media_url(url, request)
    return request.build_absolute_uri(url)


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


class MediaSerializer(HttpUrlFieldsMixin, serializers.ModelSerializer):
    url_fields = ['url']
    original_url = serializers.SerializerMethodField(
        help_text='The untouched upload, when `file` is a cleaned copy. '
                  'Advocates and staff only.')

    class Meta:
        model = Media
        exclude = ['original_file']
        list_serializer_class = _VisibleMediaListSerializer
        read_only_fields = ['uploaded_by', 'created_at', 'original_name']

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_original_url(self, obj):
        request = self.context.get('request')
        if not obj.original_file or request is None:
            return None
        return reverse('media-original', args=[obj.pk], request=request)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        stored = self.instance.file if self.instance else None
        if stored and 'file' in attrs:
            raise serializers.ValidationError({
                'file': 'A stored file cannot be replaced or removed. Add a new item instead.',
            })
        visibility = attrs.get(
            'visibility', self.instance.visibility if self.instance else Media.Visibility.RESTRICTED)
        self._refuse_wider_audience(attrs)
        try:
            check_item(self.instance, visibility, attrs.get('file'))
        except DjangoValidationError as error:
            raise serializers.ValidationError(error.message_dict) from error
        return attrs

    # From the widest audience to the narrowest.
    _AUDIENCE = {
        Media.Visibility.PUBLIC: 0,
        Media.Visibility.RESTRICTED: 1,
        Media.Visibility.SENSITIVE: 2,
    }

    def _refuse_wider_audience(self, attrs):
        """Anyone who may edit a file may show it to fewer people. Showing it
        to more is for whoever uploaded it, Advocates and staff. That includes
        moving it to a case or report that shows it, and making it public."""
        request = self.context.get('request')
        row = self.instance
        if row is None or request is None or request_is_advocate(request):
            return
        if row.uploaded_by_id is not None and row.uploaded_by_id == request.user.id:
            return
        after = copy.copy(row)
        for name in ('person', 'report', 'visibility'):
            if name in attrs:
                setattr(after, name, attrs[name])
        wider = self._AUDIENCE.get(after.visibility, 1) < self._AUDIENCE.get(row.visibility, 1)
        if wider or (media_is_public(after) and not media_is_public(row)):
            field = 'visibility' if wider else ('report' if 'report' in attrs else 'person')
            raise serializers.ValidationError({
                field: 'Only the person who uploaded this, an advocate or '
                       'an administrator can show it to more people.'})

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')
        if not can_view_private(request):
            if instance.file and not instance.file.name.startswith(PUBLIC_PREFIX):
                data['file'] = None
            return publication.mask_media(data, instance)
        if not request_is_advocate(request):
            data.pop('original_url')
        return data


class SourceSerializer(serializers.ModelSerializer):
    """A single source attached to a Report.

    Writable via nested create on `ReportSerializer.sources` (so the
    volunteer can submit a report + N sources in one POST), and also
    exposed standalone at `/sources/`. Field shape mirrors the primary
    Report source_* fields so the volunteer form doesn't need to teach
    two vocabularies.
    """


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
            qs = Report.objects.all()
            if not request_is_advocate(request):
                qs = qs.filter(created_by=request.user)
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


class ReportSerializer(serializers.ModelSerializer):
    person_name = serializers.SerializerMethodField()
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

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.instance is not None and 'sources' in attrs:
            raise serializers.ValidationError({
                'sources': 'The sources of a saved report are edited at /api/sources/.',
            })
        refuse_loosening(self, attrs)
        return attrs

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

    @extend_schema_field(serializers.CharField())
    def get_person_name(self, obj):
        return person_name(self.context.get('request'), obj.person)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')

        if not can_view_private(request):
            return publication.mask_report(data, instance)
        if not request_is_advocate(request):
            for field in INTERNAL_REPORT_FIELDS:
                data.pop(field, None)
        return data


class _FirstReportSerializer(ReportSerializer):
    """A report sent together with its new case, so without `person`."""

    class Meta(ReportSerializer.Meta):
        fields = None
        exclude = ['person']

    def get_value(self, dictionary):
        if html.is_html_input(dictionary):
            return dictionary.get(self.field_name) or serializers.empty
        return super().get_value(dictionary)

    def to_internal_value(self, data):
        # A form with a photo can only carry text, so the report is JSON there.
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                raise serializers.ValidationError('Send the report as a JSON object.')
        return super().to_internal_value(data)


class ReportInternalWriteSerializer(serializers.ModelSerializer):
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

    class Meta:
        model = Report
        fields = [
            'risk_level', 'risk_concerns', 'risk_concerns_other',
            'internal_notes',
        ]
        read_only_fields = []


class _PersonReadSerializer(serializers.ModelSerializer):
    """What the list and the detail have in common. Works on prefetched rows."""

    categories = CaseCategorySerializer(many=True, read_only=True)
    days_since_last_report = serializers.SerializerMethodField()
    profile_image_url = serializers.SerializerMethodField()
    withheld = serializers.SerializerMethodField(
        help_text='What the family asked not to publish. Never the value itself.')

    @extend_schema_field(serializers.URLField(allow_null=True))
    def get_profile_image_url(self, obj):
        request = self.context.get('request')
        name = obj.profile_image.name if obj.profile_image else ''
        if not name or not (name.startswith(PROFILE_PREFIX) or can_view_private(request)):
            return None
        return _stored_url(obj.profile_image.url, name, request)

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_days_since_last_report(self, obj):
        return days_since(r.date_start for r in obj.reports.all())

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_withheld(self, obj):
        return publication.Publication(obj).withheld

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if can_view_private(self.context.get('request')):
            return data
        return publication.mask_person(data, instance)


class PersonListSerializer(_PersonReadSerializer):
    """Lightweight serializer for list views."""
    # Counted from the prefetched rows: an annotation would add a GROUP BY.
    report_count = serializers.SerializerMethodField()

    class Meta:
        model = Person
        exclude = ['medical_notes', 'precise_location', 'profile_image_original']
        read_only_fields = ['created_by', 'created_at', 'updated_at']

    @extend_schema_field(serializers.IntegerField())
    def get_report_count(self, obj):
        return len(obj.reports.all())


class PersonDetailSerializer(_PersonReadSerializer):
    """Full serializer with reports and media for detail views."""
    reports = serializers.SerializerMethodField()
    media_files = MediaSerializer(many=True, read_only=True)
    family = serializers.SerializerMethodField()
    father_name = serializers.SerializerMethodField()
    profile_image_original_url = serializers.SerializerMethodField(
        help_text='The untouched portrait, when the shown one is a cleaned copy. '
                  'Advocates and staff only.')
    # The `status_change` rows written by PersonViewSet.perform_update.
    status_history = serializers.SerializerMethodField()

    class Meta:
        model = Person
        exclude = ['profile_image_original']
        read_only_fields = ['created_by', 'created_at', 'updated_at']

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_profile_image_original_url(self, obj):
        request = self.context.get('request')
        if not obj.profile_image_original or request is None:
            return None
        return reverse('person-photo-original', args=[obj.pk], request=request)

    @extend_schema_field(ReportSerializer(many=True))
    def get_reports(self, obj):
        # The viewset prefetched only the reports this request may see.
        reports = obj.reports.all()
        if not can_view_private(self.context.get('request')):
            reports = [r for r in reports if not publication.report_is_internal(r)]
        return ReportSerializer(reports, many=True, context=self.context).data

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
        return father_name(obj, public=not can_view_private(self.context.get('request')))

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_status_history(self, obj):
        events = [
            e for e in obj.timeline_events.all()
            if e.event_kind == CaseEvent.EventKind.STATUS_CHANGE
        ]
        if can_view_private(self.context.get('request')):
            return CaseEventSerializer(events, many=True, context=self.context).data
        # The public sees that the status changed, not who said so or who typed it.
        events = [e for e in events if not e.description.startswith('current_status_source:')]
        return [
            {key: value for key, value in row.items()
             if key not in ('source', 'created_by', 'created_by_username', 'report')}
            for row in CaseEventSerializer(events, many=True, context=self.context).data
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not request_is_advocate(self.context.get('request')):
            data.pop('profile_image_original_url', None)
        return data


class PersonWriteSerializer(HttpUrlFieldsMixin, serializers.ModelSerializer):
    """Serializer for creating/updating persons."""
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

    report = _FirstReportSerializer(
        write_only=True, required=False,
        help_text='Optional first report, saved together with the case or not at '
                  'all. Same fields as POST /api/reports/ without `person`. In a '
                  'multipart form, send it as one JSON string.')
    report_id = serializers.SerializerMethodField(
        help_text='The id of the report created by this request, or null.')

    class Meta:
        model = Person
        exclude = ['categories', 'profile_image_original']
        read_only_fields = ['created_by', 'created_at', 'updated_at']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # In a form, a missing checkbox normally means "no". Here a missing
        # answer must stay missing, so the default applies as it does for JSON.
        self.fields['is_published'].default_empty_html = serializers.empty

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

    def validate_profile_image(self, value):
        if value:
            check_portrait(value)
        return value

    def validate_country(self, value):
        value = normalize_country(value)
        if not value:
            raise serializers.ValidationError('This field may not be blank.')
        return value

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_report_id(self, obj):
        return getattr(obj, '_first_report_id', None)

    def create(self, validated_data):
        report = validated_data.pop('report', None)
        with transaction.atomic():
            person = super().create(validated_data)
            if report is not None:
                report = self.fields['report'].create(
                    {**report, 'person': person, 'created_by': person.created_by})
                person._first_report_id = report.pk
        return person

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.instance is not None and 'report' in attrs:
            raise serializers.ValidationError({
                'report': 'Add a report to a saved case at /api/reports/.',
            })
        refuse_loosening(self, attrs)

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


class FamilyRelationshipSerializer(serializers.ModelSerializer):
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
        - A row in the opposite direction is rejected as well: it either
          repeats the same fact or contradicts it.
    """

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
        def current(name):
            return data[name] if name in data else getattr(self.instance, name, None)

        person_a, person_b = current('person_a'), current('person_b')
        rel_type = current('relationship_type')
        if person_a and person_a == person_b:
            raise serializers.ValidationError(
                {'person_b': 'A person cannot be related to themselves.'}
            )

        others = FamilyRelationship.objects.all()
        if self.instance:
            others = others.exclude(pk=self.instance.pk)
        if others.filter(person_a=person_a, person_b=person_b).exists():
            raise serializers.ValidationError(
                'A relationship already exists between these two persons.'
            )
        reverse_row = others.filter(person_a=person_b, person_b=person_a).first()
        if reverse_row:
            known = reverse_row.relationship_type
            if INVERSE_RELATIONSHIP_TYPE.get(known, known) == rel_type:
                message = (f'This {rel_type} relationship already exists in the '
                           'opposite direction.')
            else:
                message = (f'This contradicts the existing link between them ({known}, '
                           'recorded in the opposite direction). Edit that one instead.')
            raise serializers.ValidationError(message)
        return data

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not can_view_private(self.context.get('request')):
            del data['notes']
        return data


class AuditLogSerializer(serializers.ModelSerializer):
    """Read-only serializer for the AuditLog API at /api/audit-logs/.

    Staff only. `target_label` is set by `audit.add_target_labels`.
    """

    user_name = serializers.CharField(source='user.username', read_only=True, allow_null=True)
    target_label = serializers.CharField(
        read_only=True, help_text='Name of the person the row is about, or empty.')

    class Meta:
        model = AuditLog
        fields = [
            'id',
            'timestamp',
            'user',
            'user_name',
            'action',
            'target_type',
            'target_id',
            'target_label',
            'details',
            'ip_address',
        ]
        read_only_fields = fields  # audit rows are write-once, never editable


class CaseEventSerializer(serializers.ModelSerializer):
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
