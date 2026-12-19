"""
The cases that need a voice — the stale, open cases, as the public card says.

Mounted at GET /api/persons/attention/ via an @action on PersonViewSet in
backend/cases/views.py. It answers {"count": N, "entries": [...]}: every
qualifying case (or the first `?limit=N` of them), most urgent first, and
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
  existing `days_since_last_report` property and serializer field already
  use (cases/serializers.py). It is a DateField on purpose: a case that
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
from drf_spectacular.utils import OpenApiResponse, inline_serializer
from rest_framework import serializers

from . import adoption
from .card.serializers import build_card_payload
from .models import Person
from .permissions import has_volunteer_role


# How long a case may go without a report before it is shown as stale,
# and before it is shown as seriously stale. These are the two words the
# card shows; they are written down here, once, so the number and the
# word can never drift apart.
STALE_AFTER_DAYS = 30
SERIOUS_AFTER_DAYS = 90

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


def days_since_last_report(person):
    """How many days since the case's last PUBLIC report.

    `date_start` is the date the incident happened. The count is over
    public reports only, so it is the same staleness the public case
    page shows.
    """
    latest = None
    for report in person.reports.all():
        if report.is_private or not report.date_start:
            continue
        if latest is None or report.date_start > latest:
            latest = report.date_start
    if latest is None:
        return None
    return (timezone.now().date() - latest).days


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
    """The entry for one case, as the public card publishes it.

    The name, the status, the location and the withheld list all come
    from `build_card_payload` — the same rules the public Case
    Information Card uses — so a dashboard and a shared poster never
    disagree about what a case publishes.

    `adoption_row` is the case's CaseAdoption, or None.
    """
    payload = build_card_payload(person, request=request)
    days = days_since_last_report(person)
    withheld = payload.get('withheld') or []
    user = getattr(request, 'user', None)
    held = adoption.state_for(adoption_row, user)
    # The adopter's name goes to a signed-in volunteer only, and never
    # next to a case that withholds anything.
    if withheld or not has_volunteer_role(user):
        held['adopter_name'] = None
    return {
        'id': person.pk,
        'display_name': payload.get('title'),
        'status': payload.get('status'),
        'status_label': payload.get('status_label'),
        'location': payload.get('location'),
        'days_since_last_report': days,
        'severity': severity_for(days),
        'withheld': withheld,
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
        .filter(is_published=True)
        .exclude(current_status__in=['released', 'deceased'])
        .annotate(last_report_date=Max(
            'reports__date_start',
            filter=Q(reports__is_private=False),
        ))
        .order_by(F('last_report_date').asc(nulls_first=True), 'pk')
    )


def attention_limit(request):
    """How many cases the caller asked for, or None for all of them.

    Every qualifying case is returned unless `?limit=N` asks for fewer. A
    missing, unreadable or non-positive limit is no limit: a caller that
    sends nonsense gets the whole list, never an empty one.
    """
    raw = request.query_params.get('limit')
    try:
        limit = int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None
    if limit is None or limit < 1:
        return None
    return limit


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
    limit = attention_limit(request)
    if limit is not None:
        persons = persons[:limit]
    # prefetch AFTER the slice so Django walks the reports of the rows that
    # are actually returned, not of every open case. The staleness count
    # reads `person.reports.all()`.
    persons = list(persons.prefetch_related('reports'))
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
