"""Which rows a request may READ.

Password sign-up is open to anyone, so being signed in grants nothing: an
account without a role reads exactly what an anonymous visitor reads. Every
read path (viewsets, nested serializers, dashboard, file downloads) asks
this module, so the rule lives in one place. Writes are gated separately,
in permissions.py.
"""

from django.db.models import Prefetch, Q

from .models import FamilyRelationship, Media, Person, Report, Source

_TEAM = frozenset({'Volunteer', 'Advocate', 'Admin'})
_ADVOCATES = frozenset({'Advocate', 'Admin'})


def _roles(request):
    """(is_team, is_advocate), worked out once per request."""
    if request is None:
        return False, False
    cached = getattr(request, '_tw_read_roles', None)
    if cached is not None:
        return cached
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        roles = (False, False)
    elif user.is_staff:
        roles = (True, True)
    else:
        groups = set(user.groups.values_list('name', flat=True))
        roles = (bool(groups & _TEAM), bool(groups & _ADVOCATES))
    request._tw_read_roles = roles
    return roles


def can_view_private(request) -> bool:
    """Volunteers, advocates and staff."""
    return _roles(request)[0]


def media_tiers(request) -> frozenset:
    """The Media.visibility values this request may see."""
    is_team, is_advocate = _roles(request)
    tiers = {Media.Visibility.PUBLIC}
    if is_team:
        tiers.add(Media.Visibility.RESTRICTED)
    if is_advocate:
        tiers.add(Media.Visibility.SENSITIVE)
    return frozenset(tiers)


def visible_persons(request):
    qs = Person.objects.all()
    return qs if can_view_private(request) else qs.filter(is_published=True)


def visible_reports(request):
    qs = Report.objects.all()
    if can_view_private(request):
        return qs
    return qs.filter(is_private=False, person__is_published=True)


def visible_sources(request):
    qs = Source.objects.all()
    if can_view_private(request):
        return qs
    return qs.filter(
        is_private=False, report__is_private=False,
        report__person__is_published=True,
    )


def visible_media(request):
    qs = Media.objects.filter(visibility__in=media_tiers(request))
    if can_view_private(request):
        return qs
    # A public file on an unpublished case or a private report is not public.
    return qs.filter(
        Q(person__isnull=True) | Q(person__is_published=True),
        Q(report__isnull=True)
        | Q(report__is_private=False, report__person__is_published=True),
    )


def visible_relationships(request):
    qs = FamilyRelationship.objects.all()
    if can_view_private(request):
        return qs
    return qs.filter(person_a__is_published=True, person_b__is_published=True)


def media_prefetch(request, lookup='media_files'):
    return Prefetch(lookup, queryset=visible_media(request))


def reports_prefetch(request):
    return Prefetch('reports', queryset=visible_reports(request))


def person_detail_prefetches(request):
    """Everything PersonDetailSerializer walks, limited to visible rows."""
    relationships = visible_relationships(request)
    return (
        'categories',
        reports_prefetch(request),
        media_prefetch(request, 'reports__media_files'),
        Prefetch('reports__sources', queryset=visible_sources(request)),
        media_prefetch(request),
        'timeline_events',
        Prefetch('relationships_as_a',
                 queryset=relationships.select_related('person_b')),
        Prefetch('relationships_as_b',
                 queryset=relationships.select_related('person_a')),
    )
