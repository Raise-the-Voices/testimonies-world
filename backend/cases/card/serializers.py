"""Case card payload — the masked, publication-facing projection of a case.

The card is a poster: a flat summary of one case that can be rendered
to an image and shared. Everything it shows is decided HERE, on the
server, from the consent flags on the Person row. The browser never
receives a value that has not been cleared for publication — the
frontend's job is to lay out what it is given, not to decide what is
safe to show. Same posture as `cases/testimonials/serializers.py`:
"server-side masking is the security boundary".

The masking contract, one rule per line, each pinned by a test in
`tests.py`:

  - The card publishes WHAT THE PUBLIC CASE PAGE ALREADY PUBLISHES.
    A poster of a published case is a picture of information the
    public can already read, so it needs no second consent to exist.
    The public page is the reference: the full name, the coarse
    place, the photograph (it is served from the public media tree),
    the abduction facts from the public reports.
  - A flag that has been FILLED IN is honoured as written. A blank
    flag is not a decision, it is the absence of one, so the card
    follows the public page. An explicit 'no', 'anonymous' or 'do not
    disclose' withholds what it names.
  - A private Report contributes nothing. It is dropped before any of
    its fields are read, not filtered afterwards.
  - Media that is not `public` is never part of a card.
  - `withheld` names what was taken out. It never contains the
    withheld value itself.

Two payload keys can be ABSENT rather than null — `location` and
`photo`. "This was withheld" and "this was empty" are different
facts, and the key being gone is what says "withheld"; `withheld`
says which.
"""

from django.utils import timezone
from rest_framework import serializers

from cases.models import Person
from cases.publication import Publication, report_is_internal
from cases.serializers import _stored_url
from cases.serializers import father_name as _father_name
from cases.storage import PROFILE_PREFIX
from cases.visibility import can_view_private

# --- Vocabularies ------------------------------------------------------

# Human labels for `Person.current_status`. The frontend's
# `statusPresentation.ts` only covers the six TESTIMONIAL statuses, so
# the card needs its own map for the person statuses. Derived from the
# model's TextChoices so a new status shows up here without a second
# edit.
PERSON_STATUS_LABELS = dict(Person.Status.choices)
PERSON_STATUS_VALUES = [value for value, _label in Person.Status.choices]

# The public wording of the case-level verification ladder
# (`cases.models.VerificationLevel`). The ladder's own labels are
# written for the documentation form ("Level 3 — Corroborated"); the
# card publishes the short form.
VERIFICATION_LABELS = {
    'level_1_reported': 'Reported',
    'level_2_partially_verified': 'Partially verified',
    'level_3_corroborated': 'Corroborated',
    'level_4_documented': 'Documented',
}

# `Person.quality_tier` (evidence strength) translated into the public
# verification ladder. The tier is an internal judgement about how
# strong the evidence is; the ladder is the vocabulary the card
# publishes in, so the tier is translated rather than shown raw.
QUALITY_TIER_TO_VERIFICATION = {
    1: 'level_3_corroborated',
    2: 'level_2_partially_verified',
    3: 'level_1_reported',
}

# --- Editorial priority list -------------------------------------------

# The card's headline line, taken from the person's categories. The
# order is an EDITORIAL judgement — the most serious category a person
# is filed under leads the card — not a fact about the data, which is
# why it lives in code where a human can edit it rather than in a
# table nobody looks at.
#
# EDITABLE: reorder the tuple, or add a row, to change what the card
# leads with. Matching is case-insensitive; the headline is the
# matched category in title case.
CATEGORY_HEADLINE_PRIORITY = (
    'Enforced disappearance',
    'Arbitrary detention',
    'Extrajudicial violence',
    'Restricted movement',
    'Rights restricted',
    'Stateless',
    'Child rights violation',
    'Refugee / needs relocation',
    'Torture',
    'Other',
)

# --- Location disclosure ------------------------------------------------

# Which Person fields each disclosure level may show, in display
# order, on top of the country (which is always in `location.country`
# and is never repeated in `location.display`).
#
# A level shows what it is named for and nothing finer: `province`
# discloses the country only, `district` adds the district, `city`
# adds the rough location on top of the district — a city name on its
# own ("Smouha") means nothing without the district it sits in.
LOCATION_DISCLOSURE = {
    'province': (),
    'district': ('district',),
    'city': ('district', 'rough_location'),
}

LOCATION_PRECISION_VALUES = ['province', 'district', 'city', 'withheld']


# --- Small helpers ------------------------------------------------------

def _clean(value):
    """Trimmed string, or None when there is nothing there.

    Blank CharFields are '' in the database; on a card they are
    absent. One helper so "no value" looks the same everywhere.
    """
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _title_case(text):
    """Capitalise the first letter of every word, leaving the rest of
    the word alone so acronyms and possessives survive
    ("children's rights" → "Children's rights")."""
    return ' '.join(word[:1].upper() + word[1:] for word in text.split())


