"""
Contacts API viewset.

- Permission: `IsAdvocate` (Advocate group or staff).
- Soft-delete: DELETE sets `deleted_at` instead of removing the row.
  Contacts appear in historical casework narratives; we preserve
  provenance. `get_queryset` filters out soft-deleted rows by default.
- Audit log: every create / update / delete writes an `AuditLog` row
  with the actor, action, target, and request IP. Every retrieve
  writes a VIEWED row — contacts are always-private per the privacy
  model in CLAUDE.md, so access is the canonical paper trail.
"""

from django.utils import timezone

from rest_framework.response import Response

from cases.audit import changed_fields
from cases.models import AuditLog
from cases.permissions import IsAdvocate
from cases.viewsets import CaseModelViewSet

from .models import Contact
from .serializers import ContactSerializer


class ContactViewSet(CaseModelViewSet):
    audit_target = 'contact'
    queryset = Contact.objects.prefetch_related('persons')
    serializer_class = ContactSerializer
    filterset_fields = ['role']
    search_fields = ['name', 'email', 'notes']
    ordering_fields = ['name', 'created_at']
    permission_classes = [IsAdvocate]

    def get_queryset(self):
        # Deleted contacts are kept, and shown only in a list with
        # `?deleted=true`. They can be neither opened nor changed.
        # `id` keeps same-named contacts from moving between pages.
        qs = Contact.objects.prefetch_related('persons').order_by('name', 'id')
        if self.action == 'list' and self.request.query_params.get('deleted') == 'true':
            return qs
        return qs.filter(deleted_at__isnull=True)

    def is_private_row(self, instance):
        return True

    # --- Write hooks --------------------------------------------------------

    def perform_create(self, serializer):
        instance = serializer.save()
        self._audit(AuditLog.Action.EDITED, instance, 'created')

    def perform_update(self, serializer):
        fields = [f.name for f in Contact._meta.concrete_fields]
        before = {f: getattr(serializer.instance, f) for f in fields}
        instance = serializer.save()
        after = {f: getattr(instance, f) for f in fields}
        self._audit(AuditLog.Action.EDITED, instance, changed_fields(before, after))

    def perform_destroy(self, instance):
        # Soft-delete: mark tombstone instead of removing the row.
        instance.deleted_at = timezone.now()
        instance.save(update_fields=['deleted_at'])
        self._audit(AuditLog.Action.DELETED, instance, 'soft-deleted')

    def retrieve(self, request, *args, **kwargs):
        # Audit-log every detail view. Contacts are always-private; the
        # audit row is the only record of who looked at whom.
        instance = self.get_object()
        self._audit(AuditLog.Action.VIEWED, instance, '')
        return Response(self.get_serializer(instance).data)
