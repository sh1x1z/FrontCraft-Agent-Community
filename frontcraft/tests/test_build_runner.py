import base64
import hashlib
import io
import subprocess
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from generator import document_spec, document_files
from runner import build
from runner.build import DockerBuild, IMAGE, cached_packages


class BuildRunnerTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cache = Path(directory.name)
        self.build = DockerBuild(self.cache)
        self.spec = document_spec('split')

    def allow_cache(self):
        cache = patch('runner.build.cached_packages', return_value=[])
        cache.start()
        self.addCleanup(cache.stop)

    @patch('runner.build.subprocess.run')
    def test_docker_preflight_uses_local_read_only_commands_and_ignores_other_jobs(self, run):
        run.side_effect = [subprocess.CompletedProcess([], 0, out) for out in (
            b'29.10.1\n', b'linux/amd64\n', b'b' * 64 + b' "unrelated private command"\n')]
        with patch.dict('os.environ', {'DEEPSEEK_API_KEY': 'private', 'DOCKER_HOST': 'private'}):
            report = build.docker_preflight()
        self.assertEqual(report['result'], 'passed')
        self.assertEqual(report['engineVersion'], '29.10.1')
        self.assertNotIn('private', str(report))
        self.assertEqual(run.call_count, 3)
        for call, command in zip(run.call_args_list, ('version', 'image', 'ps')):
            args = call.args[0]
            self.assertEqual(args[:2], ['docker', '--host'])
            self.assertEqual(args[3], '--config')
            self.assertEqual(args[5], command)
            self.assertNotIn('private', str(call.kwargs['env']))
            self.assertGreater(call.kwargs['timeout'], 0)
            self.assertLessEqual(call.kwargs['timeout'], 10)
        self.assertIn(IMAGE, run.call_args_list[1].args[0])
        self.assertIn('ancestor=' + IMAGE, run.call_args.args[0])
        self.assertIn('status=created', run.call_args.args[0])

    @patch('runner.build.subprocess.run')
    def test_created_build_inspect_timeout_blocks_but_responsive_leftover_does_not(self, run):
        container_id = 'a' * 64
        listing = f'{container_id} "npm ci --offline --ignore-scripts --no-audit --no-fund BUILD_OK"\n'
        for reply, expected in [(subprocess.TimeoutExpired('private', 5), 'blocked'),
                                (subprocess.CompletedProcess([], 1, b'No such container: private'), 'passed'),
                                (subprocess.CompletedProcess([], 0, b'created'), 'passed')]:
            run.side_effect = [subprocess.CompletedProcess([], 0, out) for out in (
                b'29.10.1', b'linux/amd64', listing.encode())] + [reply]
            report = build.docker_preflight()
            self.assertEqual(report['result'], expected)
            self.assertEqual(report['createdBuilds'], 1)
            self.assertIn('inspect', run.call_args.args[0])
            self.assertIn(container_id, run.call_args.args[0])
            self.assertNotIn('private', str(report))
            if expected == 'blocked':
                self.assertEqual(report['stage'], 'container')
                self.assertIn('超时', report['summary'])

    @patch('runner.build.subprocess.run')
    def test_preflight_engine_and_image_errors_stop_without_raw_diagnostics(self, run):
        for replies, stage in [([FileNotFoundError('private')], 'engine'),
                               ([subprocess.TimeoutExpired('private', 5)], 'engine'),
                               ([subprocess.CompletedProcess([], 0, b'29.10.1'),
                                 subprocess.CompletedProcess([], 1, b'private')], 'image')]:
            run.side_effect = replies
            report = build.docker_preflight()
            self.assertEqual((report['result'], report['stage']), ('blocked', stage))
            self.assertNotIn('private', str(report))

    @patch('runner.build.subprocess.run')
    def test_missing_cache_does_not_start_docker(self, execute):
        result = self.build(self.spec)
        self.assertEqual((result['result'], result['stage']), ('blocked', 'install'))
        execute.assert_not_called()

    @patch('runner.build.subprocess.run')
    def test_legacy_spec_with_no_page_uses_current_default_template(self, execute):
        self.allow_cache()
        execute.return_value = subprocess.CompletedProcess([], 0, b'BUILD_OK ' + b'1' * 64 + b'\n')
        legacy_spec = {key: value for key, value in self.spec.items() if key != 'page'}

        result = self.build(legacy_spec)

        self.assertEqual(result['result'], 'passed')
        self.assertEqual(result['projectHash'], self.build(self.spec)['projectHash'])

    @patch('runner.build.subprocess.run')
    def test_missing_template_is_blocked_without_exposing_paths(self, execute):
        with patch('generator.LOCK', self.cache / 'private'):
            result = self.build(self.spec)
        self.assertEqual((result['result'], result['stage']), ('blocked', 'template'))
        self.assertNotIn('private', str(result))
        execute.assert_not_called()

    @patch('runner.build.subprocess.run')
    def test_type_failure_keeps_only_known_location_and_error_code(self, execute):
        self.allow_cache()
        execute.return_value = subprocess.CompletedProcess([], 21, (
            b'/private/src/App.vue(1,2): error TS1111: private\n'
            b'src/App.vue(35,7): error TS2322: private detail\n'
        ))
        result = self.build(self.spec)
        self.assertIn('src/App.vue(35,7): error TS2322', result['summary'])
        self.assertNotIn('private', str(result))

    def test_cache_includes_only_verified_linux_packages_from_lock(self):
        content = b'locked package'
        digest = hashlib.sha512(content).digest()
        key = digest.hex()
        relative = f'_cacache/content-v2/sha512/{key[:2]}/{key[2:4]}/{key[4:]}'
        blob = self.cache / relative
        blob.parent.mkdir(parents=True)
        blob.write_bytes(content)
        package = {'integrity': 'sha512-' + base64.b64encode(digest).decode()}
        self.assertEqual(list(cached_packages(self.cache, [package])), [(relative, content)])
        for target in [{'os': ['win32']}, {'cpu': ['arm64']}, {'libc': ['musl']}]:
            self.assertEqual(list(cached_packages(self.cache, [{**package, **target}])), [])
        blob.write_bytes(b'damaged')
        with self.assertRaises(FileNotFoundError):
            list(cached_packages(self.cache, [package]))

    @patch('runner.build.subprocess.run')
    def test_only_generated_project_and_verified_cache_enter_sandbox(self, execute):
        self.allow_cache()
        (self.cache / '.npmrc').write_text('private')
        self.spec['detail']['emphasizeFailure'] = True
        digest = '1' * 64
        execute.return_value = subprocess.CompletedProcess([], 0, f'BUILD_OK {digest}\n'.encode())
        with patch.dict('os.environ', {'DEEPSEEK_API_KEY': 'private'}):
            result = self.build(self.spec)
        self.assertEqual(result['result'], 'passed')
        self.assertEqual(result['outputHash'], digest)
        args = execute.call_args.args[0]
        options = execute.call_args.kwargs
        self.assertNotIn('DEEPSEEK_API_KEY', options['env'])
        self.assertFalse(options.get('shell'))
        self.assertGreater(options['timeout'], 0)
        self.assertIn(IMAGE, args)
        for flag in ['--pull=never', '--rm', '--network=none', '--read-only', '--user=node', '--memory=2g',
                     '--cpus=2', '--pids-limit=128', '--cap-drop=ALL', '--security-opt=no-new-privileges']:
            self.assertIn(flag, args)
        self.assertIn('timeout', args)
        self.assertIn('npm ci --offline', args[-1])
        self.assertNotIn(str(self.cache), ' '.join(args))
        with tarfile.open(fileobj=io.BytesIO(options['input'])) as archive:
            expected = document_files(self.spec)
            self.assertCountEqual(archive.getnames(), list(expected))
            for name, value in expected.items():
                self.assertEqual(archive.extractfile(name).read(), value.encode())
            self.assertIn('.failure-reason.emphasized', expected['src/App.vue'])
        original = self.build(document_spec('split'))
        self.assertNotEqual(result['projectHash'], original['projectHash'])

    @patch('runner.build.subprocess.run')
    def test_infrastructure_errors_do_not_count_as_code_failures(self, execute):
        self.allow_cache()
        for code, status, stage in [(0, 'blocked', 'docker'), (125, 'blocked', 'docker'),
                                    (124, 'blocked', 'timeout'), (20, 'blocked', 'install'),
                                    (21, 'failed', 'typecheck'), (22, 'failed', 'build')]:
            with self.subTest(code=code):
                execute.return_value = subprocess.CompletedProcess([], code, b'private\n')
                result = self.build(document_spec('table-drawer'))
                self.assertEqual((result['result'], result['stage']), (status, stage))
                self.assertEqual(result['exitCode'], code)
                self.assertNotIn('private', str(result))
        for error, stage in [(subprocess.TimeoutExpired('docker', 1), 'timeout'), (FileNotFoundError(), 'docker')]:
            execute.side_effect = error
            self.assertEqual(self.build(self.spec)['stage'], stage)

    @patch('runner.build.subprocess.run')
    def test_rejects_non_sample_specs_without_execution(self, execute):
        self.spec['api']['listPath'] = 'https://example.invalid/documents'
        with self.assertRaises(ValueError):
            self.build(self.spec)
        execute.assert_not_called()
