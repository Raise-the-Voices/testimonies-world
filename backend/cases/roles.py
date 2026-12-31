"""Who has which role. Every permission and visibility check asks here.

Sign-up is open to anyone, so being signed in grants nothing by itself.
"""

TEAM_GROUPS = frozenset({'Volunteer', 'Advocate', 'Admin'})
ADVOCATE_GROUPS = frozenset({'Advocate', 'Admin'})


def _roles(user):
    """(is_team, is_advocate) for a user."""
    if user is None or not user.is_authenticated:
        return False, False
    if user.is_staff:
        return True, True
    groups = set(user.groups.values_list('name', flat=True))
    return bool(groups & TEAM_GROUPS), bool(groups & ADVOCATE_GROUPS)


def _request_roles(request):
    """The same, looked up once per request."""
    if request is None:
        return False, False
    cached = getattr(request, '_tw_roles', None)
    if cached is None:
        cached = request._tw_roles = _roles(getattr(request, 'user', None))
    return cached


def is_team(user) -> bool:
    """A Volunteer, an Advocate or staff."""
    return _roles(user)[0]


def is_advocate(user) -> bool:
    """An Advocate or staff."""
    return _roles(user)[1]


def request_is_team(request) -> bool:
    return _request_roles(request)[0]


def request_is_advocate(request) -> bool:
    return _request_roles(request)[1]


def admin_is_volunteer(user) -> bool:
    """Staff who are only in the Volunteer group, for the Django admin."""
    if user.is_superuser:
        return False
    groups = set(user.groups.values_list('name', flat=True))
    return 'Volunteer' in groups and not groups & ADVOCATE_GROUPS
