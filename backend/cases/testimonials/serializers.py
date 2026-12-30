"""Serializers for the testimonials workflow.

Layered per the cases convention:

  TestimonialPublicSerializer     — anonymous / public read shape
  TestimonialInternalSerializer   — Advocate+ audit-friendly read
  TestimonialWriteSerializer      — create / update (Volunteer)
  TestimonialTagSerializer        — lookup table

Source / location ciphertext (`source_encrypted`,
`precise_location_encrypted`) is NEVER serialized in any of these.
Decrypted plaintext only flows through dedicated endpoints behind
`CanViewEncryptedSource` — see views.py.
"""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from cases.models import Testimonial, TestimonialTag
from cases.publication import Publication, report_is_internal
from cases.roles import request_is_advocate
from cases.visibility import can_view_private

# Slug auto-generation: a UUID-prefixed default. Module-level so
# tests can monkeypatch it if they need a deterministic value.
import uuid


class TestimonialTagSerializer(serializers.ModelSerializer):
    class Meta:
        model = TestimonialTag
        fields = ['id', 'name', 'description']


def _mask(data, testimonial):
    """What someone who is neither on the team nor the author may read."""
    public = TestimonialPublicSerializer.Meta.fields
    data = {name: value for name, value in data.items() if name in public}
    if testimonial.source_visibility == Testimonial.SourceVisibility.HIDDEN:
        data['public_source_label'] = ''
    place = testimonial.location_visibility
    if place in (Testimonial.LocationVisibility.HIDDEN,
                 Testimonial.LocationVisibility.PUBLIC_COUNTRY):
        data['region'] = data['public_location_display'] = ''
    if place == Testimonial.LocationVisibility.HIDDEN:
        data['country'] = ''

    # A link to a case that does not show its name would name the witness.
    person, report = testimonial.person, testimonial.report
    if person and not _is_open(person):
        data['linked_person_id'] = data['linked_report_id'] = None
    elif report and (report_is_internal(report) or not _is_open(report.person)):
        data['linked_report_id'] = None
    return data


def _is_open(person):
    case = Publication(person)
    return case.is_public and case.named


class TestimonialPublicSerializer(serializers.ModelSerializer):
    """Public-facing payload — masks source + location by visibility flags.

    Server-side masking is the security boundary.
    The frontend never sees redacted fields in the first place.

    The `source_visible` boolean captures whether *any* source
    descriptor is shown publicly (public_named / public_anonymous).
    Hidden rows surface `null`.
    """

    source_visible = serializers.SerializerMethodField()
    tags = TestimonialTagSerializer(many=True, read_only=True)
    linked_person_id = serializers.IntegerField(
        source='person_id', read_only=True, allow_null=True)
    linked_report_id = serializers.IntegerField(
        source='report_id', read_only=True, allow_null=True)

    class Meta:
        model = Testimonial
        fields = [
            'id',
            'slug',
            'title',
            'language',
            'country',
            'region',
            'public_location_display',
            'incident_date',
            'incident_types',
            'summary',
            'narrative',
            'outcome',
            'verification_level',
            'source_visible',
            'public_source_label',
            'family_protected',
            'contact_protected',
            'status',
            'published_at',
            'tags',
            'translation_group',
            'linked_person_id',
            'linked_report_id',
            'schema_version',
        ]
        read_only_fields = fields  # public reads — never write

    @extend_schema_field(serializers.BooleanField())
    def get_source_visible(self, obj):
        """True iff the public surface shows any source descriptor.

        Hidden means: no name, no anonymous tag, no metadata leak.
        Replaced with `null` because `source_visible: false` is more
        searchable than the string "hidden" — and the latter reads
        like an error to UI consumers.
        """
        return obj.source_visibility != Testimonial.SourceVisibility.HIDDEN

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if can_view_private(request) or (
                user and user.is_authenticated and instance.created_by_id == user.pk):
            return data
        return _mask(data, instance)


class TestimonialInternalSerializer(TestimonialPublicSerializer):
    """Advocate+ read shape — same as public PLUS workflow metadata.

    Does NOT include ciphertext columns. The encrypted columns have
    no business being on a JSON response, even for admins; decrypted
    plaintext flows through the dedicated endpoint only.
    """

    class Meta(TestimonialPublicSerializer.Meta):
        fields = TestimonialPublicSerializer.Meta.fields + [
            'source_visibility',
            'location_visibility',
            'submitted_by',
            'submitted_at',
            'reviewed_by',
            'reviewed_at',
            'review_notes',
            'approved_by',
            'approved_at',
            'archived_at',
            'created_by',
            'created_at',
            'updated_at',
            'is_exported',
        ]
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        author = bool(user and user.is_authenticated and instance.created_by_id == user.pk)
        if not (author or request_is_advocate(request)):
            data.pop('review_notes', None)
        return data


class TestimonialWriteSerializer(serializers.ModelSerializer):
    """Create / update shape for any role (Volunteer can create drafts).

    Server-controlled fields are read-only and silently dropped on
    input:
      - status + all `*_by` + `*_at` workflow fields: only mutated
        via the transition actions, never via direct PATCH.
      - schema_version + is_exported: server-pinned.
      - created_by / created_at / updated_at: server-pinned.
      - source_encrypted + precise_location_encrypted: never
        serialized. Caller uses `set_source` / `set_precise_location`
        accessors (exposed via dedicated action endpoints when
        permission is held).
    """

    class Meta:
        model = Testimonial
        exclude = [
            # Server-controlled (transition actions only):
            'status', 'submitted_by', 'submitted_at',
            'reviewed_by', 'reviewed_at', 'review_notes',
            'approved_by', 'approved_at',
            'published_by', 'published_at', 'archived_at',
            # Server-pinned:
            'schema_version', 'is_exported',
            'created_by', 'created_at', 'updated_at',
            'translation_group',
            # Ciphertext: dedicated accessors only.
            'source_encrypted', 'precise_location_encrypted',
        ]
        extra_kwargs = {
            # Slug is auto-generated by Testimonial.save() when blank;
            # here we just tell DRF not to require it on POST. A
            # frontend PATCH can supply one to override.
            'slug': {'required': False, 'allow_blank': True},
        }

    def validate_source_visibility(self, value):
        # Volunteers may set hidden / public_anonymous but never
        # public_named — a volunteer should not be able to unilaterally
        # publish a source's name. Advocate+ can override.
        request = self.context.get('request')
        if value == Testimonial.SourceVisibility.PUBLIC_NAMED:
            if not request_is_advocate(request):
                raise serializers.ValidationError(
                    'Only Advocates or Admins may mark a source as '
                    'publicly named — use "public_anonymous" or '
                    '"hidden" for the draft.'
                )
        return value

    def create(self, validated_data):
        # Slug is required by the model (unique=True) but tedious for
        # volunteers to invent. Derive from the row's translation_group
        # UUID — already auto-generated per model save — so siblings
        # in different languages keep distinct slugs while a single-
        # language testimonial still gets a stable unique slug.
        # Frontend can still PATCH a custom slug in afterwards.
        validated_data.setdefault(
            'slug',
            f't-{uuid.uuid4().hex[:12]}',
        )
        return super().create(validated_data)
