import contextlib
import io
import json
import socket
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit
from zipfile import ZipFile

from generator.migration_drill import project_files, write_archive
from runner import ticket_delivery_acceptance as delivery


class TicketDeliveryAcceptanceTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.root = Path(directory)

    def test_archive_must_match_every_file_before_extracting(self):
        expected = project_files()
        archive = self.root / 'download.zip'
        destination = self.root / 'standalone'
        for invalid in ({**expected, '../extra': 'not a project file'},
                        {**expected, 'package.json': '{}'},
                        {name: text for name, text in expected.items() if name != 'package-lock.json'}):
            with self.subTest(names=sorted(invalid)):
                write_archive(archive, invalid)
                with self.assertRaises(AssertionError):
                    delivery.unpack_ticket(archive, destination)
                self.assertFalse(destination.exists())
        write_archive(archive, expected)
        with ZipFile(archive, 'a') as duplicate:
            with self.assertWarns(UserWarning):
                duplicate.writestr('package.json', expected['package.json'])
        with self.assertRaises(AssertionError):
            delivery.unpack_ticket(archive, destination)
        self.assertFalse(destination.exists())
        write_archive(archive, expected)
        self.assertEqual(delivery.unpack_ticket(archive, destination)['files'], sorted(expected))
        self.assertEqual((destination / 'package-lock.json').read_bytes(), expected['package-lock.json'].encode())

    def test_missing_cache_writes_blocked_report_and_exits_two(self):
        output = self.root / 'evidence'
        with contextlib.redirect_stdout(io.StringIO()), patch.object(delivery, 'docker_preflight') as docker:
            code = delivery.main(['--output', str(output), '--npm-cache', str(self.root / 'missing')])
        self.assertEqual(code, 2)
        docker.assert_not_called()
        report, = output.glob('*/report.json')
        info = json.loads(report.read_text(encoding='utf-8'))
        self.assertEqual((info['result'], info['stage']), ('blocked', 'tools'))

    def test_build_assertion_records_failure_and_exits_one(self):
        output = self.root / 'evidence'
        with contextlib.redirect_stdout(io.StringIO()), patch.object(delivery, 'require_browser_tools'), \
                patch.object(delivery, 'docker_preflight', return_value={'result': 'passed', 'summary': 'Docker ready'}), \
                patch.object(delivery, 'build_workbench', side_effect=AssertionError('expected output missing')):
            code = delivery.main(['--output', str(output)])
        self.assertEqual(code, 1)
        report, = output.glob('*/report.json')
        info = json.loads(report.read_text(encoding='utf-8'))
        self.assertEqual((info['result'], info['stage']), ('failed', 'workbench-build'))
        self.assertIn('expected output missing', info['reason'])

    def test_workbench_reopens_same_origin_and_store(self):
        import urllib.request
        seen = []

        def probe_browser(script, evidence, env, origin, output, phase, state):
            with urllib.request.urlopen(f'{origin}/api/model/status', timeout=2) as response:
                self.assertEqual(response.status, 200)
            seen.append((phase, origin, state))
            return {'result': 'passed'}

        with patch.object(delivery, '_browser', side_effect=probe_browser), \
                patch.object(delivery, 'create_server', wraps=delivery.create_server) as create:
            delivery.run_workbench(self.root, self.root, self.root, self.root, {})
        self.assertEqual([call.args[0] for call in create.call_args_list], [self.root / 'runtime.sqlite3'] * 2)
        self.assertEqual([entry[0] for entry in seen], ['prepare', 'resume'])
        self.assertEqual(seen[0][1:], seen[1][1:])
        self.assertEqual(Path(seen[0][2]).parent, self.root)

    def test_workbench_loopback_socket_closes_even_when_browser_fails(self):
        ports = []

        def failed_browser(script, evidence, env, *arguments):
            port = urlsplit(arguments[0]).port
            with socket.create_connection(('127.0.0.1', port), timeout=2):
                ports.append(port)
            raise AssertionError('browser assertion failed')

        with patch.object(delivery, '_browser', side_effect=failed_browser):
            with self.assertRaisesRegex(AssertionError, 'browser assertion failed'):
                delivery.run_workbench(self.root, self.root, self.root, self.root, {})
        self.assertEqual(len(ports), 1)
        with self.assertRaises(OSError):
            socket.create_connection(('127.0.0.1', ports[0]), timeout=2)
