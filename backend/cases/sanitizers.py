"""Checks for user-supplied links.

Text is stored exactly as typed. Whoever prints it escapes it for its own
format: Svelte, the Django templates and the embeds do so themselves, the
e-mail and the UN form in their own modules.
"""

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator

_url_validator = URLValidator(schemes=['http', 'https'])


def sanitize_url(value):
    """Refuse anything but http(s): `javascript:` and `data:` run code."""
    if not value:
        return value or ''
    try:
        _url_validator(value)
    except ValidationError:
        raise ValidationError('Enter a valid http or https URL.')
    return value
