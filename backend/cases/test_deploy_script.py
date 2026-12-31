"""Pieces of scripts/deploy.sh that can run without a server."""

import re
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

SCRIPT = Path(settings.BASE_DIR).parent / 'scripts' / 'deploy.sh'


def env_sets(env_text, name):
    """True when the deploy script's check finds `name` set in backend/.env."""
    definition = re.search(r'^env_sets\(\) \{.*\}$', SCRIPT.read_text(), re.M).group(0)
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / 'backend').mkdir()
        (Path(folder) / 'backend' / '.env').write_text(env_text)
        result = subprocess.run(
            ['bash', '-c', f'sudo() {{ "$@"; }}\n{definition}\nenv_sets {name}'],
            cwd=folder, capture_output=True, check=False)
    return result.returncode == 0


class EnvCheckTests(SimpleTestCase):
    def test_a_key_that_is_set_is_found(self):
        for line in ('TESTIMONIALS_FERNET_KEY=abc', '  TESTIMONIALS_FERNET_KEY = "abc"',
                     "TESTIMONIALS_FERNET_KEY='abc'"):
            self.assertTrue(env_sets(f'PG_HOST=db\n{line}\n', 'TESTIMONIALS_FERNET_KEY'), line)

    def test_a_missing_or_empty_key_is_not(self):
        for text in ('PG_HOST=db\n', 'TESTIMONIALS_FERNET_KEY=\n', 'TESTIMONIALS_FERNET_KEY=""\n',
                     '# TESTIMONIALS_FERNET_KEY=abc\n', 'OTHER_TESTIMONIALS_FERNET_KEY=abc\n'):
            self.assertFalse(env_sets(text, 'TESTIMONIALS_FERNET_KEY'), text)

    def test_the_check_only_warns_and_never_prints_the_value(self):
        text = SCRIPT.read_text()
        block = text[text.index('if ! env_sets TESTIMONIALS_FERNET_KEY'):]
        block = block[:block.index('fi\n') + 3]
        self.assertNotIn('stop_deploy', block)
        self.assertNotIn('$(', block)
        self.assertIn('systemd drop-in', block)

