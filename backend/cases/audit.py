"""The one place that writes the audit log, and the visitor's address for it."""

from ipaddress import ip_address

from django.conf import settings
from django.db.models import Q

from .models import AuditLog, FamilyRelationship, Media, Person, Report


def _valid_ip(value):
    try:
        return str(ip_address(value.strip()))
    except (AttributeError, ValueError):
        return None


def client_ip(request):
    """The visitor's address as our own proxies saw it, or None.

    Each proxy appends the address it was called from, so the entry is
    counted from the right: anything the visitor put in the header himself
    ends up further left and is never read.
    """
    hops = request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')
    # Fewer entries than proxies: the request did not come through them.
    if 0 < settings.TRUSTED_PROXY_COUNT <= len(hops):
        found = _valid_ip(hops[-settings.TRUSTED_PROXY_COUNT])
        if found:
            return found
    return _valid_ip(request.META.get('REMOTE_ADDR'))


def record(request, action, target_type, target_id, details=''):
    """Write one audit row. The address of an anonymous visitor is not kept."""
    user = request.user if request.user.is_authenticated else None
    return AuditLog.objects.create(
        user=user, action=action, target_type=target_type, target_id=target_id,
        details=details, ip_address=client_ip(request) if user else None,
    )


def changed_fields(before, after):
    """'updated fields: a, b' for two {field: value} snapshots."""
    changed = [name for name in before if str(before[name]) != str(after[name])]
    return f'updated fields: {", ".join(changed) or "(none)"}'


class AuditMixin:
    """For viewsets. Set `audit_target` to the target_type of the rows."""

    audit_target = ''

    def _audit(self, action, instance, details=''):
        record(self.request, action, self.audit_target, instance.pk, details)

    def is_private_row(self, instance) -> bool:
        """Whether reading this row in a list belongs in the audit log."""
        return False

    def paginate_queryset(self, queryset):
        page = super().paginate_queryset(queryset)
        if self.action == 'list' and page:
            ids = [str(row.pk) for row in page if self.is_private_row(row)]
            if ids:
                record(self.request, AuditLog.Action.VIEWED, self.audit_target, 0,
                       f'list: {", ".join(ids)}')
        return page


def contents_of_case(person):
    """What goes when a case is deleted. Counts everything, also what the
    person deleting it may not see."""
    from .files import stored_names

    media = Media.objects.filter(Q(person=person) | Q(report__person=person)).order_by('pk')
    files = [name for item in media for name in stored_names(item)]
    files += [name for name in (
        person.profile_image.name if person.profile_image else '',
        person.profile_image_original) if name]
    reports = list(person.reports.order_by('pk').values_list('pk', flat=True))
    media_ids = [item.pk for item in media]
    links = FamilyRelationship.objects.filter(Q(person_a=person) | Q(person_b=person)).count()
    return (
        f'name={person.name}; country={person.country}; '
        f'reports={len(reports)} {reports}; media={len(media_ids)} {media_ids}; '
        f'relationships={links}; files={files}'
    )


def contents_of_report(report):
    from .files import stored_names

    media = list(report.media_files.order_by('pk'))
    files = [name for item in media for name in stored_names(item)]
    return (f'person_id={report.person_id}; media={[m.pk for m in media]}; files={files}')


def contents(obj):
    """What is deleted together with this row."""
    if isinstance(obj, Person):
        return contents_of_case(obj)
    if isinstance(obj, Report):
        return contents_of_report(obj)
    if isinstance(obj, Media):
        from .files import stored_names
        return f'person_id={obj.person_id}; report_id={obj.report_id}; files={stored_names(obj)}'
    return ''


def add_target_labels(request, rows):
    """Set `target_label` on audit rows: the name of the person each one is
    about, as this request may read it, or ''. One query per kind of target."""
    from . import visibility
    from .publication import Publication

    rows = list(rows)
    wanted = {}
    for row in rows:
        wanted.setdefault(row.target_type, set()).add(row.target_id)

    named = {}
    for person in visibility.visible_persons(request).filter(pk__in=wanted.get('person', ())):
        named['person', person.pk] = person
    for report in (visibility.visible_reports(request).select_related('person')
                   .filter(pk__in=wanted.get('report', ()))):
        named['report', report.pk] = report.person
    for media in (visibility.visible_media(request).select_related('person', 'report__person')
                  .filter(pk__in=wanted.get('media', ()))):
        named['media', media.pk] = media.person or (media.report and media.report.person)

    team = visibility.can_view_private(request)
    for row in rows:
        person = named.get((row.target_type, row.target_id))
        if person is None:
            row.target_label = ''
        else:
            row.target_label = person.name if team else Publication(person).display_name
    return rows
