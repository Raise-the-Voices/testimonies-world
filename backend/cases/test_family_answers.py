"""Who may make a family's answers less strict, and what the lists reveal."""

from django.contrib.auth.models import Permission
from rest_framework.test import APIClient

from cases.countries import normalize_country
from cases.models import (
    AuditLog, FamilyRelationship, Media, Person, Report, Source, Testimonial,
)
from cases.publication import FAMILY_ANSWERS
from cases.test_publication import SECRETS, make_case, user
from testimonies.test_base import BaseTestCase

STRICT = {
    'consent_documentation': 'no', 'consent_public_publication': 'no',
    'public_identity_level': 'anonymous', 'public_location_level': 'province',
    'photograph_public': 'no', 'information_restricted_from_publication': 'his work\nlocation',
}
LOOSER = {
    'consent_documentation': 'yes', 'consent_public_publication': 'pending',
    'public_identity_level': 'partial', 'public_location_level': 'district',
    'photograph_public': 'yes', 'information_restricted_from_publication': 'location',
}


class LooseningTests(BaseTestCase):
    def setUp(self):
        self.client = APIClient()
        self.volunteer, self.advocate = user('vol', 'Volunteer'), user('adv', 'Advocate')
        self.staff = user('boss', is_staff=True, is_superuser=True)
        self.client.force_login(self.volunteer)

    def patch(self, row, **values):
        kind = 'persons' if isinstance(row, Person) else 'reports'
        return self.client.patch(f'/api/{kind}/{row.pk}/', values, format='json')

    def test_a_volunteer_cannot_loosen_any_answer(self):
        self.assertEqual(set(STRICT), set(FAMILY_ANSWERS))
        case = make_case(**STRICT)
        for field, value in LOOSER.items():
            for loose in (value, ''):
                with self.subTest(field=field, value=loose):
                    response = self.patch(case, **{field: loose})
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(list(response.json()), [field])
        self.assertEqual(self.patch(case, **STRICT, occupation='Baker').status_code, 200)
        for account in (self.advocate, self.staff):
            case = make_case(**STRICT)
            self.client.force_login(account)
            self.assertEqual(self.patch(case, **LOOSER).status_code, 200)

    def test_a_volunteer_records_and_tightens(self):
        response = self.client.post('/api/persons/', {
            'name': 'New Case', 'country': 'Freedonia', **LOOSER}, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        case = Person.objects.get(pk=response.json()['id'])
        tighter = {**STRICT, 'information_restricted_from_publication': 'location\nher name'}
        self.assertEqual(self.patch(case, **tighter).status_code, 200)
        case.refresh_from_db()
        self.assertEqual({f: getattr(case, f) for f in tighter}, tighter)

    def test_the_review_decision_of_a_report(self):
        report = Report.objects.create(person=make_case(), narrative='n',
                                       created_by=self.volunteer,
                                       qc_review_decision='do_not_publish')
        for value in ('internal_only', 'approved', ''):
            self.assertEqual(self.patch(report, qc_review_decision=value).status_code, 400)
        self.assertEqual(self.patch(
            report, qc_review_decision='do_not_publish', narrative='m').status_code, 200)
        self.client.force_login(self.advocate)
        self.assertEqual(self.patch(report, qc_review_decision='approved').status_code, 200)
        self.client.force_login(self.volunteer)
        self.assertEqual(self.patch(report, qc_review_decision='internal_only').status_code, 200)

    def test_a_private_report_stays_private_for_a_volunteer(self):
        report = Report.objects.create(person=make_case(), narrative='n',
                                       created_by=self.volunteer, is_private=True)
        response = self.patch(report, is_private=False)
        self.assertEqual(response.status_code, 400)
        self.assertIn('is_private', response.json())
        report.refresh_from_db()
        self.assertTrue(report.is_private)
        # Saving the same value, or any other field, still works.
        self.assertEqual(self.patch(report, is_private=True, narrative='m').status_code, 200)
        # A volunteer may make a report private, and an advocate may undo it.
        public = Report.objects.create(person=report.person, narrative='n',
                                       created_by=self.volunteer, is_private=False)
        self.assertEqual(self.patch(public, is_private=True).status_code, 200)
        self.client.force_login(self.advocate)
        self.assertEqual(self.patch(report, is_private=False).status_code, 200)

    def test_the_audit_log_names_the_changed_fields(self):
        case = make_case()
        self.patch(case, photograph_public='no', occupation='Baker', name=case.name)
        details = AuditLog.objects.get(action='edited', target_id=case.pk).details
        self.assertIn('photograph_public', details)
        self.assertIn('occupation', details)
        self.assertNotIn('name', details.replace('public_identity', ''))
        self.assertNotIn('Baker', details)

    def test_the_admin_form(self):
        case = make_case(**STRICT)
        clerk = user('clerk', 'Volunteer', is_staff=True)
        clerk.user_permissions.set(Permission.objects.filter(
            content_type__app_label='cases', codename__regex='^(view|change)_(person|report)$'))
        lead = user('lead', 'Advocate', is_staff=True)
        lead.user_permissions.set(clerk.user_permissions.all())
        url = f'/admin/cases/person/{case.pk}/change/'
        for account, offered in ((self.staff, True), (lead, True), (clerk, False)):
            self.client.force_login(account)
            page = self.client.get(url)
            for field in FAMILY_ANSWERS:
                with self.subTest(account=account.username, field=field):
                    self.assertEqual(f'name="{field}"' in page.content.decode(), offered)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(url), 'takes the whole case and its')


