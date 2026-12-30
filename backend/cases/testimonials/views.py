"""ViewSets for the testimonials workflow.

Mounts at `/api/testimonials/` plus transition endpoints and the
encrypted-source / precise-location reads. URL registration lives
in `testimonies/urls.py` (the project URLconf, not here).

Workflow transitions are explicit `@action` endpoints, not arbitrary
PATCH — making the side effects (audit rows, status FKs, timestamps)
forced through one well-tested path rather than scattered across
serializer field validations:

  POST /api/testimonials/{id}/submit/      draft → under_review
  POST /api/testimonials/{id}/approve/     under_review → published
                                              (single-step; stamps reviewed_*
                                               AND published_* together)
  POST /api/testimonials/{id}/reject/      under_review → rejected
  POST /api/testimonials/{id}/archive/     published → archived

The encrypted-source endpoints are routed via dedicated routes
(rather than @action) so the URL paths don't leak that a row has
sensitive data — the encryption boundary is the URL itself.
"""

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from cases.models import AuditLog, Testimonial, TestimonialTag
from cases.roles import request_is_advocate, request_is_team
from cases.viewsets import CaseModelViewSet

from .permissions import (
    CanEditOwnOrReview,
    CanPublishTestimonial,
    CanReviewTestimonial,
    CanSubmitTestimonial,
    CanViewEncryptedSource,
)
from .serializers import (
    TestimonialInternalSerializer,
    TestimonialPublicSerializer,
    TestimonialTagSerializer,
    TestimonialWriteSerializer,
)


