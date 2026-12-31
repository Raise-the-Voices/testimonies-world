"""What every editable viewset of the API shares."""

from django.db import transaction
from rest_framework import viewsets

from .audit import AuditMixin
from .throttles import WITH_ACTION_LIMITS


class CaseModelViewSet(AuditMixin, viewsets.ModelViewSet):
    """CRUD with an audit trail, limits per action and safe simultaneous edits."""

    throttle_classes = WITH_ACTION_LIMITS
    throttle_scopes = {
        'create': 'mutation',
        'update': 'mutation',
        'partial_update': 'mutation',
        'destroy': 'mutation',
    }

    def lock_row(self):
        """Hold the row until the edit is saved.

        A save writes every column. Without this, two people editing different
        fields at the same moment would undo each other's change.
        """
        model = self.get_queryset().model
        pk = self.kwargs[self.lookup_field]
        if str(pk).isdecimal():
            list(model.objects.select_for_update().filter(pk=pk).values_list('pk'))

    def update(self, request, *args, **kwargs):
        with transaction.atomic():
            self.lock_row()
            return super().update(request, *args, **kwargs)

    def create(self, request, *args, **kwargs):
        with transaction.atomic():
            return super().create(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        with transaction.atomic():
            return super().destroy(request, *args, **kwargs)
