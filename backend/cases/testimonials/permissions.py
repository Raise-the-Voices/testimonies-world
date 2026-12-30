"""Permission classes for the testimonials workflow.

Mapping (mirrors the project role matrix in CLAUDE.md):

  - CanSubmitTestimonial:   any role (volunteer + advocate + admin)
                            can create a draft and submit it for
                            review. A signed-in account without a
                            role cannot: sign-up is open to anyone.
                            Volunteers cannot publish directly.

  - CanReviewTestimonial:   Advocate or is_staff. Required to move a
                            testimonial from `under_review` to
                            `published` or `rejected`.

  - CanPublishTestimonial:  Advocate or is_staff. Required to archive
                            a `published` testimonial.

  - CanViewEncryptedSource: Advocate or is_staff. Required to read
                            the decrypted source identity or
                            precise location via the dedicated
                            endpoints. Frontend mirrors this gate
                            with `canDecrypt(user)`.

These match the existing `cases.IsVolunteer` / `cases.IsAdvocate` /
`is_staff` pattern — extending roles here would be a stop-and-ask
change.
"""

from rest_framework import permissions

from cases.models import Testimonial
from cases.roles import request_is_advocate, request_is_team


class CanSubmitTestimonial(permissions.BasePermission):
    """Allow create + draft edit + submit-to-review.

    Volunteers can write drafts and submit them to the review queue.
    They CANNOT publish directly. Read methods are open via the
    parent `IsAuthenticatedOrReadOnly` chain.
    """

    message = 'You must be a Volunteer (or higher) to submit testimonials.'

    def has_permission(self, request, view) -> bool:
        if request.method in permissions.SAFE_METHODS:
            return True
        # Any state-changing write — drafts, edits, submits.
        return request_is_team(request)


class CanReviewTestimonial(permissions.BasePermission):
    """Approve / reject testimonials — Advocate or Admin only."""

    message = 'Only Advocates or Admins can review testimonials.'

    def has_permission(self, request, view) -> bool:
        if request.method in permissions.SAFE_METHODS:
            return True
        # Object-level check is on the viewset's transition actions;
        # the gate here is for the action route itself.
        return request_is_advocate(request)


class CanPublishTestimonial(permissions.BasePermission):
    """Publish / archive testimonials — Advocate or Admin only."""

    message = 'Only Advocates or Admins can publish testimonials.'

    def has_permission(self, request, view) -> bool:
        if request.method in permissions.SAFE_METHODS:
            return True
        return request_is_advocate(request)


class CanViewEncryptedSource(permissions.BasePermission):
    """Decrypt source identity / precise location.

    This is the only path that can read `source_encrypted` or
    `precise_location_encrypted` plaintext. Gated to Advocate+ on
    the dedicated endpoints; never satisfied for Volunteers even
    when source_visibility != 'hidden' on the row (a volunteer
    reading the public surface should never see who the real
    source was — that's how retaliation risk is contained).
    """

    message = 'Only Advocates or Admins can decrypt source identities.'

    def has_permission(self, request, view) -> bool:
        return request_is_advocate(request)


class CanEditOwnOrReview(permissions.BasePermission):
    """Object-level: edit a testimonial only if you own it (created_by)
    OR you are Advocate+.

    Layered on top of `CanSubmitTestimonial` for `update` and
    `partial_update`. Without this, any authenticated user could PATCH
    any testimonial — including ones they didn't author. The
    chain-of-custody principle is that published rows are not editable
    by their original author, nor is a text a reviewer is reading: what is
    approved must be what was reviewed.

    Note: this class does NOT have `has_permission`. It's only checked
    at object level (DRF calls it after `get_object()` returns the row).
    The view-level gate (any authenticated user) is still
    `CanSubmitTestimonial.has_permission`.
    """

    message = (
        'You can only edit testimonials you authored. '
        'Ask an Advocate to edit other rows.'
    )

    def has_object_permission(self, request, view, obj) -> bool:
        if request.method in permissions.SAFE_METHODS:
            return True
        if request_is_advocate(request):
            return True
        if not request.user.is_authenticated or obj.created_by_id != request.user.id:
            return False
        if obj.status not in (Testimonial.Status.DRAFT, Testimonial.Status.REJECTED):
            self.message = (
                'This testimonial is being reviewed or was already published. '
                'Ask an Advocate to change it.')
            return False
        return True
