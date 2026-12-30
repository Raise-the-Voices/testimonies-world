"""Tests for the app's web component file.

`GET /embed/cases.js` — the published path another app loads to mount
the `<cases-watchdog>` element.

The path is part of the contract: it does not change when the file
moves, and it serves only the app's own component files.

Real DB tests, no mocks (per SYSTEM_RULES §7).
"""

from django.test import Client
from django.test import SimpleTestCase


class EmbedComponentTests(SimpleTestCase):
    """The published embed path."""

    def setUp(self):
        super().setUp()
        self.client = Client()

    def _body(self, name='cases.js'):
        """The file's bytes. The response streams it, so it is read here."""
        response = self.client.get(f'/embed/{name}')
        return b''.join(response.streaming_content)

    def test_the_component_file_is_served(self):
        response = self.client.get('/embed/cases.js')
        self.assertEqual(response.status_code, 200)

    def test_the_file_is_javascript(self):
        response = self.client.get('/embed/cases.js')
        self.assertIn('javascript', response['Content-Type'])

    def test_the_file_registers_the_element(self):
        body = self._body()
        self.assertIn(b'cases-watchdog', body)

    def test_the_file_holds_no_hostname(self):
        # The component reads its backend from `data-up`. A hostname
        # written in the file would tie it to one deployment.
        body = self._body().decode('utf-8')
        self.assertNotIn('raisethevoices.org', body)
        self.assertNotIn('localhost', body)
        self.assertNotIn('http://', body)
        self.assertNotIn('https://', body)

    def test_a_file_that_is_not_a_component_is_not_served(self):
        response = self.client.get('/embed/settings.py')
        self.assertEqual(response.status_code, 404)

    def test_a_path_that_leaves_the_embed_directory_is_not_served(self):
        response = self.client.get('/embed/../settings.py')
        self.assertEqual(response.status_code, 404)


class ActivityComponentTests(SimpleTestCase):
    """The activity component, at the same published path."""

    def setUp(self):
        super().setUp()
        self.client = Client()

    def _body(self):
        response = self.client.get('/embed/activity.js')
        return b''.join(response.streaming_content)

    def test_the_component_file_is_served(self):
        response = self.client.get('/embed/activity.js')
        self.assertEqual(response.status_code, 200)

    def test_the_file_is_javascript(self):
        response = self.client.get('/embed/activity.js')
        self.assertIn('javascript', response['Content-Type'])

    def test_the_file_registers_the_element(self):
        self.assertIn(b'rtv-activity', self._body())

    def test_the_file_reads_its_own_backend(self):
        body = self._body().decode('utf-8')
        self.assertIn('/api/activity/', body)

    def test_the_file_holds_no_hostname(self):
        body = self._body().decode('utf-8')
        self.assertNotIn('raisethevoices.org', body)
        self.assertNotIn('localhost', body)
        self.assertNotIn('http://', body)
        self.assertNotIn('https://', body)

    def test_the_file_writes_no_html(self):
        body = self._body().decode('utf-8')
        self.assertNotIn('innerHTML', body)
        self.assertNotIn('insertAdjacentHTML', body)

    def test_the_rows_use_the_shared_class_names(self):
        # The rows are drawn with the names a dashboard styles by: a page that
        # mounts this component alone looks the same as one that merges it.
        body = self._body().decode('utf-8')
        for name in ('act-row', 'act-dot', 'act-text', 'act-title', 'act-when'):
            self.assertIn(name, body)

    def test_the_page_can_ask_the_component_to_only_say_what_it_found(self):
        # `data-merge="1"`: the page's own list draws the rows, so the same
        # thing is not shown twice.
        body = self._body().decode('utf-8')
        self.assertIn('data-merge', body)

    def test_the_entries_are_said_on_an_event(self):
        # The browser puts the lists together: this app's backend is not
        # called by another app's backend.
        body = self._body().decode('utf-8')
        self.assertIn('rtv:activity', body)


class MyCasesComponentTests(SimpleTestCase):
    """The followed-cases component, at the same published path."""

    def setUp(self):
        super().setUp()
        self.client = Client()

    def _body(self):
        response = self.client.get('/embed/my-cases.js')
        return b''.join(response.streaming_content)

    def test_the_component_file_is_served(self):
        response = self.client.get('/embed/my-cases.js')
        self.assertEqual(response.status_code, 200)

    def test_the_file_registers_the_element(self):
        self.assertIn(b'rtv-my-cases', self._body())

    def test_the_file_reads_only_the_followed_cases(self):
        body = self._body().decode('utf-8')
        self.assertIn('/api/persons/attention/?adopted=1', body)

    def test_the_file_sends_no_write_request(self):
        body = self._body().decode('utf-8')
        for word in ("'POST'", "'PUT'", "'PATCH'", "'DELETE'", 'createElement(\'button\''):
            self.assertNotIn(word, body)

    def test_the_file_holds_no_hostname(self):
        body = self._body().decode('utf-8')
        self.assertNotIn('raisethevoices.org', body)
        self.assertNotIn('localhost', body)
        self.assertNotIn('http://', body)
        self.assertNotIn('https://', body)

    def test_the_file_writes_no_html(self):
        body = self._body().decode('utf-8')
        self.assertNotIn('innerHTML', body)
        self.assertNotIn('insertAdjacentHTML', body)


class EmbedRouteTests(SimpleTestCase):
    """Every published file, and what the path refuses."""

    FILES = ('cases.js', 'activity.js', 'my-cases.js')

    def setUp(self):
        super().setUp()
        self.client = Client()

    def test_each_file_is_served_as_javascript(self):
        for name in self.FILES:
            with self.subTest(name=name):
                response = self.client.get(f'/embed/{name}')
                self.assertEqual(response.status_code, 200)
                self.assertIn('javascript', response['Content-Type'])

    def test_a_name_that_is_not_a_file_is_not_found(self):
        for name in ('nothing.js', 'my-cases.css', 'cases.js.map', 'CASES.JS'):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(f'/embed/{name}').status_code, 404)

    def test_a_path_that_leaves_the_directory_is_not_found(self):
        for path in (
            '/embed/../settings.py',
            '/embed/..%2Fsettings.py',
            '/embed/%2e%2e/urls.py',
            '/embed/sub/cases.js',
            '/embed/..%2f..%2fmanage.py',
            '/embed/cases.js%00.png',
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)
