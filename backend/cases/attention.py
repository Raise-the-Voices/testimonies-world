"""
The cases that need a voice — the stale, open cases, as the public card says.

Mounted at GET /api/persons/attention/ via an @action on PersonViewSet in
backend/cases/views.py. It answers {"count": N, "entries": [...]}: every
qualifying case (or the first `?limit=N`, at most 500), most urgent first, and
`count` is the total whatever the limit. It is the list shape of the Case
Information Card: the same projection the public case page publishes, one
entry per case, with how long the case has been without a report.

Why this exists next to /api/persons/watchdog/
  The watchdog endpoint answers with PersonListSerializer — the
  advocate's own record of a person: the full name, the legal name, the
  aliases, the date of birth, the rough location, everything except
  `medical_notes` and `precise_location`. That is what the cases app's own
  staff page needs, and it is more than a dashboard row should carry.

  This endpoint answers with the card's projection instead: the same
  display name, the same disclosed location and the same withheld list
  the public Case Information Card publishes
  (`cases/card/serializers.py`). It follows each case's own public levels:
  a blank `public_identity_level` publishes the full name, as the public
  case page does, and a blank `public_location_level` publishes the
  district and the rough location. An explicit "partial" or "anonymous"
  level, or a restriction on the case, masks what it names. A dashboard
  row and a shared poster then say the same thing about the same case,
  because they are built from the same rules. The advocate's own record,
  the aliases, the date of birth, the medical notes and the precise
  location are never in it.

THE STALENESS RULE
  "N days since last report" counts from the most recent PUBLIC report's
  `date_start` — the date the incident happened, which is what the
  `days_since_last_report` serializer field already uses
  (cases/serializers.py). It is a DateField on purpose: a case that
  has not had news for 90 days is 90 days stale whether or not somebody
  wrote it down this morning.

  This is a different fact from the one the activity feed carries. The
  feed is dated by when a row was WRITTEN (created_at / published_at) and
  answers "what happened today"; this endpoint answers "how long has
  this case gone quiet". Mixing the two would make a report written
  today about a 90-day-old incident look both brand new and 90 days
  stale at the same time.

ADOPTION
  Each entry also says who is following the case, from CaseAdoption
  (`cases/adoption.py`): `adopted_by_me`, `adopter_name` and
  `adoption_expires_on` (the last one only to the adopter). Nothing else
  about the adoption or the adopter is in the entry. The adopter's name
  goes only to a signed-in Volunteer (or higher), and never on a case
  that withholds anything: a case with a non-empty `withheld` list shows
  no adopter. `?adopted=1` lists only the caller's own active adoptions.

PRIVATE REPORTS DO NOT COUNT
  A private report is hidden from the public case page, so it must not
  keep a case looking fresh to a dashboard either — otherwise the
  staleness a volunteer sees would be driven by a report they cannot
  read. The count is over public reports only, the same set the public
  case page counts.
"""

from datetime import timedelta

from django.db.models import F, Max, Q
from django.utils import timezone
from rest_framework import serializers

from . import adoption
from .card.serializers import public_location
from .models import Person
from .publication import Publication, internal_report_q, public_q, report_is_internal
from .serializers import days_since
from .statuses import ENDED_STATUSES
from .visibility import can_view_private

# How long a case may go without a report before it is shown as stale,
# and before it is shown as seriously stale. These are the two words the
# card shows; they are written down here, once, so the number and the
# word can never drift apart.
STALE_AFTER_DAYS = 30
SERIOUS_AFTER_DAYS = 90

# The most entries one answer carries.
MAX_LIMIT = 500

SEVERITY_OK = 'ok'
SEVERITY_WARN = 'warn'
SEVERITY_SERIOUS = 'serious'


def severity_for(days):
    """How stale a case is, in words.

    `days` is the number of days since its last public report. A case
    with no report at all is `None` — it has never been reported, which
    is the most stale state there is, not the least.
    """
    if days is None:
        return SEVERITY_SERIOUS
    if days >= SERIOUS_AFTER_DAYS:
        return SEVERITY_SERIOUS
    if days >= STALE_AFTER_DAYS:
        return SEVERITY_WARN
    return SEVERITY_OK


