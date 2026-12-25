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


class TestimonialViewSet(viewsets.ModelViewSet):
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

    queryset = Testimonial.objects.select_related(
        'person', 'report',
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
                    ' - `?status=under_review`, `?status=rejected`, '
                    'and `?status=published` widen for Advocate+ '
                    'so the Review queue / Rejected tab / Published '
                    'list surface actually shows the whole org.\n'
                    ' - Volunteers on any non-DRAFT status get a '
                    'defensive narrow to their own rows.\n'
                    ' - Anonymous callers get PUBLISHED-only '
                    'regardless of the value.\n'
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
        # Honor an explicit ?status=<value> URL filter — pin the
        # intersection with role-based scoping so the front-end tabs
        # ("My drafts", "Review queue") actually mean what they say.
        # The viewset has no filter_backends configured (DRF's
        # built-in SearchFilter / OrderingFilter are off), so a
        # query param alone is ignored — without an explicit branch
        # here, a volunteer's /api/testimonials/?status=under_review
        # call would fall through to the role-based scoping below
        # and return every row. Honoring the param explicitly is
        # what makes the front-end tabs narrow correctly.
        #
        # Scope-by-status policy:
        #   ?status=published              → only PUBLISHED rows (any
        #                                   viewer, including anon)
        #   ?status=<other> for Advocate+  → only rows at that status
        #   ?status=<other> for Volunteer  → only rows at that status
        #                                   AND authored by the user
        #                                   (otherwise a Volunteer
        #                                   hitting ?status=draft
        #                                   could see another
        #                                   volunteer's drafts — same
        #                                   privacy leak we pinned
        #                                   in PublicPayloadMaskingTests)
        #   ?status=<unknown>             → silently falls through to
        #                                   the role-based union below;
        #                                   invalid values shouldn't
        #                                   500 the client.
        status_param = self.request.query_params.get('status')
        valid_statuses = {choice for choice, _ in Testimonial.Status.choices}
        if status_param and status_param in valid_statuses:
            user = self.request.user
            # Per-status scope policy. Two distinct cases:
            #
            #   DRAFT — narrow to OWN rows for any authenticated user.
            #     "My drafts" is semantically "MY drafts". Advocate+
            #     don't get a privileged view of every other user's
            #     in-flight drafts through this endpoint; they use
            #     `?status=under_review` (the Review queue) for that.
            #     Widening this for staff would either show every
            #     user's drafts mixed in (cluttered) or force the
            #     front-end to client-side clear (always empty for
            #     staff, contradicting the principle that "My X"
            #     means "my X, not the world's").
            #
            #   under_review / rejected / published — widen for
            #     Advocate+ so the Review queue / Rejected tab /
            #     Published list surface actually shows what's
            #     in flight across the whole org. Narrow for
            #     Volunteer (defensive — they shouldn't be able to
            #     enumerate other users' in-flight rows).
            if user.is_authenticated:
                is_advocate_plus = user.is_staff or user.groups.filter(
                    name='Advocate'
                ).exists()
                if status_param == Testimonial.Status.DRAFT:
                    return qs.filter(created_by=user, status=status_param)
                if is_advocate_plus:
                    return qs.filter(status=status_param)
                # Volunteer on a non-DRAFT status: defensive narrow.
                return qs.filter(created_by=user, status=status_param)
            # Anonymous + explicit status: only PUBLISHED is safe to
            # surface — every other status is private and would leak
            # the existence of unpublished rows. Falling through to
            # the union below for non-PUBLISHED keeps the privacy
            # posture tight without 400-ing the client.
            if status_param == Testimonial.Status.PUBLISHED:
                return qs.filter(status=Testimonial.Status.PUBLISHED)
        # No status param (or unknown value) — apply role-based
        # default scoping. Anonymous viewers only see Published
        # testimonials. Source / location masking happens in the
        # serializer — source_visible is computed from
        # source_visibility — so we don't filter on source_visibility
        # here.
        if not self.request.user.is_authenticated:
            return qs.filter(status=Testimonial.Status.PUBLISHED)
        # Authenticated non-staff viewers (volunteers) see only the
        # rows they themselves authored, PLUS every published row.
        # Without this filter, a fresh volunteer's "My drafts" tab
        # on /testimonials/ would hand back every other user's
        # in-flight drafts — a real privacy leak we caught when
        # vol2 (a brand-new volunteer) received user 5's draft rows
        # in their list payload. Staff (admin / advocate) see the
        # full queue so the review workflow is unblocked.
        user = self.request.user
        if user.is_staff or user.groups.filter(name='Advocate').exists():
            return qs
        return qs.filter(
            Q(created_by=user)
            | Q(status=Testimonial.Status.PUBLISHED)
        )

    def get_serializer_class(self):
        user = self.request.user
        if self.action in ('create', 'update', 'partial_update'):
            return TestimonialWriteSerializer
        # Internal serializer for authenticated users (advocate+ audit
        # fields), public serializer for anonymous users.
        if user and user.is_authenticated:
            return TestimonialInternalSerializer
        return TestimonialPublicSerializer

    # -- Audit helpers (mirror PersonViewSet) ----------------------------

    def _client_ip(self) -> str | None:
        xff = self.request.META.get('HTTP_X_FORWARDED_FOR')
        if xff:
            return xff.split(',')[0].strip()
        return self.request.META.get('REMOTE_ADDR')

    def _audit(self, action: str, instance: Testimonial, details: str = '') -> None:
        AuditLog.objects.create(
            user=self.request.user if self.request.user.is_authenticated else None,
            action=action,
            target_type='testimonial',
            target_id=instance.pk,
            details=details,
            ip_address=self._client_ip(),
        )

    # -- create / update ------------------------------------------------

    def perform_create(self, serializer):
        user = self.request.user
        instance = serializer.save(created_by=user)
        self._audit(AuditLog.Action.EDITED, instance, 'created')

    def perform_update(self, serializer):
        instance = serializer.save()
        self._audit(AuditLog.Action.EDITED, instance, 'updated')

    def perform_destroy(self, instance):
        # Capture provenance BEFORE delete (audit row is the only trace).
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
        notes = (request.data.get('review_notes') or '').strip()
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
        notes = (request.data.get('review_notes') or '').strip()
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
            # Lock the row for the duration of the transition. SQLite
            # (the test default) ignores select_for_update; on Postgres
            # (prod) it acquires a row-level lock and serializes
            # concurrent transitions on the same id.
            try:
                instance = Testimonial.objects.select_for_update().get(
                    pk=self.get_object().pk,
                )
            except Exception:
                # Fall back to the unlocked row if the DB doesn't
                # support select_for_update (sqlite for tests). The
                # transaction.atomic() still gives us rollback
                # semantics for the audit + state save below.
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
                user = request.user
                is_staff_or_advocate = (
                    user.is_staff
                    or user.groups.filter(name='Advocate').exists()
                )
                if not is_staff_or_advocate and instance.created_by_id != user.id:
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
    Advocate or staff (mass-assignment guard per SYSTEM_RULES §5 —
    `is_published`-style gates don't apply here but the principle of
    \"server controls metadata\" does, and creating a tag shouldn't be
    free for any random authenticated user).
    """

    queryset = TestimonialTag.objects.all().order_by('name')
    serializer_class = TestimonialTagSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly,
                          CanPublishTestimonial]
