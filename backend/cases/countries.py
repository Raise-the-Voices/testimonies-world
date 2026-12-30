"""One spelling per country for storing, filtering and counting."""

import re

from django.db.models import Q

_OVERRIDES = {
    'USA': 'USA', 'U.S.A.': 'USA', 'US': 'USA', 'U.S.': 'USA',
    'UNITED STATES': 'USA', 'UNITED STATES OF AMERICA': 'USA',
    'UAE': 'UAE', 'U.A.E.': 'UAE', 'UNITED ARAB EMIRATES': 'UAE',
    'UK': 'UK', 'U.K.': 'UK', 'UNITED KINGDOM': 'UK',
    'DRC': 'DRC', 'DPRK': 'DPRK',
}
_SMALL_WORDS = re.compile(r'(?<= )(And|Of|The)(?= )')
_ELISION = re.compile(r"(?<= )D(?=['’])")


def normalize_country(raw):
    """'PAKISTAN', ' pakistan ' and 'Pakistan' all become 'Pakistan'."""
    cleaned = ' '.join((raw or '').split())
    if not cleaned:
        return ''
    if cleaned.upper() in _OVERRIDES:
        return _OVERRIDES[cleaned.upper()]
    titled = _SMALL_WORDS.sub(lambda m: m.group().lower(), cleaned.title())
    return _ELISION.sub('d', titled)


def aggregate_countries(queryset):
    """Return [(country, count)], most cases first, then by name."""
    counts = {}
    for raw in queryset.order_by().values_list('country', flat=True):
        name = normalize_country(raw)
        if name:
            counts[name] = counts.get(name, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def country_q(country):
    """Cases of this country, also those saved before spellings were unified."""
    wanted = normalize_country(country)
    condition = Q(country__iexact=wanted)
    for spelling, name in _OVERRIDES.items():
        if name == wanted:
            condition |= Q(country__iexact=spelling)
    return condition
