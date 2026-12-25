from django.utils import timezone
from rest_framework import serializers

from cases.models import DisappearanceFile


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
