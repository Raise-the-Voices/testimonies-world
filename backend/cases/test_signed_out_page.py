"""The page after a sign-out takes the drafts of this device away."""

from django.contrib.auth.models import User

from testimonies.test_base import BaseTestCase


class SignedOutPageTests(BaseTestCase):
    def test_the_page_clears_the_drafts_of_a_signed_out_browser(self):
        page = self.client.get('/logout/done/').content.decode()
        self.assertIn("'submit_form_draft_'", page)
        self.assertIn('localStorage.removeItem', page)

    def test_a_signed_in_person_who_opens_it_keeps_the_drafts(self):
        User.objects.create_user('ada', password='x')
        self.client.login(username='ada', password='x')
        page = self.client.get('/logout/done/').content.decode()
        self.assertNotIn('submit_form_draft_', page)
