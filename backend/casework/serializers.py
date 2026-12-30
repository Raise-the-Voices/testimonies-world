from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import CaseworkRecord, Notification, UserPreference


class CaseworkRecordSerializer(serializers.ModelSerializer):
    performed_by_name = serializers.CharField(
        source='performed_by.get_full_name', read_only=True
    )
    seen_by = serializers.SerializerMethodField()

    class Meta:
        model = CaseworkRecord
        fields = '__all__'
        # Mass-assignment guards:
        # - performed_by is server-controlled (set in
        #   perform_create to request.user; perform_update doesn't
        #   override it, so making it read_only prevents an
        #   authenticated advocate from PATCH-ing another user's id
        #   onto a record they didn't author — a quiet authorship
        #   reassignment that the audit log wouldn't catch).
        # - created_at / updated_at are framework-set.
        read_only_fields = ['performed_by', 'created_at', 'updated_at']

    @extend_schema_field(
        serializers.ListField(
            child=serializers.DictField(child=serializers.CharField()),
        )
    )
    def get_seen_by(self, obj):
        """Compact list of advocates who have opened this record since
        it was last edited by the current author. Hidden from the record's
        own author — the signal is for accountability, not vanity."""
        seen = [
            n for n in obj.notifications.all()
            if n.kind == Notification.Kind.RECORD_SEEN and n.read_at
            and n.actor_id and n.actor_id != obj.performed_by_id
        ]
        return [
            {'name': n.actor.get_full_name() or n.actor.get_username(),
             'at': n.read_at.isoformat()}
            for n in sorted(seen, key=lambda n: n.read_at)
        ]


class NotificationSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(
        source='actor.get_full_name', read_only=True, default=None
    )
    casework_action_type = serializers.CharField(
        source='casework.get_action_type_display', read_only=True, default=None
    )
    casework_persons = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = [
            'id',
            'kind',
            'casework',
            'actor',
            'actor_name',
            'casework_action_type',
            'casework_persons',
            'is_read',
            'read_at',
            'created_at',
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_casework_persons(self, obj):
        if not obj.casework:
            return []
        # NotificationViewSet.get_queryset prefetches
        # 'casework__persons' — iterating the prefetched manager
        # reuses the cache. .values_list() on a prefetched related
        # manager issues a new query (Django doesn't reuse the
        # prefetched rows for that call). We take just the names
        # into a list and slice in Python.
        return [p.name for p in obj.casework.persons.all()[:3]]


class UserPreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserPreference
        fields = ['notify_email', 'notify_inapp']
