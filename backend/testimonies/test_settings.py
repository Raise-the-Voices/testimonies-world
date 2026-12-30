"""Settings that must stop a wrongly configured process, read in a fresh one."""

import os
import subprocess
import sys

from django.conf import settings
from django.test import SimpleTestCase


class DatabaseHostTests(SimpleTestCase):
    def load(self, **env):
        keep = {k: os.environ[k] for k in ('PATH', 'PYTHONPATH') if k in os.environ}
        # Values given here win over a local .env file, empty ones too.
        base = {'DJANGO_SECRET_KEY': 'x', 'PG_HOST': '', 'USE_SQLITE': 'False',
                'USE_POSTGRES_FOR_TESTS': 'False'}
        return subprocess.run(
            [sys.executable, '-c',
             'from testimonies import settings as s; print(s.DATABASES["default"].get("HOST"))'],
            cwd=settings.BASE_DIR, env={**keep, **base, **env},
            capture_output=True, text=True, timeout=60)

    def test_production_without_a_host_does_not_start(self):
        result = self.load(DEBUG='False')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ImproperlyConfigured: PG_HOST is not set', result.stderr)

    def test_production_uses_the_given_host(self):
        result = self.load(DEBUG='False', PG_HOST='db.example')
        self.assertEqual(result.stdout.strip(), 'db.example', result.stderr)

    def test_development_defaults_to_this_machine(self):
        result = self.load(DEBUG='True')
        self.assertEqual(result.stdout.strip(), '127.0.0.1', result.stderr)

    def test_no_host_is_needed_for_sqlite(self):
        result = self.load(DEBUG='False', USE_SQLITE='True')
        self.assertEqual(result.returncode, 0, result.stderr)
