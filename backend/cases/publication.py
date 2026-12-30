"""What of a case may be shown to the public.

The family's answers on the case decide. A blank answer is no decision and
publishes what the public case page always did; an answer that was given is
followed as written. The public API, the card, the attention list, the
activity feed and the choice of folder for a file all ask this module.

Each rule exists twice: on a loaded row (`Publication`) and as a database
condition (the `*_q` functions), because filtering, searching and sorting must
not reveal a value that is not shown. `test_publication.py` checks that both
agree for every combination of answers.
"""

from django.db.models import Case, F, Q, Value, When

from .models import PublicIdentityLevel, PublicLocationLevel, ReviewDecision

# What a reader is told was left out. Never the value itself.
WITHHELD_LOCATION = 'precise location'
WITHHELD_IDENTITY = 'identity'
WITHHELD_PHOTO = 'photograph'
WITHHELD_OTHER = 'other restricted information'
WITHHELD_DISPLAY_NAME = 'Identity withheld'

# `information_restricted_from_publication` is free text. A line containing one
# of these words withholds that item. Short on purpose: "age" is in "village".
RESTRICTION_KEYWORDS = (
    ('location', WITHHELD_LOCATION),
    ('name', WITHHELD_IDENTITY),
    ('photo', WITHHELD_PHOTO),
)

# A review decision that keeps a report inside the team.
INTERNAL_DECISIONS = (ReviewDecision.INTERNAL_ONLY, ReviewDecision.DO_NOT_PUBLISH)

# Which place fields each level shows, finest last.
_PLACE_FIELDS = {
    'withheld': (),
    'province': ('country', 'province'),
    'district': ('country', 'province', 'district'),
    'city': ('country', 'province', 'district', 'rough_location'),
}


def partial_name(name):
    """ "Ahmed Al-Hassan" -> "Ahmed A." """
    parts = (name or '').split()
    if len(parts) > 1:
        return f'{parts[0]} {parts[1][0]}.'
    return parts[0] if parts else ''


class Publication:
    """The public's view of one case."""

    def __init__(self, person):
        self.person = person
        restricted = (person.information_restricted_from_publication or '').strip()
        blocked, labels = set(), []
        for line in restricted.splitlines():
            line = line.strip().lower()
            if not line:
                continue
            found = [item for word, item in RESTRICTION_KEYWORDS if word in line]
            blocked.update(found)
            labels += found or [WITHHELD_OTHER]

        level = person.public_identity_level or ''
        if WITHHELD_IDENTITY in blocked or not (person.name or '').strip():
            level = PublicIdentityLevel.ANONYMOUS
        #: The real name is shown in full.
        self.named = level not in (PublicIdentityLevel.PARTIAL, PublicIdentityLevel.ANONYMOUS)
        self.anonymous = level == PublicIdentityLevel.ANONYMOUS

        place = person.public_location_level or ''
        if place == PublicLocationLevel.DO_NOT_DISCLOSE or WITHHELD_LOCATION in blocked:
            self.precision = 'withheld'
        else:
            self.precision = place or 'city'
        #: The exact place of an event, finer than a town.
        self.exact_place = place == '' and self.precision == 'city'

        self.photo = (
            person.photograph_public not in ('no', 'pending')
            and WITHHELD_PHOTO not in blocked and not self.anonymous
        )
        #: Text nobody checked against the family's limits.
        self.free_text = (
            self.named and self.precision == 'city'
            and not person.information_restricted_from_publication
        )

        if not self.named:
            labels.append(WITHHELD_IDENTITY)
        if self.precision == 'withheld':
            labels.append(WITHHELD_LOCATION)
        if person.profile_image and not self.photo:
            labels.append(WITHHELD_PHOTO)
        self.withheld = list(dict.fromkeys(labels))

    @property
    def is_public(self) -> bool:
        return self.person.is_published and self.person.consent_public_publication != 'no'

    @property
    def display_name(self) -> str:
        if self.anonymous:
            return WITHHELD_DISPLAY_NAME
        return self.person.name.strip() if self.named else partial_name(self.person.name)

    def shows_place(self, field) -> bool:
        return field in _PLACE_FIELDS[self.precision]

    def shows_media(self, media) -> bool:
        """Whether a public item of this case is really public."""
        return self.is_public and self.named and (
            self.photo or media.media_type not in ('photo', 'video'))


def report_is_internal(report) -> bool:
    return report.is_private or report.qc_review_decision in INTERNAL_DECISIONS


# --- The same rules as database conditions ---------------------------------
# `path` leads to the case, e.g. 'person__'.

def _restricts(path, word):
    return Q(**{f'{path}information_restricted_from_publication__icontains': word})


def public_q(path=''):
    return Q(**{f'{path}is_published': True}) & ~Q(**{f'{path}consent_public_publication': 'no'})


def named_q(path=''):
    return Q(**{f'{path}public_identity_level__in': ('', PublicIdentityLevel.FULL)}) & ~_restricts(path, 'name')


def located_q(path=''):
    return ~Q(**{f'{path}public_location_level': PublicLocationLevel.DO_NOT_DISCLOSE}) & ~_restricts(path, 'location')


def free_text_q(path=''):
    return named_q(path) & Q(**{
        f'{path}public_location_level__in': ('', PublicLocationLevel.CITY),
        f'{path}information_restricted_from_publication': '',
    })


def media_q(path=''):
    """Cases whose public files may be shown; `media_type` is the item's own."""
    photo = ~Q(**{f'{path}photograph_public__in': ('no', 'pending')}) & ~_restricts(path, 'photo')
    return public_q(path) & named_q(path) & (photo | ~Q(media_type__in=('photo', 'video')))


