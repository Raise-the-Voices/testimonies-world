"""
Null-aware ordering for the persons catalog.

DRF's ``OrderingFilter`` maps ``?ordering=field`` straight onto
``queryset.order_by(field)``. That is correct for non-nullable
columns but wrong for ``last_known_date``:

* On PostgreSQL ``NULL`` sorts **first** when the direction is DESC
  (and last when ASC).
* On SQLite ``NULL`` sorts **first** when the direction is ASC (and
  last when DESC).

So ``?ordering=-last_known_date`` would open with the cases whose
last-known date was never recorded on PostgreSQL — the exact opposite
of what an advocate asking for "most recently disappeared first"
expects — while the same query on SQLite (the test runner's engine)
would behave the other way round. The two backends disagreeing on a
user-visible sort is the bug this filter removes.

This filter keeps DRF's allow-list validation (``ordering_fields`` on
the viewset) and its default-ordering behaviour, and rewrites only the
terms that name a nullable column into an explicit ``NULLS LAST``
expression.

It also appends a total-order tiebreak to those sorts. ``last_known_date``
is entered at month precision (``YYYY-MM`` on the form) and stored on the
1st of the month, so a page of results routinely contains several rows
with an identical date. Without a tiebreak, ``LIMIT``/``OFFSET`` paging
over a non-deterministic order can repeat or skip rows as the user moves
between pages.
"""

from __future__ import annotations

from django.db.models import F
from rest_framework.filters import OrderingFilter

from .visibility import can_view_private


class PersonOrderingFilter(OrderingFilter):
    """``OrderingFilter`` that sorts NULL dates last and breaks ties.

    Everything else — the ``?ordering=`` parameter name, the
    allow-list check against the viewset's ``ordering_fields``, the
    comma-separated multi-term syntax, and the fallback to the
    viewset's default ``ordering`` — is inherited unchanged.
    """

    #: Columns whose NULLs must sort last in BOTH directions.
    NULLS_LAST_FIELDS = frozenset({'last_known_date'})

    #: Secondary keys appended to a nullable-column sort so the order is
    #: total. Newest-submitted first inside a tie group, then the
    #: primary key, which is unique — so two rows can never compare
    #: equal and the page boundaries stay stable.
    TIEBREAKS = ('-created_at', 'id')

    def get_ordering(self, request, queryset, view):
        params = request.query_params.get(self.ordering_param)
        if params:
            fields = [param.strip() for param in params.split(',')]
            ordering = self.remove_invalid_fields(queryset, fields, view, request)
            if ordering:
                if not can_view_private(request):
                    ordering = [self._as_public(term) for term in ordering]
                return self._expand(ordering)

        # Without a valid ?ordering=, a search keeps its best match first.
        if (request.query_params.get('search') or '').strip():
            return None
        return self.get_default_ordering(view)

    @staticmethod
    def _as_public(term):
        """Sort by what a visitor sees, so the order gives nothing away.
        The columns come from `publication.public_sort_columns`."""
        name = term.lstrip('-')
        if name in ('name', 'country'):
            return term.replace(name, f'public_{name}')
        return term

    def _expand(self, terms):
        """Rewrite nullable-column terms; append the tiebreak once."""
        expanded: list = []
        needs_tiebreak = False
        for term in terms:
            descending = term.startswith('-')
            name = term[1:] if descending else term
            if name not in self.NULLS_LAST_FIELDS:
                expanded.append(term)
                continue
            column = F(name)
            expanded.append(
                column.desc(nulls_last=True) if descending else column.asc(nulls_last=True)
            )
            needs_tiebreak = True
        if needs_tiebreak:
            expanded.extend(self.TIEBREAKS)
        return expanded
