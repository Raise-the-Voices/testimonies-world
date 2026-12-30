from django.contrib import admin

from .admin_access import (
    AuditedAdminMixin, LockedWhileSaving, MediaForm, PersonForm, ReportAdminForm, TierMixin,
)
from .models import (
    AuditLog,
    CaseCategory,
    DisappearanceFile,
    FamilyRelationship,
    Media,
    Person,
    PreApprovedEmail,
    Report,
)


class ReportInline(TierMixin, admin.TabularInline):
    model = Report
    form = ReportAdminForm
    extra = 0
    fields = ['source_type', 'source_attribution', 'date_start', 'narrative', 'is_private']
    show_change_link = True


class MediaInline(TierMixin, admin.TabularInline):
    model = Media
    form = MediaForm
    volunteers_see = {'visibility__in': ('public', 'restricted')}
    fk_name = 'person'
    extra = 0
    fields = ['media_type', 'visibility', 'description', 'file', 'url']


@admin.register(Person)
class PersonAdmin(LockedWhileSaving, TierMixin, AuditedAdminMixin, admin.ModelAdmin):
    audit_target = 'person'
    form = PersonForm
    list_display = ['name', 'country', 'current_status', 'medical_status',
                    'quality_tier', 'authoritative_source', 'is_published', 'updated_at']
    list_filter = ['current_status', 'medical_status', 'quality_tier',
                   'is_published', 'country', 'categories', 'authoritative_source']
    search_fields = ['name', 'legal_name', 'aliases', 'country',
                     'summary_narrative', 'authoritative_source',
                     'public_reference']
    filter_horizontal = ['categories']
    inlines = [ReportInline, MediaInline]
    readonly_fields = ['created_at', 'updated_at']
    fieldsets = [
        ('Identity', {
            'fields': ['name', 'legal_name', 'aliases', 'country',
                       'ethnicity', 'gender', 'date_of_birth', 'profile_image']
        }),
        ('What the family allows us to publish', {
            'fields': ['consent_documentation', 'consent_public_publication',
                       'public_identity_level', 'public_location_level',
                       'photograph_public', 'information_restricted_from_publication',
                       'public_summary'],
            'description': 'Record the answers as they were given. The public site follows '
                           'them as soon as you save. Leave a question blank when '
                           'nobody asked it yet. Published testimonials about this person '
                           'stay public unless the answer to publication is "no": '
                           'check them too.'
        }),
        ('Status', {
            'fields': ['current_status', 'medical_status', 'medical_notes']
        }),
        ('Location', {
            'fields': ['rough_location', 'precise_location', 'last_known_date']
        }),
        ('Narrative', {
            'fields': ['summary_narrative']
        }),
        ('Source', {
            'fields': ['authoritative_source', 'authoritative_url'],
            'description': 'For cases imported from external databases'
        }),
        ('Classification', {
            'fields': ['categories', 'quality_tier', 'is_published']
        }),
        ('Case reference', {
            'fields': ['public_reference'],
            'description': 'Public citable identifier printed on the case card '
                           '(e.g. ED-2026-0042). Leave blank until the reference '
                           'is assigned; blank means the case has no citable '
                           'reference yet.'
        }),
        ('Meta', {
            'fields': ['created_by', 'created_at', 'updated_at'],
            'classes': ['collapse']
        }),
    ]

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(Report)
class ReportAdmin(LockedWhileSaving, TierMixin, AuditedAdminMixin, admin.ModelAdmin):
    audit_target = 'report'
    form = ReportAdminForm
    list_display = ['person', 'source_type', 'date_start', 'is_private', 'created_at']
    list_filter = ['source_type', 'is_private', 'date_start']
    search_fields = ['person__name', 'narrative', 'source_attribution']
    raw_id_fields = ['person']
    readonly_fields = ['created_at', 'updated_at']

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(Media)
class MediaAdmin(LockedWhileSaving, TierMixin, AuditedAdminMixin, admin.ModelAdmin):
    audit_target = 'media'
    form = MediaForm
    volunteers_see = {'visibility__in': ('public', 'restricted')}
    list_display = ['__str__', 'media_type', 'visibility', 'created_at']
    list_filter = ['media_type', 'visibility']
    raw_id_fields = ['person', 'report']


@admin.register(CaseCategory)
class CaseCategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'description']


@admin.register(FamilyRelationship)
class FamilyRelationshipAdmin(AuditedAdminMixin, admin.ModelAdmin):
    audit_target = 'relationship'
    list_display = ['person_a', 'relationship_type', 'person_b']
    raw_id_fields = ['person_a', 'person_b']


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ['timestamp', 'user', 'action', 'target_type', 'target_id']
    list_filter = ['action', 'target_type']
    readonly_fields = ['user', 'action', 'target_type', 'target_id',
                       'details', 'ip_address', 'timestamp']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DisappearanceFile)
class DisappearanceFileAdmin(AuditedAdminMixin, admin.ModelAdmin):
    audit_target = 'disappearance_file'
    list_display = ['person', 'disappearance_date', 'family_consent', 'updated_at']
    list_filter = ['family_consent', 'perpetrator_type']
    search_fields = ['person__name', 'given_names', 'family_names']
    raw_id_fields = ['person']
    readonly_fields = ['updated_by', 'created_at', 'updated_at']


@admin.register(PreApprovedEmail)
class PreApprovedEmailAdmin(admin.ModelAdmin):
    """Operator UI for the Google OAuth allow-list (M2).

    Admins add an entry before inviting a new volunteer / advocate /
    partner to log in via Google OAuth. The custom SocialAccountAdapter
    looks this table up on every OAuth callback — case-insensitive.
    """
    list_display = ['email', 'added_by', 'added_at']
    search_fields = ['email', 'note']
    readonly_fields = ['added_at']

    def save_model(self, request, obj, form, change):
        if not change:
            obj.added_by = request.user
        super().save_model(request, obj, form, change)
