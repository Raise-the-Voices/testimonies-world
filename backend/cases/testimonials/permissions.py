"""Permission classes for the testimonials workflow.

Mapping (mirrors the project role matrix in CLAUDE.md):

  - CanSubmitTestimonial:   any role (volunteer + advocate + admin)
                            can create a draft and submit it for
                            review. A signed-in account without a
                            role cannot: sign-up is open to anyone.
                            Volunteers cannot publish directly.

  - CanReviewTestimonial:   Advocate or is_staff. Required to move a
                            testimonial from `under_review` to
                            `approved` or `rejected`.

  - CanPublishTestimonial:  Advocate or is_staff. Required to move
                            a testimonial from `approved` to
                            `published`, or from `published` to
                            `archived`.

  - CanViewEncryptedSource: Advocate or is_staff. Required to read
                            the decrypted source identity or
                            precise location via the dedicated
                            endpoints. Frontend mirrors this gate
                            with `canDecrypt(user)`.

These match the existing `cases.IsVolunteer` / `cases.IsAdvocate` /
`is_staff` pattern — extending roles here would be a stop-and-ask
change per SYSTEM_RULES §12.
"""

from rest_framework import permissions

from cases.permissions import has_volunteer_role


def _is_staff_or_advocate(user) -> bool:
    """Helper: True for admin or Advocate group members.

    Volunteers fall through to False — they can read public
    testimonials but never decrypt source identities or precise
    locations, because decryption exposes the same identity that
    source_visibility='hidden' is meant to protect.
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_staff:
        return True
    return user.groups.filter(name='Advocate').exists()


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
        return has_volunteer_role(request.user)


class CanReviewTestimonial(permissions.BasePermission):
    """Approve / reject testimonials — Advocate or Admin only."""

    message = 'Only Advocates or Admins can review testimonials.'

    def has_permission(self, request, view) -> bool:
        if request.method in permissions.SAFE_METHODS:
            return True
        # Object-level check is on the viewset's transition actions;
        # the gate here is for the action route itself.
        return _is_staff_or_advocate(request.user)


class CanPublishTestimonial(permissions.BasePermission):
    """Publish / archive testimonials — Advocate or Admin only."""

    message = 'Only Advocates or Admins can publish testimonials.'

    def has_permission(self, request, view) -> bool:
        if request.method in permissions.SAFE_METHODS:
            return True
        return _is_staff_or_advocate(request.user)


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
        return _is_staff_or_advocate(request.user)


class CanEditOwnOrReview(permissions.BasePermission):
    """Object-level: edit a testimonial only if you own it (created_by)
    OR you are Advocate+.

    Layered on top of `CanSubmitTestimonial` for `update` and
    `partial_update`. Without this, any authenticated user could PATCH
    any testimonial — including ones they didn't author. The
    chain-of-custody principle is that published rows are not editable
    by their original author (use a workflow transition or contact an
    advocate); for drafts and in-flight rows, the author retains edit
    rights until the row is published.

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
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if _is_staff_or_advocate(user):
            return True
        if obj.created_by_id != user.id:
            return False
        # Local import: avoid circular at module load.
        from cases.models import Testimonial
        if obj.status in (Testimonial.Status.PUBLISHED,
                          Testimonial.Status.ARCHIVED):
            return False
        return True
