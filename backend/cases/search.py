"""Field-weighted search for the persons catalog.

Only identity fields are searched: `name`, `legal_name` and `aliases`. The
country has its own filter. An exact name comes before an alias, an alias
before a part of a name.

A visitor searches only what a visitor can read. A hit on a withheld name
would confirm it, so cases that do not show their full name are left out, and
the legal name is not searched.
"""

from __future__ import annotations

from django.db.models import Case, IntegerField, Q, Value, When
from rest_framework.exceptions import ValidationError
from rest_framework.filters import BaseFilterBackend

from .publication import named_q
from .visibility import can_view_private


class PersonSearchFilter(BaseFilterBackend):
    """`?search=`: best match first, then the catalog's usual order."""

    #: (field, points for the whole value, points for a part of it). Aliases
    #: are a list in one column, so any part of it counts in full.
    FIELD_WEIGHTS = (
        ('name', 100, 25),
        ('legal_name', 80, 20),
        ('aliases', 60, 60),
    )
    PRIVATE_FIELDS = ('legal_name',)

    #: Two, because many full Chinese and Korean names are that short.
    MIN_LENGTH = 2

    def filter_queryset(self, request, queryset, view):
        q = (request.query_params.get('search') or '').strip()
        if '\x00' in q:
            raise ValidationError({'search': 'Null characters are not allowed.'})
        if not q:
            return queryset
        if len(q) < self.MIN_LENGTH:
            return queryset.none()

        weights = self.FIELD_WEIGHTS
        if not can_view_private(request):
            queryset = queryset.filter(named_q())
            weights = [w for w in weights if w[0] not in self.PRIVATE_FIELDS]

        matches = Q()
        score = Value(0)
        for field, whole, part in weights:
            matches |= Q(**{f'{field}__icontains': q})
            score = score + Case(
                When(**{f'{field}__iexact': q}, then=Value(whole)),
                When(**{f'{field}__icontains': q}, then=Value(part)),
                default=Value(0),
                output_field=IntegerField(),
            )
        return (
            queryset.filter(matches)
            .annotate(search_score=score)
            .order_by('-search_score', 'deceased_rank', '-created_at', '-id')
        )
