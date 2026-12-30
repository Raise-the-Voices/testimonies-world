"""One spelling per country for storing, filtering and counting."""

import re

from django.db.models import Q

_OVERRIDES = {
    'USA': 'USA', 'U.S.A.': 'USA', 'US': 'USA', 'U.S.': 'USA',
    'UNITED STATES': 'USA', 'UNITED STATES OF AMERICA': 'USA',
    'UAE': 'UAE', 'U.A.E.': 'UAE', 'UNITED ARAB EMIRATES': 'UAE',
    'UK': 'UK', 'U.K.': 'UK', 'UNITED KINGDOM': 'UK',
    'DRC': 'DRC', 'DPRK': 'DPRK',
    "COTE D'IVOIRE": "Côte d'Ivoire", "CÔTE D'IVOIRE": "Côte d'Ivoire",
    # Other short words may be abbreviations.
    'CHAD': 'Chad', 'CUBA': 'Cuba', 'FIJI': 'Fiji', 'IRAN': 'Iran', 'IRAQ': 'Iraq',
    'LAOS': 'Laos', 'MALI': 'Mali', 'OMAN': 'Oman', 'PERU': 'Peru', 'TOGO': 'Togo',
}
_SMALL_WORDS = {'and', 'of', 'the'}
_SHORT_WORDS = {'new', 'sri', 'el', 'san', 'são'}
_NAME = re.compile(r"[^\W\d_]+(?:[-'][^\W\d_]+)*(?: [^\W\d_]+(?:[-'][^\W\d_]+)*)*")


def normalize_country(raw):
    """'PAKISTAN' and ' pakistan ' become 'Pakistan'. Only names typed all in
    capitals or all in small letters are changed. Anything that may hold an
    abbreviation ('KSA', 'dr congo', 'PALESTINE (OPT)') stays as it was typed."""
    cleaned = ' '.join((raw or '').split())
    known = _OVERRIDES.get(cleaned.upper().replace('’', "'"))
    if known:
        return known
    words = cleaned.replace('’', "'").split(' ')
    if not (cleaned.isupper() or cleaned.islower()) or not _NAME.fullmatch(' '.join(words)):
        return cleaned
    parts = [part for word in words for part in word.lower().split("'")[0].split('-')]
    if len(cleaned) <= 4 or any(
            len(part) <= 3 and part not in _SMALL_WORDS | _SHORT_WORDS for part in parts):
        return cleaned
    small = [word.lower() for word in cleaned.split(' ')]
    return ' '.join(
        word if place and word in _SMALL_WORDS
        else '-'.join(part[:1].upper() + part[1:] for part in word.split('-'))
        for place, word in enumerate(small))


def aggregate_countries(queryset):
    """Return [(country, count)], most cases first, then by name."""
    spellings = {}
    for raw in queryset.order_by().values_list('country', flat=True):
        name = normalize_country(raw)
        if name:
            spellings.setdefault(name.casefold(), []).append(name)
    counts = [(max(sorted(set(names)), key=names.count), len(names))
              for names in spellings.values()]
    return sorted(counts, key=lambda item: (-item[1], item[0]))


def country_q(country):
    """Cases of this country, also those saved before spellings were unified."""
    wanted = normalize_country(country)
    condition = Q(country__iexact=wanted)
    for spelling, name in _OVERRIDES.items():
        if name == wanted:
            condition |= Q(country__iexact=spelling)
    return condition
