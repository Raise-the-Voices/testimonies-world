"""UN Working Group files, at /api/disappearance-files/<person id>/.

One private file per disappearance case. The team answers the questions of the
UN's own form; once every required answer is there the filled Word form can be
downloaded. Nothing is sent from here: a person reviews and emails it.
"""

import re
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from cases.models import AuditLog, DatePrecision, DisappearanceFile, Person
from cases.permissions import IsAdvocateRole

from .form import build_document, printed_text
from .serializers import DisappearanceFileSerializer

# "Three months preceding receipt of the report" — the UN urgent procedure
URGENT_WINDOW = timedelta(days=92)

OPEN_STATUSES = [
    Person.Status.DISAPPEARED, Person.Status.ONGOING_ENFORCED_DISAPPEARANCE,
]
ENDED_STATUSES = [
    Person.Status.RELEASED, Person.Status.DECEASED, Person.Status.FOUND_ALIVE,
    Person.Status.FOUND_DEAD, Person.Status.CASE_CLOSED,
]

ARABIC_SCRIPT = re.compile('[\u0600-\u06ff]')

SUBMITTER_FIELDS = [
    'submitter_role', 'submitter_given_name', 'submitter_family_name',
    'submitter_relationship', 'submitter_contact', 'organization_name',
    'organization_contact',
]


def _legal_steps(report):
    """The complaints recorded on a report, as one line of text."""
    steps = []
    if report.legal_fir_filed == 'yes' or report.fir_number:
        steps.append(' '.join(filter(None, (
            'Police report (FIR)', report.fir_number,
            report.police_station and f'at {report.police_station}',
        ))))
    if report.legal_court_case == 'yes' or report.case_number:
        steps.append(' '.join(filter(None, (
            'Court case', report.case_number,
            report.court_name and f'before {report.court_name}',
        ))))
    if report.legal_commission_complaint == 'yes':
        steps.append('Complaint to a commission')
    if steps and report.current_legal_status:
        steps.append(f'Status: {report.current_legal_status}')
    return '. '.join(steps)


