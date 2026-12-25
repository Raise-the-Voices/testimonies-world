import io
import json
import zipfile
from pathlib import Path
from datetime import timedelta
from xml.etree import ElementTree

from django.utils import timezone
from rest_framework.test import APIClient

from cases.models import (
    AuditLog,
    CaseCategory,
    DisappearanceFile,
    Person,
    Report,
)
from cases.tests import make_user
from testimonies.test_base import BaseTestCase

from .form import BODY, TEMPLATE, TOKEN, form_values

COMPLETE = {
    'given_names': 'Test', 'family_names': 'Person', 'disappearance_date': '2020-01-02',
    'disappearance_place': 'Main street, City', 'seen_after': 'yes',
    'last_seen_date': 'March 2020', 'last_seen_place': 'Central prison',
    'perpetrator_type': 'state', 'perpetrator_details': 'Police',
    'complaints': 'Asked at the station', 'submitter_role': 'organization',
    'submitter_given_name': 'A. Worker', 'submitter_contact': 'a@example.com',
    'organization_name': 'An NGO', 'family_consent': 'yes',
    'consent_given_by': 'Mother', 'can_follow_up': 'yes', 'keep_name_confidential': 'yes',
}
OPTIONAL = {'family_names', 'keep_name_confidential'}


class DisappearanceFileTests(BaseTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.no_role = make_user('norole')
        cls.volunteer = make_user('vol', in_group='Volunteer')
        cls.advocate = make_user('adv', in_group='Advocate')
        cls.staff = make_user('root', is_staff=True)
        cls.person = Person.objects.create(
            name='Test Person', country='X', current_status='disappeared',
            rough_location='City', last_known_date='2020-01-02', gender='M',
        )
        cls.url = f'/api/disappearance-files/{cls.person.pk}/'

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.advocate)

    def save(self, **data):
        response = self.client.patch(self.url, data, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_only_advocates_have_access(self):
        for user in (None, self.no_role, self.volunteer):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get('/api/disappearance-files/').status_code, 403)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.client.patch(self.url, {}).status_code, 403)
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_file_never_appears_in_the_person_api(self):
        self.save(consent_given_by='secret-relative')
        for user in (None, self.advocate):
            self.client.force_authenticate(user)
            body = self.client.get(f'/api/persons/{self.person.pk}/').content.decode()
            self.assertNotIn('secret-relative', body)
            self.assertNotIn('disappearance_file', body)

    def test_unopened_case_suggests_values_but_counts_them_missing(self):
        data = self.client.get(self.url).json()
        self.assertEqual(data['suggestions'], {
            'given_names': 'Test Person', 'aliases': '', 'circumstances': None,
            'age': None, 'occupation': '', 'perpetrator_details': None, 'complaints': '',
            'disappearance_date': '2020-01-02',
            'disappearance_place': 'City', 'date_of_birth': None, 'gender': 'M',
        })
        self.assertEqual(len(data['missing']), 9)
        self.assertFalse(DisappearanceFile.objects.exists())

    def test_suggestions_prefer_the_structured_report_fields(self):
        Report.objects.create(
            person=self.person, narrative='Taken at night', abductors='Four men',
            date_of_abduction='2019-12-30', place_of_abduction='Old bridge',
            incident_date_precision='approximate', legal_fir_filed='yes',
            fir_number='12/20', police_station='North', legal_court_case='yes',
            current_legal_status='Pending',
        )
        data = self.client.get(self.url).json()
        expected = {
            'disappearance_date': '2019-12-30', 'disappearance_place': 'Old bridge',
            'perpetrator_details': 'Four men', 'circumstances': 'Taken at night',
            'complaints': 'Police report (FIR) 12/20 at North. Court case. Status: Pending',
        }
        self.assertEqual({k: data['suggestions'][k] for k in expected}, expected)
        self.assertTrue(any('approximate' in w for w in data['warnings']))
        data = self.save(date_is_approximate=True)
        self.assertFalse(any('approximate' in w for w in data['warnings']))

    def test_complete_file_has_nothing_missing(self):
        self.assertEqual(self.save(**COMPLETE)['missing'], [])

    def test_missing_fields_names_the_exact_empty_boxes(self):
        data = self.client.get(self.url).json()
        self.assertEqual(data['missing_fields'][0], 'given_names')
        self.assertIn('submitter_contact', data['missing_fields'])
        # Only the contact is empty: the "Who is submitting" item points at it alone
        data = self.save(**{**COMPLETE, 'submitter_contact': ''})
        self.assertEqual(data['missing'], ['Who is submitting'])
        self.assertEqual(data['missing_fields'], ['submitter_contact'])
        self.assertEqual(
            data['missing_groups'],
            [{'label': 'Who is submitting', 'fields': ['submitter_contact']}],
        )
        self.assertEqual(self.save(**COMPLETE)['missing_fields'], [])

    def test_missing_fields_follow_the_answers_given(self):
        base = {**COMPLETE, 'last_seen_date': '', 'last_seen_place': ''}
        self.assertEqual(
            self.save(**base)['missing_fields'], ['last_seen_date', 'last_seen_place'])
        self.assertEqual(self.save(seen_after='no')['missing_fields'], [])
        data = self.save(
            submitter_role='family', submitter_relationship='', organization_name='')
        self.assertEqual(data['missing_fields'], ['submitter_relationship'])
        data = self.save(submitter_relationship='Sister', family_consent='no')
        self.assertEqual(data['missing_fields'], ['family_consent'])

    def test_every_missing_field_is_a_real_answer_box(self):
        names = {f.name for f in DisappearanceFile._meta.get_fields()}
        for state in ({}, {'submitter_role': 'family'}, {'seen_after': 'yes'}):
            with self.subTest(state=state):
                data = self.save(**state)
                self.assertLessEqual(set(data['missing_fields']), names)
                flat = [f for g in data['missing_groups'] for f in g['fields']]
                self.assertEqual(flat, data['missing_fields'])
                self.assertEqual([g['label'] for g in data['missing_groups']], data['missing'])

    def test_list_rows_carry_missing_fields_and_no_values(self):
        self.save(**{**COMPLETE, 'submitter_contact': ''})
        row = self.client.get('/api/disappearance-files/').json()[0]
        self.assertEqual(row['missing_fields'], ['submitter_contact'])

    def test_saving_an_incomplete_file_is_allowed(self):
        self.assertEqual(self.save(given_names='Only a name')['missing_fields'][0],
                         'disappearance_date')

    def test_audit_log_never_holds_missing_field_values(self):
        self.save(**{**COMPLETE, 'submitter_contact': 'secret@example.com'})
        self.assertFalse(
            AuditLog.objects.filter(details__contains='secret@example.com').exists())

    def test_each_required_answer_is_enforced(self):
        for field in COMPLETE.keys() - OPTIONAL:
            with self.subTest(field=field):
                blank = None if field == 'disappearance_date' else ''
                self.assertTrue(self.save(**{**COMPLETE, field: blank})['missing'])

    def test_optional_details_are_saved_but_never_required(self):
        self.assertEqual(self.save(**COMPLETE)['missing'], [])
        details = {'date_of_birth': '1990-05-06', 'age': 29, 'gender': 'F',
                   'nationality': 'Xish', 'occupation': 'Teacher'}
        saved = self.save(**details)['file']
        self.assertEqual({key: saved[key] for key in details}, details)
        self.assertIsNone(self.save(age=None)['file']['age'])
        for bad in ({'age': 121}, {'age': -1}, {'gender': 'Z'}):
            response = self.client.patch(self.url, bad, format='json')
            self.assertEqual(response.status_code, 400)

    def test_consent(self):
        refused = self.save(**{**COMPLETE, 'family_consent': 'no'})
        self.assertEqual(refused['missing'], ['Family consent'])
        self.assertTrue(refused['warnings'])
        relative = {
            'submitter_role': 'family', 'submitter_relationship': 'Sister',
            'organization_name': '', 'can_follow_up': '',
        }
        self.assertEqual(self.save(family_consent='', **relative)['missing'], [])
        self.assertEqual(self.save(family_consent='no')['missing'], ['Family consent'])

    def test_future_date_rejected_and_nothing_saved(self):
        date = (timezone.localdate() + timedelta(days=2)).isoformat()
        response = self.client.patch(self.url, {'disappearance_date': date})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(DisappearanceFile.objects.exists())

    def reject(self, field, value, on=None, **more):
        # `on` is the box the error appears under, when it is not the one edited
        response = self.client.patch(self.url, {field: value, **more}, format='json')
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn(on or field, response.json())
        return response.json()[on or field][0]

    def test_text_over_the_limit_is_rejected_on_its_box(self):
        self.reject('given_names', 'a' * 256 + 'b')
        self.reject('id_number', '1' * 101)
        self.assertFalse(DisappearanceFile.objects.filter(given_names__startswith='a').exists())

    def test_choice_outside_the_list_is_rejected(self):
        self.reject('perpetrator_type', 'aliens')
        self.reject('gender', 'X')
        self.reject('seen_after', 'maybe')

    def test_bad_and_future_dates_are_rejected_on_their_box(self):
        future = (timezone.localdate() + timedelta(days=2)).isoformat()
        for field in ('disappearance_date', 'date_of_birth', 'id_issue_date', 'consent_date'):
            self.reject(field, future)
            self.reject(field, '2020-13-45')

    def test_age_must_be_a_whole_number_from_0_to_120(self):
        for bad in (-1, 121, 1.5, 'ten'):
            self.reject('age', bad)
        for good in (0, 120, None):
            self.assertEqual(self.save(age=good)['file']['age'], good)

    def test_birth_after_disappearance_is_rejected(self):
        self.reject('date_of_birth', '2021-01-01', disappearance_date='2020-01-02')

    def test_birth_is_checked_against_the_saved_disappearance_date(self):
        self.save(disappearance_date='2020-01-02')
        self.reject('date_of_birth', '2021-01-01')
        self.save(date_of_birth='1990-01-01')
        self.reject('disappearance_date', '1980-01-01', on='date_of_birth')

    def test_id_issued_before_birth_is_rejected_against_the_saved_date(self):
        self.save(date_of_birth='1990-01-01')
        self.reject('id_issue_date', '1989-12-31')
        self.save(id_issue_date='2010-01-01')
        self.reject('date_of_birth', '2011-01-01', on='id_issue_date')

    def test_old_file_with_a_wrong_pair_still_opens_and_other_saves_work(self):
        DisappearanceFile.objects.create(
            person=self.person, date_of_birth='2021-01-01', disappearance_date='2020-01-02',
        )
        body = self.client.get(self.url).json()
        self.assertEqual(body['file']['date_of_birth'], '2021-01-01')
        self.assertEqual(self.save(occupation='Teacher')['file']['occupation'], 'Teacher')
        self.reject('date_of_birth', '2021-02-02')
        self.assertEqual(self.save(date_of_birth='1990-01-01')['file']['date_of_birth'], '1990-01-01')

    def test_names_and_places_with_no_letters_or_one_repeated_character_are_rejected(self):
        for field in ('given_names', 'family_names', 'father_name', 'place_of_birth',
                      'disappearance_place', 'last_seen_place', 'submitter_given_name',
                      'organization_name'):
            self.reject(field, '??? ---')
            self.reject(field, 'aaaaa')
            self.reject(field, '.')

    def test_real_names_are_never_rejected(self):
        for name in ('Ali', 'محمد', 'عبد الرحمن', 'محمّد', "O'Brien", 'Jean-Luc', 'محمد علی', 'ناصر خان',
                     'Zoë', 'A', 'Smith & Sons', 'Aaaa', '李明'):
            saved = self.save(given_names=name, place_of_birth=name)
            self.assertEqual(saved['file']['given_names'], name)

    def test_ampersand_is_stored_as_typed(self):
        self.assertEqual(self.save(organization_name='Law & Rights')['file']['organization_name'], 'Law & Rights')

    def test_errors_are_named_by_field_and_hold_no_values(self):
        response = self.client.patch(self.url, {'given_names': '?????', 'family_names': '-----'}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()), {'given_names', 'family_names'})
        self.assertNotIn('?????', str(AuditLog.objects.all().values()))

    def test_frontend_schema_lists_the_same_lengths_and_choices_as_the_model(self):
        path = Path(__file__).resolve().parents[3] / 'frontend/src/lib/schemas/disappearanceFields.json'
        spec = json.loads(path.read_text())
        limits, choices = {}, {}
        for field in DisappearanceFile._meta.get_fields():
            if getattr(field, 'choices', None):
                choices[field.name] = [value for value, _ in field.choices]
            elif getattr(field, 'max_length', None) and field.name != 'person':
                limits[field.name] = field.max_length
        self.assertEqual(spec, {'limits': limits, 'choices': choices})

    FAMILY_SUBMITTER = {
        'submitter_role': 'family', 'submitter_relationship': 'Sister',
        'organization_name': '', 'can_follow_up': '',
    }

    def row(self):
        rows = self.client.get('/api/disappearance-files/').json()
        return next(r for r in rows if r['person_id'] == self.person.pk)

    def assert_no_word_file(self, blocker):
        detail = self.client.get(self.url).json()
        self.assertFalse(detail['ready'])
        self.assertEqual(detail['blocker'], blocker)
        response = self.client.get(self.url + 'document/')
        self.assertEqual(response.status_code, 409)
        self.assertNotIn('wordprocessingml', response.get('Content-Type', ''))
        row = self.row()
        self.assertFalse(row['ready'])
        self.assertEqual(row['blocker'], blocker)
        self.assertFalse(AuditLog.objects.filter(action=AuditLog.Action.DOWNLOADED).exists())

    def test_complete_files_do_download_and_have_no_blocker(self):
        for extra in ({}, self.FAMILY_SUBMITTER):
            DisappearanceFile.objects.all().delete()
            self.save(**{**COMPLETE, **extra})
            detail = self.client.get(self.url).json()
            self.assertTrue(detail['ready'], extra)
            self.assertEqual(detail['blocker'], '')
            self.assertEqual(self.client.get(self.url + 'document/').status_code, 200)

    def test_family_refusal_never_allows_the_word_file_for_an_organization(self):
        self.save(**{**COMPLETE, 'family_consent': 'no'})
        self.assert_no_word_file('family_refused')

    def test_family_refusal_never_allows_the_word_file_when_the_family_submits(self):
        self.save(**{**COMPLETE, **self.FAMILY_SUBMITTER, 'family_consent': 'no'})
        self.assert_no_word_file('family_refused')

    def test_family_refusal_is_not_listed_as_a_missing_answer_by_the_api(self):
        # It is an answer. The page leaves it out of the missing list.
        self.save(**{**COMPLETE, 'family_consent': 'no'})
        self.assertIn('Do not submit this case', ' '.join(self.row()['warnings']))

    def test_refusal_wins_over_non_state(self):
        self.save(**{**COMPLETE, 'family_consent': 'no', 'perpetrator_type': 'non_state'})
        self.assert_no_word_file('family_refused')

    def test_non_state_never_allows_the_word_file_with_everything_else_complete(self):
        for extra in ({}, self.FAMILY_SUBMITTER):
            DisappearanceFile.objects.all().delete()
            self.save(**{**COMPLETE, **extra, 'perpetrator_type': 'non_state'})
            self.assertEqual(self.client.get(self.url).json()['missing'], [])
            self.assert_no_word_file('non_state')

    def test_a_refusal_can_be_changed_back_to_yes(self):
        self.save(**{**COMPLETE, 'family_consent': 'no'})
        self.save(family_consent='yes')
        self.assertTrue(self.client.get(self.url).json()['ready'])

    def test_list_scope_and_urgent_first(self):
        category = CaseCategory.objects.create(name='Enforced disappearance')
        recent = Person.objects.create(name='Zed Recent', country='X')
        recent.categories.add(category)
        Report.objects.create(
            person=recent, narrative='n',
            date_start=timezone.localdate() - timedelta(days=10),
        )
        Person.objects.create(name='Other Case', country='X', current_status='detained')
        ongoing = Person.objects.create(
            name='An Ongoing', country='X', current_status='ongoing_enforced_disappearance')
        typed = Person.objects.create(name='By Type', country='X')
        for _ in range(2):  # two matching reports must not list the case twice
            Report.objects.create(
                person=typed, narrative='n', case_types=['enforced_disappearance'])
        rows = self.client.get('/api/disappearance-files/').json()
        self.assertEqual([r['name'] for r in rows], [
            'Zed Recent', ongoing.name, typed.name, 'Test Person'])
        self.assertEqual([r['urgent'] for r in rows], [True, False, False, False])

    def test_out_of_scope_case_is_404(self):
        other = Person.objects.create(name='Other', country='X', current_status='detained')
        for pk in (other.pk, 999999, 'abc'):
            response = self.client.get(f'/api/disappearance-files/{pk}/')
            self.assertEqual(response.status_code, 404)

    def test_status_and_non_state_warnings(self):
        self.person.categories.add(CaseCategory.objects.create(name='Enforced disappearance'))
        Person.objects.filter(pk=self.person.pk).update(current_status='released')
        data = self.save(perpetrator_type='non_state')
        self.assertEqual(len(data['warnings']), 2)

    def test_audit_log_records_fields_not_values(self):
        self.client.get(self.url)
        self.save(consent_given_by='secret-relative')
        logs = AuditLog.objects.filter(target_type='disappearance_file').order_by('pk')
        self.assertEqual([log.action for log in logs], ['viewed', 'edited'])
        self.assertEqual(logs[1].details, 'consent_given_by')

    def document(self):
        """Paragraph texts of the generated Word file."""
        response = self.client.get(f'{self.url}document/')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('Test', response['Content-Disposition'])
        with zipfile.ZipFile(io.BytesIO(response.content)) as file:
            self.assertIsNone(file.testzip())
            root = ElementTree.fromstring(file.read(BODY))
        w = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        return '\n'.join(
            ''.join('\n' if n.tag == f'{w}br' else n.text or ''
                    for n in p.iter() if n.tag in (f'{w}t', f'{w}br'))
            for p in root.iter(f'{w}p')
        )

    def test_template_and_code_agree_on_every_token(self):
        with zipfile.ZipFile(TEMPLATE) as file:
            tokens = TOKEN.findall(file.read(BODY).decode())
        self.assertEqual(sorted(tokens), sorted(form_values(DisappearanceFile())))

    def test_document_contains_the_answers(self):
        self.save(**COMPLETE, gender='F', date_of_birth='2003-01-03',
                  witnesses='A <neighbour> & "friend"\n{{address}}\x0b',
                  name_original_language='اسم')
        text = self.document()
        for expected in (
            '* Given names(s): Test (in the original language: اسم)',
            '___ male  /  _X_ female', '2 January 2020', 'March 2020', 'Central prison',
            '_X_ yes / ___ no', 'A <neighbour> & "friend"\n{{address}}', 'An NGO',
            'on their behalf?  Yes _X_   No___', 'Yes, keep confidential: _X_',
        ):
            self.assertIn(expected, text)
        self.assertEqual(
            AuditLog.objects.filter(action=AuditLog.Action.DOWNLOADED).count(), 1)

    def test_document_variants(self):
        self.save(**{**COMPLETE, 'seen_after': 'no', 'date_is_approximate': True,
                     'perpetrator_type': 'unidentified', 'age': 30})
        text = self.document()
        for expected in ('January 2020 (exact day not known)', 'Not identified. See (g).',
                         'Not seen since', 'Age at the time of the disappearance: 30.',
                         '___ yes / _X_ no'):
            self.assertIn(expected, text)
        self.assertNotIn('Central prison', text)

    def test_document_refused_until_ready(self):
        url = f'{self.url}document/'
        self.assertEqual(self.client.get(url).status_code, 409)
        for change in ({'family_consent': 'no'}, {'perpetrator_type': 'non_state'},
                       {'can_follow_up': 'no'}, {'complaints': ''}):
            with self.subTest(change=change):
                self.save(**{**COMPLETE, **change})
                self.assertEqual(self.client.get(url).status_code, 409)
        self.save(**COMPLETE)
        self.client.force_authenticate(self.volunteer)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_warns_about_arabic_answers_and_open_confidentiality(self):
        data = self.save(**{**COMPLETE, 'complaints': 'شكوى', 'keep_name_confidential': ''})
        self.assertEqual(len(data['warnings']), 2)
        data = self.save(**COMPLETE, name_original_language='اسم')
        self.assertEqual(data['warnings'], [])

    def test_last_submitter_offered_on_other_cases(self):
        self.save(**COMPLETE)
        self.assertIsNone(self.client.get(self.url).json()['last_submitter'])
        other = Person.objects.create(name='B C', country='X', current_status='disappeared')
        data = self.client.get(f'/api/disappearance-files/{other.pk}/').json()
        self.assertEqual(data['last_submitter']['organization_name'], 'An NGO')
        self.assertNotIn('consent_given_by', data['last_submitter'])
