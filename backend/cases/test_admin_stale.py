"""An admin page that is out of date must not put an old answer back."""

from django.contrib.auth.models import User
from django.test import Client

from cases.admin_access import MediaForm, PersonForm
from cases.models import Media, Person
from testimonies.test_base import BaseTestCase


class StalePageTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.person = Person.objects.create(
            name='Test Case', country='Egypt', is_published=True,
            consent_public_publication='no')
        self.media = Media.objects.create(
            person=self.person, url='https://example.org/a.jpg',
            media_type=Media.MediaType.PHOTO, visibility=Media.Visibility.RESTRICTED)

    def media_form(self, shown, sent):
        return MediaForm({
            'person': self.person.pk, 'media_type': 'photo', 'visibility': sent,
            'initial-visibility': shown, 'url': 'https://example.org/a.jpg', 'description': '',
        }, instance=self.media)

    def test_a_save_from_a_page_that_showed_an_old_value_is_refused(self):
        form = self.media_form(shown='public', sent='public')  # someone made it restricted
        self.assertFalse(form.is_valid())
        self.assertIn('Open the page again', form.errors['visibility'][0])

    def test_a_save_from_a_current_page_is_accepted(self):
        self.assertTrue(self.media_form(shown='restricted', sent='public').is_valid())

    def test_a_page_from_before_the_check_still_saves(self):
        form = MediaForm({
            'person': self.person.pk, 'media_type': 'photo', 'visibility': 'public',
            'url': 'https://example.org/a.jpg', 'description': '',
        }, instance=self.media)
        self.assertTrue(form.is_valid(), form.errors)

    def test_the_answers_of_a_family_are_guarded_too(self):
        page = PersonForm(instance=self.person)
        data = {name: page[name].value() if page[name].value() is not None else ''
                for name in page.fields}
        data['name'] = 'Test Case'
        data['initial-consent_public_publication'] = ''  # the page showed it blank
        data['consent_public_publication'] = ''
        form = PersonForm(data, instance=self.person)
        form.is_valid()
        self.assertIn('consent_public_publication', form.errors)

    def test_line_breaks_that_a_browser_changes_are_not_a_difference(self):
        self.person.information_restricted_from_publication = 'his work\nlocation'
        self.person.save()
        page = PersonForm(instance=self.person)
        data = {name: page[name].value() if page[name].value() is not None else ''
                for name in page.fields}
        data['name'] = 'Test Case'
        # A browser sends every line break as CR LF, also in hidden fields.
        shown = 'his work\r\nlocation'
        data['information_restricted_from_publication'] = shown
        data['initial-information_restricted_from_publication'] = shown
        form = PersonForm(data, instance=self.person)
        form.is_valid()
        self.assertNotIn('information_restricted_from_publication', form.errors)

    def test_a_stored_value_with_spaces_around_it_does_not_block_saving(self):
        Person.objects.filter(pk=self.person.pk).update(
            information_restricted_from_publication='his work\n')
        person = Person.objects.get(pk=self.person.pk)
        page = PersonForm(instance=person)
        data = {name: page[name].value() if page[name].value() is not None else ''
                for name in page.fields}
        data['name'] = 'Test Case'
        data['initial-information_restricted_from_publication'] = 'his work\n'
        form = PersonForm(data, instance=person)
        form.is_valid()
        self.assertNotIn('information_restricted_from_publication', form.errors)

    def test_the_change_page_carries_the_value_it_shows(self):
        User.objects.create_superuser('boss', 'boss@example.org', 'x')
        client = Client()
        client.login(username='boss', password='x')
        page = client.get(f'/admin/cases/media/{self.media.pk}/change/').content.decode()
        self.assertIn('name="initial-visibility"', page)
        self.assertIn('value="restricted"', page)


class VisibilityHelpTests(BaseTestCase):
    def test_the_form_says_what_is_published_as_it_is(self):
        text = MediaForm().fields['visibility'].help_text
        self.assertIn('Only photos are cleaned', text)
        self.assertIn('Videos and documents are published exactly as uploaded', text)