# --- Field derivations --------------------------------------------------

def _public_reports(person):
    """The person's reports a card is allowed to read.

    Private reports are dropped HERE, before any of their fields are
    touched — not filtered afterwards. A private report's date, place,
    abductors and reason must never reach a card, and the only
    reliable way to guarantee that is not to look.
    """
    return [report for report in person.reports.all() if not report_is_internal(report)]


def _anchor_report(reports):
    """The report that describes the incident the card is about.

    `date_of_abduction` is the structured field for the abduction /
    taking-into-custody event; it wins whenever any report carries
    it. `date_start` is the legacy field and is populated on almost
    every row, so it is the fallback — but ONLY when no report has a
    structured abduction date, otherwise the two would be mixed and
    the card would show a date from a different event.

    The reports list is unordered with respect to the abduction date
    (`Report.Meta.ordering` sorts by `date_start`, not by
    `date_of_abduction`), so the earliest is selected explicitly.
    `reports[0]` would be wrong whenever the ordering disagrees with
    the abduction date.
    """
    with_abduction = [r for r in reports if r.date_of_abduction]
    if with_abduction:
        return min(with_abduction, key=lambda r: r.date_of_abduction)
    with_start = [r for r in reports if r.date_start]
    if with_start:
        return min(with_start, key=lambda r: r.date_start)
    return None


def _age(person, incident_date):
    """The person's age at the time of the incident.

    `age_at_incident` is recorded directly for most cases. Where it
    is missing the age is derived from `date_of_birth` — the age the
    card talks about is the age the person was when it happened, not
    their age today. With no incident date either, `last_known_date`
    is used, and failing that today.
    """
    if person.age_at_incident is not None:
        return person.age_at_incident
    if not person.date_of_birth:
        return None
    reference = incident_date or person.last_known_date or timezone.localdate()
    years = reference.year - person.date_of_birth.year
    if (reference.month, reference.day) < (
        person.date_of_birth.month, person.date_of_birth.day,
    ):
        years -= 1
    return max(years, 0)


def _headline(person):
    """The card's headline line, taken from the person's categories."""
    names = {category.name.strip().lower() for category in person.categories.all()}
    for candidate in CATEGORY_HEADLINE_PRIORITY:
        if candidate.strip().lower() in names:
            return _title_case(candidate)
    return None


def public_location(case):
    """The place as one `Publication` allows it, or None when withheld."""
    if case.precision == 'withheld':
        return None
    parts = [_clean(getattr(case.person, field))
             for field in LOCATION_DISCLOSURE[case.precision]]
    return {
        'country': _clean(case.person.country),
        'display': ', '.join(part for part in parts if part) or None,
        'precision': case.precision,
    }


def build_card_payload(person, request=None):
    """Build the masked card payload for one Person.

    Returns a plain dict. The keys that must not appear at all — the
    location and the photo — are simply absent from it.
    """
    case = Publication(person)
    reports = _public_reports(person)
    anchor = _anchor_report(reports)

    location = public_location(case)

    incident = dict.fromkeys(('date', 'time', 'place', 'abductors', 'detail'))
    if anchor is not None:
        # Never the date of a report: that would be an invented abduction date.
        if anchor.date_of_abduction:
            incident['date'] = anchor.date_of_abduction.isoformat()
        incident['time'] = (
            anchor.time_of_abduction.strftime('%H:%M')
            if anchor.time_of_abduction else None
        )
        # The place of the event is finer than any level a family can choose.
        if case.exact_place:
            incident['place'] = _clean(anchor.place_of_abduction)
        if case.shows_place('rough_location'):
            incident['place'] = (
                incident['place'] or _clean(anchor.rough_location)
                or _clean(person.rough_location)
            )
        if case.free_text:
            incident['abductors'] = _clean(anchor.abductors)
            incident['detail'] = (
                _clean(anchor.official_reason) or _clean(anchor.suspected_reason)
            )

    photo = None
    name = person.profile_image.name if person.profile_image else ''
    if case.photo and name and (name.startswith(PROFILE_PREFIX) or can_view_private(request)):
        photo = {'url': _stored_url(person.profile_image.url, name, request), 'alt': ''}

    # --- Verification ----------------------------------------------------
    verification_level = (
        _clean(person.public_verification_level)
        or QUALITY_TIER_TO_VERIFICATION.get(person.quality_tier)
    )
    verification = {
        'level': verification_level,
        'label': VERIFICATION_LABELS.get(verification_level),
    }

    # --- Source ----------------------------------------------------------
    source_label = None
    if case.free_text and anchor:
        source_label = _clean(anchor.source_attribution)
    if case.named:
        source_label = source_label or _clean(person.authoritative_source)

    display_name = case.display_name
    status_label = PERSON_STATUS_LABELS.get(person.current_status, person.current_status)

    payload = {
        'schema_version': 1,
        'reference': _clean(person.public_reference),
        'generated_date': timezone.localdate().isoformat(),
        'headline': _headline(person) or status_label,
        'title': display_name,
        'status': person.current_status,
        'status_label': status_label,
        'identity': {
            'display_name': display_name,
            'father_name': _father_name(person, public=True) if case.named else None,
            'age': None if case.anonymous else _age(
                person, anchor.date_of_abduction if anchor else None),
            'occupation': None if case.anonymous else _clean(person.occupation),
        },
        'incident': incident,
        'categories': [category.name for category in person.categories.all()],
        'verification': verification,
        'source_label': source_label,
        'exportable': case.is_public,
        'withheld': case.withheld,
    }
    if location is not None:
        payload['location'] = location
    if photo is not None:
        payload['photo'] = photo
    return payload


