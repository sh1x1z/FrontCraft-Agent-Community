import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
ROLES = ('inputs', 'judgments')
NAMES = tuple(f'{index:02}.md' for index in range(1, 7))
INPUT = b'Public demo input, not a real holdout.\r\n'
JUDGMENT = b'Public demo judgment, not a real holdout.\r\n'


class HoldoutTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.bundle = self.root / 'example'
        self.bundle.mkdir()
        for role, content in zip(ROLES, (INPUT, JUDGMENT)):
            (self.bundle / role).mkdir()
            for name in NAMES:
                (self.bundle / role / name).write_bytes(content + name.encode('ascii'))
        self.manifest = self.bundle / 'manifest.json'

    def cli(self, command, *flags, bundle=None):
        process = subprocess.run(
            [sys.executable, '-m', 'evals.holdout', command, str(bundle or self.bundle), *flags],
            cwd=ROOT, capture_output=True, encoding='utf-8', timeout=10, check=False,
        )
        output = process.stdout + process.stderr
        for private in (str(self.root), INPUT.decode().strip(), JUDGMENT.decode().strip()):
            self.assertNotIn(private, output)
        return process

    def assert_rejected(self, result, message):
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertIn(message, result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def freeze(self):
        result = self.cli('freeze')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        fingerprint = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        self.assertIn(fingerprint, result.stdout)
        return fingerprint

    def verify(self, fingerprint):
        return self.cli('verify', '--expected-manifest-sha256', fingerprint)

    def test_freeze_records_all_original_bytes_and_verifies(self):
        fingerprint = self.freeze()
        manifest = json.loads(self.manifest.read_bytes())
        expected = {
            f'{role}/{name}': hashlib.sha256((self.bundle / role / name).read_bytes()).hexdigest()
            for role in ROLES for name in NAMES
        }
        self.assertEqual(manifest['schemaVersion'], 1)
        self.assertRegex(manifest['frozenAtUtc'], r'^\d{4}-\d{2}-\d{2}T.*Z$')
        self.assertEqual(manifest['files'], expected)
        for sample in (INPUT, JUDGMENT, str(self.root).encode()):
            self.assertNotIn(sample.strip(), self.manifest.read_bytes())
        result = self.verify(fingerprint.upper())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('12 files', result.stdout)
        self.assertEqual(result.stderr, '')

    def test_freeze_does_not_overwrite_existing_manifest(self):
        original = self.freeze()
        self.assert_rejected(self.cli('freeze'), 'manifest.json already exists')
        self.assertEqual(hashlib.sha256(self.manifest.read_bytes()).hexdigest(), original)

    def test_verify_rejects_even_a_line_ending_change_to_a_judgment(self):
        fingerprint = self.freeze()
        (self.bundle / 'judgments/04.md').write_bytes(JUDGMENT.replace(b'\r\n', b'\n') + b'04.md')
        self.assert_rejected(self.verify(fingerprint), 'changed: judgments/04.md')

    def test_verify_rejects_missing_input(self):
        fingerprint = self.freeze()
        (self.bundle / 'inputs/02.md').unlink()
        self.assert_rejected(self.verify(fingerprint), 'missing: inputs/02.md')

    def test_verify_rejects_reformatted_manifest_when_fingerprint_is_pinned(self):
        fingerprint = self.freeze()
        self.manifest.write_bytes(self.manifest.read_bytes() + b' ')
        self.assert_rejected(self.verify(fingerprint), 'manifest fingerprint does not match')

    def test_verify_rejects_invalid_manifest_without_echoing_contents(self):
        self.freeze()
        self.manifest.write_bytes(JUDGMENT)
        fingerprint = hashlib.sha256(JUDGMENT).hexdigest()
        self.assert_rejected(self.verify(fingerprint), 'invalid manifest')

    def test_verify_rejects_invalid_pinned_fingerprint(self):
        self.freeze()
        self.assert_rejected(self.verify('not-a-digest'), 'expected manifest fingerprint must be 64 hex digits')

    def test_verify_does_not_treat_an_unfrozen_bundle_as_a_pass(self):
        self.assert_rejected(self.verify('0' * 64), 'missing: manifest.json')

    def test_freeze_rejects_blank_input_without_writing_a_manifest(self):
        (self.bundle / 'inputs/01.md').write_bytes(b'\xef\xbb\xbf\r\n\t ')
        self.assert_rejected(self.cli('freeze'), 'empty: inputs/01.md')
        self.assertFalse(self.manifest.exists())

    def test_freeze_rejects_a_missing_judgment_without_writing_a_manifest(self):
        (self.bundle / 'judgments/06.md').unlink()
        self.assert_rejected(self.cli('freeze'), 'missing: judgments/06.md')
        self.assertFalse(self.manifest.exists())

    def test_verify_rejects_extra_files_without_identifying_them(self):
        fingerprint = self.freeze()
        (self.bundle / 'judgments/private-title.md').write_bytes(JUDGMENT)
        result = self.verify(fingerprint)
        self.assert_rejected(result, 'unexpected entry in judgments')
        self.assertNotIn('private-title', result.stderr)

    def test_commands_reject_checkout_paths_and_linked_worktrees(self):
        fingerprint = self.freeze()
        (self.root / '.git').write_text('gitdir: elsewhere\n', encoding='utf-8')
        self.assert_rejected(self.cli('freeze', bundle=ROOT), 'outside Git checkouts')
        self.assert_rejected(self.cli('freeze'), 'outside Git checkouts')
        self.assert_rejected(self.verify(fingerprint), 'outside Git checkouts')

    def test_freeze_rejects_linked_input_directory(self):
        original = self.bundle / 'inputs'
        source = original.rename(self.root / 'external-inputs')
        if sys.platform == 'win32':
            # A junction exercises path redirection without needing symlink privileges.
            junction = subprocess.run(
                ['cmd.exe', '/c', 'mklink', '/J', str(original), str(source)],
                capture_output=True, timeout=10, check=False,
            )
            self.assertEqual(junction.returncode, 0, junction.stderr)
        else:
            original.symlink_to(source, target_is_directory=True)
        self.assert_rejected(self.cli('freeze'), 'not a regular directory: inputs')
        self.assertFalse(self.manifest.exists())

    def test_freeze_rejects_a_directory_in_place_of_a_file(self):
        filename = self.bundle / 'inputs/01.md'
        filename.unlink()
        filename.mkdir()
        self.assert_rejected(self.cli('freeze'), 'not a regular file: inputs/01.md')
        self.assertFalse(self.manifest.exists())
