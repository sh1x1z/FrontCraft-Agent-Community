import unittest

from evals.ticket_trial_archive import read_archive, summarize
from evals.ticket_trial_manifest import manifest


class ArchiveTests(unittest.TestCase):
    def test_retest_is_separate_and_bound_to_new_sequence(self):
        refs = manifest(live_revision=True)
        archive = read_archive(retest=True)
        report = summarize(archive, refs, retest=True)
        self.assertTrue(report["semanticPass"])
        self.assertEqual((report["passedCases"], report["passedTurns"], report["validDecisions"]), (16, 22, 22))
        self.assertEqual(report["byTarget"]["rejected"], {"passed": 5, "total": 5})
        self.assertEqual(report["verifiedBuildAndBrowser"], 12)
        self.assertEqual(report["estimateMicroCny"], 44402)
        self.assertIsNone(report["actualBillingMicroCny"])
        with self.assertRaises(ValueError):
            summarize(archive, manifest(), retest=True)
        for patch in ({"ordinal": 2}, {"scopeBlocked": True}, {"savedSpecExact": False}):
            archive = read_archive(retest=True)
            archive["turns"][0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                summarize(archive, refs, retest=True)

    def test_first_run(self):
        report = summarize(read_archive(), manifest())
        self.assertEqual(report["failures"], ["P09.1", "P11.1", "P12.1"])
        self.assertFalse(report["semanticPass"])
        self.assertEqual((report["passedCases"], report["passedTurns"], report["validDecisions"]), (13, 19, 20))
        self.assertEqual(report["byTarget"]["rejected"], {"passed": 2, "total": 5})
        self.assertEqual(report["verifiedBuildAndBrowser"], 12)
        self.assertEqual(report["estimateMicroCny"], 43310)
        self.assertIsNone(report["actualBillingMicroCny"])

    def test_missing_or_inconsistent_evidence(self):
        refs = manifest()
        for patch in ({"hash": "0" * 64}, {"estimate": 0}, {"passed": True}, {"input": None}, {"ordinal": 1}):
            archive = read_archive()
            archive["turns"][10].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                summarize(archive, refs)
        archive = read_archive()
        archive["turns"].pop()
        with self.assertRaises(ValueError):
            summarize(archive, refs)
