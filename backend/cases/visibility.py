"""Which rows a request may READ.

Password sign-up is open to anyone, so being signed in grants nothing: an
account without a role reads exactly what an anonymous visitor reads. Every
read path (viewsets, nested serializers, dashboard, file downloads) asks
this module, so the rule lives in one place. Writes are gated separately,
in permissions.py.
"""

from django.db.models import Prefetch, Q

from . import publication
from .models import CaseEvent, FamilyRelationship, Media, Person, Report, Source
from .roles import request_is_advocate, request_is_team


def can_view_private(request) -> bool:
    """Volunteers, advocates and staff."""
    return request_is_team(request)


def media_tiers(request) -> frozenset:
    """The Media.visibility values this request may see."""
    tiers = {Media.Visibility.PUBLIC}
    if request_is_team(request):
        tiers.add(Media.Visibility.RESTRICTED)
    if request_is_advocate(request):
        tiers.add(Media.Visibility.SENSITIVE)
    return frozenset(tiers)


def public_persons():
    """Every case the public may open."""
    return Person.objects.filter(publication.public_q())


def visible_persons(request):
    return Person.objects.all() if can_view_private(request) else public_persons()


def person_name(request, person):
    """The name of a case as this request may read it."""
    if can_view_private(request):
        return person.name
    return publication.Publication(person).display_name


def visible_reports(request):
    qs = Report.objects.all()
    if can_view_private(request):
        return qs
    return qs.filter(publication.public_q('person__')).exclude(publication.internal_report_q())


def visible_sources(request):
    qs = Source.objects.all()
    if can_view_private(request):
        return qs
    return qs.filter(
        publication.public_q('report__person__'), publication.free_text_q('report__person__'),
        is_private=False,
    ).exclude(publication.internal_report_q('report__'))


def public_media():
    """Items whose file really is public, not only marked as public."""
    return Media.objects.filter(
        Q(person__isnull=True) | publication.media_q('person__'),
        Q(report__isnull=True) | (
            publication.media_q('report__person__')
            & ~publication.internal_report_q('report__')
        ),
        visibility=Media.Visibility.PUBLIC,
    )


def visible_media(request):
    if can_view_private(request):
        return Media.objects.filter(visibility__in=media_tiers(request))
    return public_media().select_related('person', 'report__person')


def visible_relationships(request):
    qs = FamilyRelationship.objects.all()
    if can_view_private(request):
        return qs
    # A named relative would name the other one too.
    return qs.filter(
        publication.public_q('person_a__'), publication.named_q('person_a__'),
        publication.public_q('person_b__'), publication.named_q('person_b__'),
    )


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
        Prefetch('timeline_events', queryset=CaseEvent.objects.select_related('created_by')),
        Prefetch('relationships_as_a',
                 queryset=relationships.select_related('person_b')),
        Prefetch('relationships_as_b',
                 queryset=relationships.select_related('person_a')),
    )