class HiddenValuesTests(BaseTestCase):
    """A visitor must not find, sort or list by what is withheld."""

    def setUp(self):
        self.client = APIClient()
        self.case = make_case(public_identity_level='anonymous',
                              public_location_level='do_not_disclose', photograph_public='no')
        self.draft = make_case(name='Draft Zahrawi', is_published=False)
        self.open = make_case(name='Open Person', country='Sylvania', province='', district='',
                              rough_location='', occupation='', aliases='', legal_name='',
                              date_of_birth=None, summary_narrative='', consent_public_publication='')
        for person in (self.case, self.draft, self.open):
            report = Report.objects.create(
                person=person, narrative='canaryword was taken',
                source_attribution='canarysource')
            Source.objects.create(report=report, source_attribution='canarysource')
            Media.objects.create(person=person, media_type='document', visibility='public',
                                 url='https://a.example/x', description=f'canary {person.name}')
        FamilyRelationship.objects.create(
            person_a=self.case, person_b=self.open, relationship_type='parent')

    def paths(self):
        report = self.case.reports.get()
        media = self.case.media_files.get()
        lists = ['persons', 'reports', 'media', 'sources', 'relationships', 'categories',
                 'testimonials', 'testimonial-tags', 'activity', 'dashboard']
        return [f'/api/{name}/' for name in lists] + [
            '/api/', '/api/persons/countries/', '/api/persons/statistics/',
            '/api/persons/watchdog/', '/api/persons/attention/',
            f'/api/persons/{self.case.pk}/', f'/api/persons/{self.draft.pk}/',
            f'/api/persons/{self.case.pk}/related/', f'/api/reports/{report.pk}/',
            f'/api/reports/{self.draft.reports.get().pk}/', f'/api/media/{media.pk}/',
            '/api/contacts/', '/api/casework/', '/api/audit-logs/', '/api/unknown/']

    def test_no_page_and_no_answer_has_a_withheld_value(self):
        browser = 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'
        for account in (None, user('member')):
            self.client.logout()
            if account:
                self.client.force_login(account)
            for path in self.paths():
                for accept in ('text/html', browser, 'application/json'):
                    with self.subTest(path=path, accept=accept, account=account):
                        response = self.client.get(path, HTTP_ACCEPT=accept)
                        self.assertLess(response.status_code, 500)
                        body = response.content.decode()
                        for secret in (*SECRETS, 'Draft'):
                            self.assertNotIn(secret, body)
                        if accept != 'text/html':
                            self.assertIn('json', response['Content-Type'])

    def test_the_documentation_pages_work(self):
        self.client.force_login(user('boss', is_staff=True, is_superuser=True))
        for path in ('/api/schema/', '/api/schema/swagger-ui/', '/api/schema/redoc/'):
            self.assertEqual(self.client.get(path, HTTP_ACCEPT='text/html,*/*').status_code, 200)

    def test_report_search_uses_only_text_a_visitor_can_read(self):
        def found(term):
            return {r['person'] for r in self.client.get(
                f'/api/reports/?search={term}').json()['results']}

        for term in ('canaryword', 'canarysource'):
            self.assertEqual(found(term), {self.open.pk})
        self.assertEqual(self.client.get('/api/reports/').json()['count'], 2)
        self.client.force_login(user('vol', 'Volunteer'))
        self.assertEqual(found('canaryword'), {self.case.pk, self.draft.pk, self.open.pk})

    def test_lists_ignore_an_order_by_hidden_columns(self):
        for text in ('b', 'c', 'a'):
            Media.objects.create(person=self.open, media_type='document', visibility='public',
                                 url='https://a.example/x', description=text)
        def order(path, field):
            return [r['id'] for r in self.client.get(f'{path}?ordering={field}').json()['results']]

        for path, fields in (
            ('/api/media/', ('description', 'person', 'original_name', 'uploaded_by')),
            ('/api/sources/', ('source_attribution', 'reporter_name')),
            ('/api/reports/', ('narrative', 'person__name', 'reporter_name')),
            ('/api/relationships/', ('notes', 'person_a')),
        ):
            for field in fields:
                with self.subTest(path=path, field=field):
                    self.assertEqual(order(path, field), order(path, f'-{field}'))
        self.assertEqual(order('/api/media/', 'created_at'),
                         order('/api/media/', '-created_at')[::-1])

    def test_testimonials_are_ordered_by_two_dates(self):
        for number, name in enumerate(('b', 'a', 'c')):
            Testimonial.objects.create(
                title=name, slug=name, status='published',
                incident_date=f'2026-01-0{number + 1}', published_at=f'2026-02-0{number + 1}T00:00Z')

        def titles(field):
            return [t['title'] for t in self.client.get(
                f'/api/testimonials/?ordering={field}').json()['results']]

        self.assertEqual(titles('published_at'), ['b', 'a', 'c'])
        self.assertEqual(titles('-incident_date'), ['c', 'a', 'b'])
        self.assertEqual(titles('title'), titles('-title'))

    def test_media_text_of_a_case_that_withholds_something(self):
        careful = make_case(information_restricted_from_publication='his work')
        report = Report.objects.create(person=careful, narrative='n')
        for link in ({'person': careful}, {'report': report}):
            media = Media.objects.create(media_type='document', visibility='public',
                                         url='https://a.example/x', description='canary', **link)
            data = self.client.get(f'/api/media/{media.pk}/').json()
            self.assertEqual(data['description'], '')
        items = self.client.get('/api/media/').json()['results']
        self.assertEqual(sorted(m['description'] for m in items), ['', '', 'canary Open Person'])

    def test_a_testimonial_linked_through_a_report(self):
        testimonial = Testimonial.objects.create(
            title='t', slug='t', status='published',
            report=self.open.reports.get())
        url = f'/api/testimonials/{testimonial.pk}/'
        self.assertEqual(self.client.get('/api/testimonials/').json()['count'], 1)
        self.open.consent_public_publication = 'no'
        self.open.save()
        self.assertEqual(self.client.get('/api/testimonials/').json()['count'], 0)
        self.assertEqual(self.client.get(url).status_code, 404)


