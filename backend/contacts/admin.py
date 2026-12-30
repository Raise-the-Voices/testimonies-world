from django.contrib import admin

from cases.admin_access import AuditedAdminMixin

from .models import Contact


@admin.register(Contact)
class ContactAdmin(AuditedAdminMixin, admin.ModelAdmin):
    audit_target = 'contact'
    list_display = ['name', 'role', 'email', 'phone']
    list_filter = ['role']
    search_fields = ['name', 'email', 'notes']
    filter_horizontal = ['persons']
