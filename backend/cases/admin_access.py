"""The same access rules and audit trail in the Django admin as in the API."""

from django import forms

from . import audit
from .files import _lock_person, check_item, check_portrait, lock_case_of
from .models import AuditLog, Media, Person, Report
from .publication import FAMILY_ANSWERS
from .roles import admin_is_volunteer
from .serializers import INTERNAL_REPORT_FIELDS


class TierMixin:
    """Staff who are only in the Volunteer group work as volunteers here.
    Set `volunteers_see` to a filter for the rows, for admins and inlines."""

    volunteers_see = {}

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.filter(**self.volunteers_see) if admin_is_volunteer(request.user) else qs

    def get_exclude(self, request, obj=None):
        excluded = tuple(super().get_exclude(request, obj) or ())
        if admin_is_volunteer(request.user) and self.model._meta.model_name == 'report':
            excluded += tuple(INTERNAL_REPORT_FIELDS)
        return excluded or None

    def get_readonly_fields(self, request, obj=None):
        fields = tuple(super().get_readonly_fields(request, obj))
        if admin_is_volunteer(request.user) and self.model is Person:
            fields += ('is_published',)
            if obj:  # new answers can be recorded with a new case
                fields += FAMILY_ANSWERS
        if admin_is_volunteer(request.user) and self.model is Report:
            fields += ('qc_review_decision',)
        return fields


class AuditedAdminMixin:
    """Reading and changing records here is logged like in the API."""

    audit_target = ''

    def changelist_view(self, request, extra_context=None):
        response = super().changelist_view(request, extra_context)
        changelist = (getattr(response, 'context_data', None) or {}).get('cl')
        ids = [str(row.pk) for row in changelist.result_list] if changelist else []
        if ids:
            audit.record(request, AuditLog.Action.VIEWED, self.audit_target, 0,
                         f'admin list: {", ".join(ids)}')
        return response

    def change_view(self, request, object_id, form_url='', extra_context=None):
        response = super().change_view(request, object_id, form_url, extra_context)
        if request.method == 'GET' and response.status_code == 200:
            audit.record(request, AuditLog.Action.VIEWED, self.audit_target,
                         int(object_id), 'admin')
        return response

    def log_addition(self, request, obj, message):
        self._log(request, AuditLog.Action.EDITED, obj, 'created')
        return super().log_addition(request, obj, message)

    def log_change(self, request, obj, message):
        self._log(request, AuditLog.Action.EDITED, obj, str(message))
        return super().log_change(request, obj, message)

    def log_deletions(self, request, queryset):
        for obj in queryset:
            self._log(request, AuditLog.Action.DELETED, obj, audit.contents(obj))
        return super().log_deletions(request, queryset)

    def _log(self, request, action, obj, details):
        audit.record(request, action, self.audit_target, obj.pk, f'admin: {details}')


def _lines_as_stored(value):
    """A browser sends every line break as CR LF; the API stores LF."""
    return value.replace('\r\n', '\n') if isinstance(value, str) else value


class StaleSafeForm(forms.ModelForm):
    """Refuses a save made from a page that is out of date.

    A form sends every field back. After somebody else changed one of the
    `guarded` answers, saving would put the old answer back, and files that were
    taken off the site would be published again. The page carries the answer it
    showed; when that is no longer the stored one, nothing is saved.
    """

    guarded: tuple = ()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in self.guarded:
            if name in self.fields:
                self.fields[name].show_hidden_initial = True

    def clean(self):
        data = super().clean()
        if not self.instance.pk:
            return data
        for name in self.guarded:
            field = self.fields.get(name)
            if field is None or field.disabled:
                continue
            bound = self[name]
            key = bound.html_initial_name
            if key not in self.data:
                continue  # a page from before this check
            shown = field.hidden_widget().value_from_datadict(self.data, self.files, key)
            # The page sent the value as a form field reads it (trimmed), so the
            # stored one is read the same way before they are compared.
            stored = field.to_python(_lines_as_stored(bound.initial))
            if field.has_changed(stored, _lines_as_stored(shown)):
                self.add_error(name, 'Somebody else changed this while the page was open. '
                                     'Open the page again and make your change again.')
        return data


class LockedWhileSaving:
    """The case, then the row, are locked while a change is saved, in the order
    the API uses. The record is read again once nobody else can change it."""

    def get_object(self, request, object_id, from_field=None):
        found = super().get_object(request, object_id, from_field)
        if found is None or request.method != 'POST':
            return found
        if isinstance(found, Media):
            lock_case_of(found)
        else:
            _lock_person(getattr(found, 'person_id', None) or found.pk)
        return super().get_object(request, object_id, from_field)


class ReportAdminForm(StaleSafeForm):
    guarded = ('is_private', 'qc_review_decision')

    class Meta:
        model = Report
        fields = '__all__'


class MediaForm(StaleSafeForm):
    """Stored evidence stays as it is; a new file is a new item."""

    guarded = ('visibility',)

    class Meta:
        model = Media
        fields = '__all__'
        help_texts = {
            'visibility':
                'Public shows the file on the site. Only photos are cleaned: the public '
                'copy of a photo has no place, device or author data. Videos and '
                'documents are published exactly as uploaded, and can contain the '
                'place, the author and the device.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.file and 'file' in self.fields:
            self.fields['file'].disabled = True

    def clean(self):
        data = super().clean()
        if not self.errors:
            check_item(self.instance if self.instance.pk else None,
                       data.get('visibility'),
                       data.get('file') if 'file' in self.changed_data else None)
        return data


class PersonForm(StaleSafeForm):
    guarded = (*FAMILY_ANSWERS, 'is_published')

    class Meta:
        model = Person
        fields = '__all__'
        help_texts = {
            'consent_documentation': 'May we keep a record of this case?',
            'consent_public_publication':
                'May the case be on the public site? "No" takes the whole case and its '
                'files off the site at once. Blank and "Pending" do not.',
            'public_identity_level':
                'Partial shows "Ahmed A." and hides other names, date of birth, family, '
                'photos of evidence and free text. Anonymous also hides the portrait, '
                'the age and the occupation. Blank shows the full name.',
            'public_location_level':
                'The most exact place the public may see. "Do not disclose" hides the '
                'country too. Blank shows the general area and the place of an abduction.',
            'photograph_public':
                '"No" and "Pending" hide the portrait and all photos and videos. '
                'Blank shows them.',
            'information_restricted_from_publication':
                'Anything else the family does not want published, one item a line. A line '
                'with the word "name", "location" or "photo" hides that item. Any text '
                'here also hides the narrative and the text of the reports.',
            'public_summary':
                'Text that may be published. It replaces the narrative when something '
                'above is withheld.',
        }

    def clean_profile_image(self):
        image = self.cleaned_data.get('profile_image')
        if image and 'profile_image' in self.changed_data:
            check_portrait(image)
        return image