class CountryNameTests(BaseTestCase):
    def test_only_clear_names_are_changed(self):
        for typed, expected in (
            ('PAKISTAN', 'Pakistan'), (' saudi  arabia ', 'Saudi Arabia'), ('IRAN', 'Iran'),
            ('BOSNIA AND HERZEGOVINA', 'Bosnia and Herzegovina'), ('guinea-bissau', 'Guinea-Bissau'),
            ('SRI LANKA', 'Sri Lanka'), ('united states', 'USA'), ('new zealand', 'New Zealand'),
            ("côte d'ivoire", "Côte d'Ivoire"), ('CÔTE D’IVOIRE', "Côte d'Ivoire"),
            ("PEOPLE'S REPUBLIC OF CHINA", "People's Republic of China"),
        ):
            self.assertEqual(normalize_country(typed), expected)
        for typed in ('DR Congo', 'dr congo', 'KSA', 'ksa', 'PRC', 'UAE', 'Palestine (OPT)',
                      'PALESTINE (OPT)', 'OPT', "People's Republic of China", 'McCarthy Land',
                      'P.R. CHINA', 'Congo DRC', 'IRAQ/KRG', 'IRAQ KRG', 'Côte d\'Ivoire', ''):
            self.assertIn(normalize_country(typed), (typed, 'China'))
            self.assertEqual(normalize_country(normalize_country(typed)), normalize_country(typed))