# Kept out of openapi.yml: nothing outside this app should build on these routes
@extend_schema(exclude=True)
class DisappearanceFileViewSet(viewsets.ViewSet):
    """UN Working Group files, addressed by person id.

    Every disappearance case is listed even before anyone has opened its file;
    the row is created on the first save.
    """
    permission_classes = [IsAdvocateRole]

    def get_queryset(self):
        in_scope = Person.objects.filter(
            Q(current_status__in=OPEN_STATUSES)
            | Q(categories__name='Enforced disappearance')
            | Q(reports__case_types__icontains='enforced_disappearance')
            | Q(disappearance_file__isnull=False)
        ).values('pk')
        return (
            Person.objects.filter(pk__in=in_scope)
            .select_related('disappearance_file')
            .prefetch_related('reports')
        )

    def list(self, request):
        rows = [self._summary(person) for person in self.get_queryset()]
        rows.sort(key=lambda r: (not r['urgent'], len(r['missing']), r['name'].lower()))
        return Response(rows)

    def retrieve(self, request, pk=None):
        person = self._get_person(pk)
        self._log(request, person, AuditLog.Action.VIEWED)
        return Response(self._detail(person))

    @transaction.atomic
    def partial_update(self, request, pk=None):
        person = self._get_person(pk)
        record, _ = DisappearanceFile.objects.get_or_create(person=person)
        serializer = DisappearanceFileSerializer(record, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save(updated_by=request.user)
        # Field names only: the audit log must not hold the private values
        self._log(request, person, AuditLog.Action.EDITED,
                  ', '.join(sorted(serializer.validated_data)))
        return Response(self._detail(self._get_person(pk)))

    @action(detail=True, methods=['get'])
    def document(self, request, pk=None):
        """The filled-in UN form, only once every required answer is there."""
        person = self._get_person(pk)
        record = self._record(person)
        if not record.is_ready:
            return Response(
                {'detail': 'This file is not ready.', 'missing': record.missing_items()},
                status=409,
            )
        content = build_document(record)
        self._log(request, person, AuditLog.Action.DOWNLOADED)
        response = HttpResponse(content, content_type=(
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        ))
        # No name in the file name: it shows up in downloads and mail previews
        response['Content-Disposition'] = f'attachment; filename="UN-form-case-{person.pk}.docx"'
        response['Cache-Control'] = 'no-store'
        return response

    def _get_person(self, pk):
        if not str(pk).isdigit():
            pk = None
        return get_object_or_404(self.get_queryset(), pk=pk)

    def _client_ip(self, request):
        forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
        if forwarded:
            return forwarded.split(',')[0].strip()
        return request.META.get('REMOTE_ADDR')

    def _log(self, request, person, action, details=''):
        AuditLog.objects.create(
            user=request.user, action=action, target_type='disappearance_file',
            target_id=person.pk, details=details, ip_address=self._client_ip(request),
        )

    def _record(self, person):
        return getattr(person, 'disappearance_file', None) or DisappearanceFile(person=person)

    def _suggestions(self, person):
        """Values already on the case, for the team to check and accept."""
        reports = list(person.reports.all())

        def first(*values):
            return next((value for value in values if value), None)

        def from_reports(*fields):
            return first(*(getattr(r, field) for field in fields for r in reports))

        return {
            'given_names': person.legal_name or person.name,
            'aliases': person.aliases,
            'gender': person.gender,
            'date_of_birth': person.date_of_birth,
            'age': person.age_at_incident,
            'occupation': person.occupation,
            'disappearance_date': first(
                from_reports('date_of_abduction', 'incident_date'),
                person.last_known_date,
                min((r.date_start for r in reports if r.date_start), default=None),
            ),
            'disappearance_place': first(
                from_reports('place_of_abduction', 'last_known_location'),
                person.precise_location, person.rough_location,
                from_reports('precise_location', 'rough_location'),
            ),
            'circumstances': first(
                person.summary_narrative, *(r.narrative for r in reversed(reports)),
            ),
            'perpetrator_details': from_reports('abductors'),
            'complaints': '\n'.join(filter(None, map(_legal_steps, reports))),
        }

    def _summary(self, person):
        record = self._record(person)
        date = record.disappearance_date or self._suggestions(person)['disappearance_date']
        name = record.full_name or person.name

        warnings = []
        if person.current_status in ENDED_STATUSES:
            warnings.append(
                f'Case status is "{person.get_current_status_display()}". '
                'Ask the lawyer before submitting.'
            )
        if not record.date_is_approximate and any(
            r.incident_date_precision == DatePrecision.APPROXIMATE
            for r in person.reports.all()
        ):
            warnings.append('A report marks the date of the incident as approximate.')
        if len(name.split()) < 2:
            warnings.append('The name is a single word. The UN asks for the full name.')
        if record.perpetrator_type == DisappearanceFile.PerpetratorType.NON_STATE:
            warnings.append('Non-State actor: the UN has a different form for this case, so there is no download here.')
        if ARABIC_SCRIPT.search(printed_text(record)):
            warnings.append(
                'Some answers are in Arabic script. The UN accepts English, French or Spanish.'
            )
        if not record.missing_items() and not record.keep_name_confidential:
            warnings.append('Not answered: should the name stay out of public UN reports?')
        if record.family_consent == DisappearanceFile.YesNo.NO:
            warnings.append('The family refused. This is their answer, not a missing one. Do not submit this case.')

        # A reason this case is not sent, which is not a missing answer
        blocker = ''
        if record.family_consent == DisappearanceFile.YesNo.NO:
            blocker = 'family_refused'
        elif record.perpetrator_type == DisappearanceFile.PerpetratorType.NON_STATE:
            blocker = 'non_state'

        return {
            'person_id': person.pk,
            'name': person.name,
            'country': person.country,
            'current_status': person.current_status,
            'missing': record.missing_items(),
            'missing_fields': record.missing_fields(),
            'missing_groups': record.missing_groups(),
            'ready': record.is_ready,
            'blocker': blocker,
            'warnings': warnings,
            'urgent': bool(date and date >= timezone.localdate() - URGENT_WINDOW),
        }

    def _detail(self, person):
        return {
            **self._summary(person),
            'suggestions': self._suggestions(person),
            # Usually the same organization submits every case
            'last_submitter': (
                DisappearanceFile.objects.exclude(person=person)
                .filter(submitter_role=DisappearanceFile.SubmitterRole.ORGANIZATION)
                .order_by('-updated_at').values(*SUBMITTER_FIELDS).first()
            ),
            'file': DisappearanceFileSerializer(self._record(person)).data,
        }