def internal_report_q(path=''):
    return Q(**{f'{path}is_private': True}) | Q(**{f'{path}qc_review_decision__in': INTERNAL_DECISIONS})


def public_sort_columns():
    """Name and country as the public sees them, for sorting."""
    return {
        'public_name': Case(When(named_q(), then=F('name')), default=Value('')),
        'public_country': Case(When(located_q(), then=F('country')), default=Value('')),
    }


# --- Making the answers less strict ----------------------------------------

# How strict each answer is. Values that are not listed withhold nothing.
_STRICTNESS = {
    'consent_public_publication': {'no': 2, 'pending': 1},
    'consent_documentation': {'no': 2, 'pending': 1},
    'photograph_public': {'no': 2, 'pending': 1},
    'public_identity_level': {'anonymous': 2, 'partial': 1},
    'public_location_level': {'do_not_disclose': 4, 'province': 3, 'district': 2, 'city': 1},
    'qc_review_decision': {'do_not_publish': 2, 'internal_only': 1},
    'is_private': {True: 1},
}
RESTRICTED_LIST = 'information_restricted_from_publication'
FAMILY_ANSWERS = (
    'consent_documentation', 'consent_public_publication', 'public_identity_level',
    'public_location_level', 'photograph_public', RESTRICTED_LIST,
)


def _lines(text):
    return {line.strip() for line in (text or '').splitlines() if line.strip()}


def loosened_fields(row, values) -> list:
    """Which of the new `values` would show more of this case or report."""
    fields = [field for field, strict in _STRICTNESS.items() if field in values
              and strict.get(values[field], 0) < strict.get(getattr(row, field), 0)]
    if RESTRICTED_LIST in values and not (
            _lines(getattr(row, RESTRICTED_LIST)) <= _lines(values[RESTRICTED_LIST])):
        fields.append(RESTRICTED_LIST)
    return fields


# --- Masking API answers ---------------------------------------------------

PUBLIC_PERSON_FIELDS = frozenset({
    'id', 'case_id', 'public_reference', 'name', 'aliases', 'country', 'ethnicity',
    'gender', 'date_of_birth', 'age_at_incident', 'occupation', 'current_status',
    'medical_status', 'current_status_date', 'current_status_verification',
    'rough_location', 'district', 'province', 'last_known_date', 'summary_narrative',
    'public_summary', 'public_status_text', 'public_verification_level',
    'authoritative_source', 'authoritative_url', 'categories', 'quality_tier',
    'is_published', 'created_at', 'updated_at', 'profile_image', 'withheld',
    # Worked out by the serializers from rows the visitor may see.
    'profile_image_url', 'report_count', 'days_since_last_report', 'reports',
    'media_files', 'family', 'father_name', 'status_history',
})

PUBLIC_REPORT_FIELDS = frozenset({
    'id', 'person', 'person_name', 'source_type', 'source_attribution', 'date_start',
    'date_end',
    'rough_location', 'narrative', 'suspected_reason', 'official_reason',
    'is_private', 'created_at', 'updated_at', 'case_types', 'case_type_other',
    'incident_date', 'incident_date_precision', 'incident_district',
    'incident_province', 'incident_verification', 'detention_alleged',
    'detention_acknowledged', 'official_response', 'responding_authority',
    'response_date', 'response_type', 'date_of_abduction', 'time_of_abduction',
    'place_of_abduction', 'abductors', 'verification_level', 'media_files', 'sources',
})

PUBLIC_MEDIA_FIELDS = frozenset({
    'id', 'person', 'report', 'file', 'url', 'media_type', 'visibility',
    'description', 'created_at',
})

_REPORT_FREE_TEXT = (
    'source_attribution', 'narrative', 'suspected_reason', 'official_reason',
    'abductors', 'case_type_other', 'responding_authority',
)


def _blank(data, fields, value=''):
    for field in fields:
        if field in data:
            data[field] = value


def mask_person(data, person):
    """A serialized person as the public may read it."""
    case = Publication(person)
    data = {key: value for key, value in data.items() if key in PUBLIC_PERSON_FIELDS}
    data['name'] = case.display_name
    if not case.named:
        # The links and other names lead straight to the full identity.
        _blank(data, ('aliases', 'ethnicity', 'authoritative_source', 'authoritative_url'))
        _blank(data, ('date_of_birth', 'father_name'), None)
    if case.anonymous:
        _blank(data, ('occupation',))
        _blank(data, ('age_at_incident',), None)
    _blank(data, [f for f in ('country', 'province', 'district', 'rough_location')
                  if not case.shows_place(f)])
    if not case.photo:
        _blank(data, ('profile_image', 'profile_image_url'), None)
    if not case.free_text and 'summary_narrative' in data:
        data['summary_narrative'] = person.public_summary
    return data


def mask_media(data, media):
    """A serialized item as the public may read it."""
    data = {key: value for key, value in data.items() if key in PUBLIC_MEDIA_FIELDS}
    person = media.person or (media.report and media.report.person)
    if person and not Publication(person).free_text:
        data['description'] = ''
    return data


def mask_report(data, report):
    """A serialized report as the public may read it."""
    case = Publication(report.person)
    data = {key: value for key, value in data.items() if key in PUBLIC_REPORT_FIELDS}
    if not case.free_text:
        _blank(data, _REPORT_FREE_TEXT)
        _blank(data, ('sources',), [])
    if not case.exact_place:
        _blank(data, ('place_of_abduction',))
    if not case.shows_place('rough_location'):
        _blank(data, ('rough_location',))
    if not case.shows_place('district'):
        _blank(data, ('incident_district',))
    if not case.shows_place('province'):
        _blank(data, ('incident_province',))
    return data
