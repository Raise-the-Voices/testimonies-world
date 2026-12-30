"""Who may WRITE. The roles themselves are in roles.py.

  Volunteer      enter and edit cases, reports and media
  Advocate       also casework, contacts, family links, sensitive media
  Admin (staff)  everything, including deleting a case

Whether a report belongs to the person editing it is checked in the viewset.
"""

from rest_framework import permissions

from .roles import request_is_advocate, request_is_team


class IsVolunteer(permissions.BasePermission):
    """Writing needs a role. Reading is open; see visibility.py for the rows."""

    message = 'You must be a Volunteer (or higher) to modify reports.'

    def has_permission(self, request, view) -> bool:
        return request.method in permissions.SAFE_METHODS or request_is_team(request)


class IsVolunteerRole(permissions.BasePermission):
    """A role for every method: even reading an adoption names a volunteer."""

    message = 'You must be a Volunteer (or higher) to adopt a case.'

    def has_permission(self, request, view) -> bool:
        return request_is_team(request)


class IsAdvocate(permissions.BasePermission):
    """An Advocate or staff, for every method."""

    message = 'You must be an Advocate to do this.'

    def has_permission(self, request, view) -> bool:
        return request_is_advocate(request)