class AttentionEntrySerializer(serializers.Serializer):
    """One case that needs a voice, as it goes over the wire."""

    id = serializers.IntegerField(read_only=True)
    display_name = serializers.CharField(read_only=True)
    status = serializers.CharField(read_only=True)
    status_label = serializers.CharField(read_only=True)
    location = serializers.DictField(read_only=True, allow_null=True)
    days_since_last_report = serializers.IntegerField(read_only=True, allow_null=True)
    severity = serializers.ChoiceField(
        read_only=True,
        choices=[SEVERITY_OK, SEVERITY_WARN, SEVERITY_SERIOUS],
    )
    withheld = serializers.ListField(
        child=serializers.CharField(), read_only=True, required=False,
    )
    adopted_by_me = serializers.BooleanField(read_only=True)
    adopter_name = serializers.CharField(read_only=True, allow_null=True)
    adoption_expires_on = serializers.DateField(read_only=True, allow_null=True)


def build_attention_entry(person, request=None, adoption_row=None):
    """The entry for one case. `adoption_row` is its CaseAdoption, or None."""
    case = Publication(person)
    days = days_since(
        r.date_start for r in person.reports.all() if not report_is_internal(r))
    held = adoption.state_for(adoption_row, getattr(request, 'user', None))
    # The adopter's name goes to the team only, and never next to a case
    # that withholds anything.
    if case.withheld or not can_view_private(request):
        held['adopter_name'] = None
    return {
        'id': person.pk,
        'display_name': case.display_name,
        'status': person.current_status,
        'status_label': person.get_current_status_display(),
        'location': public_location(case),
        'days_since_last_report': days,
        'severity': severity_for(days),
        'withheld': case.withheld,
        **held,
    }


def attention_queryset(queryset):
    """The cases that need a voice: published, still open, most urgent first.

    "Most urgent" is the case that has gone longest without a PUBLIC
    report. A case that has never had one is the most urgent of all, so it
    comes first. The order is written out (`nulls_first`) because the
    databases disagree on their own: Postgres sorts NULLs last on an
    ascending order and SQLite sorts them first. The date is taken over
    public reports only, the same set `days_since_last_report` counts, so
    the order and the number on the card say the same thing.
    """
    return (
        queryset
        .filter(public_q())
        .exclude(current_status__in=ENDED_STATUSES)
        .annotate(last_report_date=Max(
            'reports__date_start',
            filter=~internal_report_q('reports__'),
        ))
        .order_by(F('last_report_date').asc(nulls_first=True), 'pk')
    )


def stale_cases():
    """Open public cases without a report in STALE_AFTER_DAYS, or without any."""
    cutoff = timezone.now().date() - timedelta(days=STALE_AFTER_DAYS)
    return attention_queryset(Person.objects.all()).filter(
        Q(last_report_date__isnull=True) | Q(last_report_date__lte=cutoff))


def attention_limit(request):
    """How many cases to return. A missing or unreadable `?limit=` is the
    maximum, never an empty list."""
    try:
        limit = int(request.query_params.get('limit', ''))
    except ValueError:
        return MAX_LIMIT
    return min(limit, MAX_LIMIT) if limit > 0 else MAX_LIMIT


def attention_entries(request, queryset):
    """The cases that need a voice, as the card publishes them.

    Returns `(entries, count)`: `count` is every case that qualifies,
    whatever the limit, so a caller that asked for a few still learns how
    many there are.

    `queryset` is the caller's — the person viewset's own, already
    scoped to what this viewer may see.
    """
    persons = attention_queryset(queryset)
    if request.query_params.get('adopted') == '1':
        persons = adopted_by(persons, request.user)
    count = persons.count()
    persons = list(persons[:attention_limit(request)].prefetch_related('reports'))
    rows = adoption.adoptions_by_person([p.pk for p in persons])
    return [
        build_attention_entry(p, request=request, adoption_row=rows.get(p.pk))
        for p in persons
    ], count


def adopted_by(queryset, user):
    """Only the cases `user` holds an active adoption on. Nobody, for a
    caller who is not signed in."""
    if not user or not user.is_authenticated:
        return queryset.none()
    return queryset.filter(
        adoption__user=user,
        adoption__renewed_at__gt=timezone.now() - timedelta(days=adoption.adoption_days()),
    )
