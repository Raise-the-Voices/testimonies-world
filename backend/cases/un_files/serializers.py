import re

from django.utils import timezone
from rest_framework import serializers

from cases.models import DisappearanceFile


# Names and places only. A real name can be one word, in any script, with
# apostrophes or hyphens, so the only things refused are text with no letter or
# digit at all ("???", "---") and one character repeated ("aaaaa").
# Whether a name is real is the reviewer's call, not ours.
NAME_AND_PLACE_FIELDS = [
    'given_names', 'family_names', 'name_original_language', 'aliases',
    'father_name', 'mother_name', 'place_of_birth', 'id_issue_place',
    'address', 'other_address', 'disappearance_place', 'last_seen_place',
    'submitter_given_name', 'submitter_family_name', 'consent_given_by',
    'organization_name',
]

GIBBERISH = 'This does not look like a real name or place. Please write it out.'


def looks_like_gibberish(text):
    text = text.strip()
    if not text:
        return False
    if not any(c.isalnum() for c in text):
        return True
    return re.fullmatch(r'(.)\1{4,}', text, re.S) is not None


class DisappearanceFileSerializer(serializers.ModelSerializer):
    # Deliberately not run through cases.sanitizers: it stores "&" as "&amp;",
    # which would then be printed on the UN form. Both outputs (Svelte text and
    # form.py) escape the values themselves.

    class Meta:
        model = DisappearanceFile
        exclude = ['id', 'person', 'updated_by', 'created_at']
        read_only_fields = ['updated_at']

    def _not_future(self, value):
        if value and value > timezone.localdate():
            raise serializers.ValidationError('This date is in the future.')
        return value

    validate_disappearance_date = _not_future
    validate_consent_date = _not_future
    validate_date_of_birth = _not_future
    validate_id_issue_date = _not_future

    def validate(self, attrs):
        errors = {}
        for name in NAME_AND_PLACE_FIELDS:
            if looks_like_gibberish(attrs.get(name, '')):
                errors[name] = GIBBERISH

        # The save sends only what changed, so the other date of a pair may
        # be the one already saved. An old file that already has a wrong pair
        # is not rejected until one of the two dates is touched.
        def current(name):
            return attrs[name] if name in attrs else getattr(self.instance, name, None)

        born, gone, issued = (
            current('date_of_birth'), current('disappearance_date'), current('id_issue_date'),
        )
        if {'date_of_birth', 'disappearance_date'} & attrs.keys() and born and gone and born > gone:
            errors['date_of_birth'] = 'The date of birth is after the day they disappeared.'
        if {'date_of_birth', 'id_issue_date'} & attrs.keys() and born and issued and issued < born:
            errors['id_issue_date'] = 'The identity document was issued before the date of birth.'
        if errors:
            raise serializers.ValidationError(errors)
        return attrs