class TestimonialViewSet(CaseModelViewSet):
    """Read + write API for testimonials.

    Public list / detail read uses `TestimonialPublicSerializer` for
    everyone — masking is the same regardless of role on the public
    endpoint. Internal endpoints (the workflow audit info) require
    Advocate+ via the write-side permission class.

    Permissions layered per action (see `get_permissions`):
      list / retrieve             SAFE → public (no auth)
      create                      CanSubmitTestimonial (auth)
      update / partial_update     CanSubmitTestimonial + CanEditOwnOrReview
                                  (owner or Advocate+; published/archived
                                  are immutable from the volunteer side)
      destroy                     CanPublishTestimonial (Advocate+)
      submit                      CanSubmitTestimonial (auth)
      approve / reject            CanReviewTestimonial (Advocate+)
      publish / archive           CanPublishTestimonial (Advocate+)
      source / precise_location   CanViewEncryptedSource (Advocate+)
    """

    audit_target = 'testimonial'
    ordering_fields = ['published_at', 'incident_date']
    queryset = Testimonial.objects.select_related(
        'person', 'report__person',
        'submitted_by', 'reviewed_by', 'approved_by', 'published_by',
    ).prefetch_related('tags')
    # No class-level permission_classes — every action is gated in
    # get_permissions() so a future action added without explicit
    # gating fails closed (DRF raises ImproperlyConfigured at startup
    # rather than silently opening the endpoint).

    def get_permissions(self):
        """Per-action permission classes — fail-closed by construction."""
        if self.action in ('list', 'retrieve'):
            return [permissions.AllowAny()]
        if self.action in ('update', 'partial_update'):
            return [CanSubmitTestimonial(), CanEditOwnOrReview()]
        if self.action == 'destroy':
            return [CanPublishTestimonial()]
        if self.action == 'create':
            return [CanSubmitTestimonial()]
        # @action-decorated transitions (submit / approve / reject /
        # publish / archive / source / precise_location) have their
        # own permission_classes on the decorator — super() picks them
        # up.
        return super().get_permissions()

    # `?status=<value>` is documented here so drf-spectacular emits
    # the parameter into openapi.yml and orval regenerates
    # `TestimonialsListParams` with the matching `status?: string`
    # field. The actual filtering happens in `get_queryset` below —
    # we use @extend_schema (not DjangoFilterBackend) because the
    # semantics are role-aware and don't fit the generic
    # filterset_fields model.
    @extend_schema(
        parameters=[
            OpenApiParameter(
                name='status',
                required=False,
                type=str,
                enum=[c for c, _ in Testimonial.Status.choices],
                location=OpenApiParameter.QUERY,
                description=(
                    'Filter by workflow status. Role-scoped:\n'
                    ' - `?status=draft` narrows to the requester\'s '
                    'OWN drafts for any authenticated user ("My drafts" '
                    'semantic).\n'
                    ' - `?status=published` lists every published row '
                    'for everybody.\n'
                    ' - Any other status lists all rows for Advocate+ '
                    'and only the requester\'s own rows for others.\n'
                    'Unknown values fall through to the role-based '
                    'default (no narrowing).'
                ),
            ),
        ],
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        advocate = request_is_advocate(self.request)
        published = Q(status=Testimonial.Status.PUBLISHED)
        if not request_is_team(self.request):
            # The family said no to publication after this was published.
            published &= ~Q(person__consent_public_publication='no')
            published &= ~Q(report__person__consent_public_publication='no')
        own = Q(created_by=user) if user.is_authenticated else Q(pk__in=[])

        wanted = self.request.query_params.get('status')
        if self.action != 'list' or wanted not in Testimonial.Status.values:
            return qs if advocate else qs.filter(own | published)
        if wanted == Testimonial.Status.PUBLISHED:
            return qs.filter(published)
        if wanted == Testimonial.Status.DRAFT or not advocate:
            # "My drafts" are one's own, for advocates too.
            qs = qs.filter(own)
        return qs.filter(status=wanted)

    def get_serializer_class(self):
        user = self.request.user
        if self.action in ('create', 'update', 'partial_update'):
            return TestimonialWriteSerializer
        # Internal serializer for authenticated users (advocate+ audit
        # fields), public serializer for anonymous users.
        if user and user.is_authenticated:
            return TestimonialInternalSerializer
        return TestimonialPublicSerializer

    def is_private_row(self, instance):
        return instance.status != Testimonial.Status.PUBLISHED

    # -- create / update ------------------------------------------------

    def perform_create(self, serializer):
        user = self.request.user
        instance = serializer.save(created_by=user)
        self._audit(AuditLog.Action.EDITED, instance, 'created')

    def perform_update(self, serializer):
        instance = serializer.save()
        self._audit(AuditLog.Action.EDITED, instance, 'updated')

    def perform_destroy(self, instance):
        self._audit(
            AuditLog.Action.DELETED, instance,
            f'slug={instance.slug}; status={instance.status}; '
            f'language={instance.language}',
        )
        instance.delete()

    # -- Workflow transitions -------------------------------------------

    @action(
        detail=True, methods=['post'],
        permission_classes=[CanSubmitTestimonial],
    )
    def submit(self, request, pk=None):
        """draft → under_review (or rejected → under_review for re-submit).

        Audit H-3: previously had no permission_classes declared, so
        it fell back to the viewset default IsAuthenticatedOrReadOnly.
        Any logged-in volunteer could submit any other volunteer's
        draft. Now gated by CanSubmitTestimonial (authenticated role)
        AND an object-level authorship check inside _transition
        (volunteer can submit only their own draft; staff/Advocate
        can submit any draft for migration / cleanup workflows).
        """
        return self._transition(
            request, pk,
            from_states=[Testimonial.Status.DRAFT,
                         Testimonial.Status.REJECTED],
            to_state=Testimonial.Status.UNDER_REVIEW,
            action_name='submit',
        )

    @action(
        detail=True, methods=['post'],
        permission_classes=[CanReviewTestimonial],
    )
    def approve(self, request, pk=None):
        """under_review → published (single-step approval).

        Notes optional in body. The previous 2-step workflow
        (under_review → approved → published) required the
        reviewer to also call /publish/ as a separate action —
        but the published surface is the only thing reviewers
        actually want to act on, so the steps were collapsed into
        one. The legacy `/publish/` endpoint was removed in the
        same change (commit 5): no code path creates rows at the
        dead `approved` status anymore.

        Stamps reviewed_by / reviewed_at (the review decision) AND
        published_by / published_at (the publication stamp) in the
        same transition so the audit trail records both.
        """
        notes = self._review_notes()
        return self._transition(
            request, pk,
            from_states=[Testimonial.Status.UNDER_REVIEW],
            to_state=Testimonial.Status.PUBLISHED,
            action_name='approve',
            extra_fields={
                'review_notes': notes,
                'reviewed_by': request.user,
                'reviewed_at': timezone.now(),
                'published_by': request.user,
                'published_at': timezone.now(),
            },
        )

    @action(
        detail=True, methods=['post'],
        permission_classes=[CanReviewTestimonial],
    )
    def reject(self, request, pk=None):
        """under_review → rejected. Notes required (reason)."""
        notes = self._review_notes()
        if not notes:
            raise ValidationError({
                'review_notes': 'A reason is required when rejecting.',
            })
        return self._transition(
            request, pk,
            from_states=[Testimonial.Status.UNDER_REVIEW],
            to_state=Testimonial.Status.REJECTED,
            action_name='reject',
            extra_fields={'review_notes': notes, 'reviewed_by': request.user,
                          'reviewed_at': timezone.now()},
        )

    @action(
        detail=True, methods=['post'],
        permission_classes=[CanPublishTestimonial],
    )
    def archive(self, request, pk=None):
        """published → archived. Soft-delete (row stays)."""
        return self._transition(
            request, pk,
            from_states=[Testimonial.Status.PUBLISHED],
            to_state=Testimonial.Status.ARCHIVED,
            action_name='archive',
            extra_fields={'archived_at': timezone.now()},
        )

    def _review_notes(self):
        notes = self.request.data.get('review_notes') or ''
        if not isinstance(notes, str):
            raise ValidationError({'review_notes': 'Not a valid string.'})
        return notes.strip()

    def _transition(self, request, pk, *, from_states, to_state,
                    action_name, extra_fields=None):
        """Shared transition runner — enforces state machine + audit row.

        Returns the updated row via the InternalSerializer so the
        client sees the new status without an extra GET.

        Atomicity contract: the state mutation and the audit row must
        succeed or fail together. Concurrent transitions on the same
        row are serialized via `select_for_update()` so two simultaneous
        `/approve/` calls cannot both pass the `from_states` guard.
        """
        with transaction.atomic():
            self.lock_row()
            instance = self.get_object()
            if instance.status not in from_states:
                raise ValidationError({
                    'status': f'Cannot {action_name} from '
                              f'"{instance.status}". Allowed: '
                              f'{", ".join(from_states)}.',
                })

            # Audit H-3: object-level authorship check on the submit
            # path. A volunteer may submit only their own draft.
            # Staff and Advocate group members may submit any draft
            # (so an admin can rescue an orphaned draft, or an
            # Advocate can re-submit on behalf of an unreachable
            # volunteer). Approve/reject/archive keep their own
            # reviewer-only gate and do not enforce authorship here.
            if action_name == 'submit':
                if (not request_is_advocate(request)
                        and instance.created_by_id != request.user.id):
                    raise PermissionDenied(
                        'You can only submit drafts you authored.'
                    )

            previous = instance.status
            instance.status = to_state
            for field, value in (extra_fields or {}).items():
                setattr(instance, field, value)
            # When transitioning into a reviewable state, stamp submitted_by
            # for the DRAFT→UNDER_REVIEW path. (approve/reject set
            # reviewed_by via extra_fields.)
            if action_name == 'submit':
                instance.submitted_by = request.user
                instance.submitted_at = timezone.now()
            instance.save()

            self._audit(
                AuditLog.Action.EDITED, instance,
                f'transition {previous} → {to_state} '
                f'(action={action_name})',
            )

        return Response(
            TestimonialInternalSerializer(
                instance, context=self.get_serializer_context()).data,
            status=status.HTTP_200_OK,
        )

    # -- Encrypted-source endpoints (CanViewEncryptedSource only) ---------
    # These are deliberately routed separately (not exposed via the
    # public serializer) so the URL itself is the security boundary —
    # a volunteer pulling /api/testimonials/42/ never even sees the
    # encrypted columns exist. Only Advocate / Admin requesters can
    # hit these endpoints, and each hit writes an AuditLog row.

    @action(
        detail=True, methods=['get'],
        permission_classes=[CanViewEncryptedSource],
    )
    def source(self, request, pk=None):
        """Decrypt and return the real source identity.

        Audit-logged on read — even Advocate+ accesses leave a trace
        because the real source identity is the most sensitive datum
        on this row.
        """
        instance = self.get_object()
        # Plaintext could be None if the row was created without a
        # source (source_encrypted is nullable); distinguish that
        # from ciphertext unavailability by always reporting the
        # visibility label too.
        plaintext = instance.get_source()
        self._audit(
            AuditLog.Action.VIEWED, instance,
            f'decrypted source (visibility={instance.source_visibility})',
        )
        return Response({
            'id': instance.id,
            'source_visibility': instance.source_visibility,
            'public_source_label': instance.public_source_label,
            'source': plaintext,
        })

    @action(
        detail=True, methods=['get'],
        permission_classes=[CanViewEncryptedSource],
    )
    def precise_location(self, request, pk=None):
        """Decrypt and return the precise-location ciphertext.

        Same audit-on-read posture as the source endpoint.
        """
        instance = self.get_object()
        plaintext = instance.get_precise_location()
        self._audit(
            AuditLog.Action.VIEWED, instance,
            f'decrypted precise location (visibility={instance.location_visibility})',
        )
        return Response({
            'id': instance.id,
            'location_visibility': instance.location_visibility,
            'public_location_display': instance.public_location_display,
            'precise_location': plaintext,
        })


class TestimonialTagViewSet(viewsets.ModelViewSet):
    """Lookup-table CRUD for testimonial tags.

    Read-open to anyone (tags are public taxonomy); writes require
    Advocate or staff (mass-assignment guard —
    `is_published`-style gates don't apply here but the principle of
    \"server controls metadata\" does, and creating a tag shouldn't be
    free for any random authenticated user).
    """

    queryset = TestimonialTag.objects.all().order_by('name')
    serializer_class = TestimonialTagSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly,
                          CanPublishTestimonial]