# --- Serializers ---------------------------------------------------------
#
# The nested serializers below exist for the OpenAPI schema. The
# payload itself is assembled by `build_card_payload` — it is not a
# ModelSerializer projection, because what a card may show is a
# function of the consent flags, not of the model columns.


class CaseCardIdentitySerializer(serializers.Serializer):
    display_name = serializers.CharField(read_only=True)
    father_name = serializers.CharField(read_only=True, allow_null=True)
    age = serializers.IntegerField(read_only=True, allow_null=True)
    occupation = serializers.CharField(read_only=True, allow_null=True)


class CaseCardLocationSerializer(serializers.Serializer):
    country = serializers.CharField(read_only=True)
    display = serializers.CharField(read_only=True, allow_null=True)
    precision = serializers.ChoiceField(
        read_only=True, choices=LOCATION_PRECISION_VALUES,
    )


class CaseCardIncidentSerializer(serializers.Serializer):
    date = serializers.CharField(read_only=True, allow_null=True)
    time = serializers.CharField(read_only=True, allow_null=True)
    place = serializers.CharField(read_only=True, allow_null=True)
    abductors = serializers.CharField(read_only=True, allow_null=True)
    detail = serializers.CharField(read_only=True, allow_null=True)


class CaseCardPhotoSerializer(serializers.Serializer):
    url = serializers.URLField(read_only=True)
    alt = serializers.CharField(read_only=True)


class CaseCardVerificationSerializer(serializers.Serializer):
    level = serializers.CharField(read_only=True, allow_null=True)
    label = serializers.CharField(read_only=True, allow_null=True)


class CaseCardPayloadSerializer(serializers.Serializer):
    """The masked card payload.

    Read-only by construction: every field is `read_only` and the
    endpoint only answers GET. `to_internal_value` refuses input
    outright so the contract holds wherever the serializer is used.

    Two keys are NOT `read_only`: `location` and `photo`. They are
    genuinely ABSENT from the payload when they are withheld — that
    absence is the contract ("this was withheld", not "this was
    empty"). drf-spectacular marks every read-only field as required
    in the generated schema, so a `read_only` declaration here would
    publish a schema that promises a `photo` the payload does not
    contain, and a consumer that trusted it would read
    `payload.photo.url` on a card whose photograph was withheld.
    `required=False` puts both keys in the schema as optional, which
    is what they are. Input is still refused — `to_internal_value`
    raises before any field is read.
    """

    schema_version = serializers.IntegerField(read_only=True)
    reference = serializers.CharField(read_only=True, allow_null=True)
    generated_date = serializers.CharField(read_only=True)
    headline = serializers.CharField(read_only=True)
    title = serializers.CharField(read_only=True)
    status = serializers.CharField(read_only=True)
    status_label = serializers.CharField(read_only=True)
    identity = CaseCardIdentitySerializer(read_only=True)
    location = CaseCardLocationSerializer(required=False)
    incident = CaseCardIncidentSerializer(read_only=True)
    photo = CaseCardPhotoSerializer(required=False)
    categories = serializers.ListField(
        child=serializers.CharField(), read_only=True,
    )
    verification = CaseCardVerificationSerializer(read_only=True)
    source_label = serializers.CharField(read_only=True, allow_null=True)
    exportable = serializers.BooleanField(read_only=True)
    withheld = serializers.ListField(
        child=serializers.CharField(), read_only=True,
    )

    def to_representation(self, instance):
        return build_card_payload(instance, self.context.get('request'))

    def to_internal_value(self, data):
        raise serializers.ValidationError(
            'The case card is read-only — it accepts no input.',
        )
