from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from evals import revision_zip_review as review


FIXTURE = json.loads((review.FILES / 'fixture.json').read_bytes())


def observation():
    return {**deepcopy(FIXTURE['expected']), 'stoppedAt': None, 'pageErrors': [], 'externalRequests': []}


class RevisionZipReviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def test_archives_share_lock_and_differ_only_in_version_snapshot(self):
        versions = review.project_versions(FIXTURE)
        archives = []
        for version in (FIXTURE['selected'], FIXTURE['previous']):
            path = self.root / f'{version}.zip'
            review.pack_revision(path, versions, version)
            target = self.root / version
            target.mkdir()
            review.unpack_revision(path, target, versions)
            with ZipFile(path) as archive:
                archives.append({name: archive.read(name) for name in archive.namelist()})
            self.assertEqual(json.loads((target / 'src/revision.json').read_bytes())['id'], version)
        selected, previous = archives
        self.assertEqual(set(selected), set(previous))
        self.assertEqual(set(name for name in selected if selected[name] != previous[name]), {'src/revision.json'})
        self.assertIn('package-lock.json', selected)
        self.assertIn('README.md', selected)

    def test_rejects_untrusted_members_before_writing(self):
        versions = review.project_versions(FIXTURE)
        path = self.root / 'candidate.zip'
        target = self.root / 'unpack'
        target.mkdir()
        for edits in ({'README.md': None}, {'package.json': b'{}'}, {'../escape': b'unexpected'}):
            with self.subTest(edits=edits):
                files = {**versions[FIXTURE['selected']], **edits}
                with ZipFile(path, 'w') as bundle:
                    for name, content in files.items():
                        if content is not None:
                            bundle.writestr(name, content)
                with self.assertRaises(ValueError):
                    review.unpack_revision(path, target, versions)
                self.assertEqual(list(target.iterdir()), [])
        self.assertFalse((self.root / 'escape').exists())

    def test_draft_is_rejected_even_when_detail_matches(self):
        observed = observation()
        self.assertEqual(review.judge(observed, FIXTURE), [])
        observed['title'] = FIXTURE['versions'][FIXTURE['previous']]['title']
        observed['draftVisible'] = True
        self.assertEqual(review.judge(observed, FIXTURE), ['selected-title'])

    def test_missing_interaction_and_detail_cannot_pass(self):
        observed = observation()
        observed.update(result='待复核', reference='', pageErrors=['Vue error'])
        self.assertEqual(review.judge(observed, FIXTURE), ['page-error', 'detail:result', 'detail:reference'])
        observed['stoppedAt'] = 'detail'
        self.assertIn('interaction:detail', review.judge(observed, FIXTURE))

    def test_failed_draft_build_never_opens_browser(self):
        output = self.root / 'evidence'
        output.mkdir()
        stages = []

        def execute(command, cwd, environment, evidence, stage, timeout):
            stages.append((evidence.name, stage))
            if stage == 'build' and evidence.name == 'reference':
                (cwd / 'dist').mkdir()
                (cwd / 'dist/index.html').touch()
            return int(stage == 'build' and evidence.name == 'wrong-version')

        with patch.object(review.runtime, 'run_logged', side_effect=execute), \
                patch.object(review, 'observe') as browser:
            report = review.run_review(output, FIXTURE, self.root, self.root, 'npm', 'node', {})
        browser.assert_not_called()
        self.assertEqual(stages, [(variant, stage) for variant in ('reference', 'wrong-version')
                                  for stage in ('install', 'typecheck', 'build')])
        self.assertEqual(report['result'], 'failed')
        self.assertEqual(report['candidates']['wrong-version']['exitCodes']['build'], 1)
        self.assertEqual(report['candidates']['reference']['result'], 'not_run')
