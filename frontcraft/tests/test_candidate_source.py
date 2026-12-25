import io
import unittest
from zipfile import ZipFile

from evals.candidate_source import verify_archive


class CandidateSourceTests(unittest.TestCase):
    commit = "1" * 40
    files = {"file.txt": "ce013625030ba8dba906f756967f9e9ca394464a"}

    def bundle(self, entries, comment=commit):
        content = io.BytesIO()
        with ZipFile(content, "w") as archive:
            archive.comment = comment.encode()
            for name, body in entries:
                archive.writestr(name, body)
        return content.getvalue()

    def test_matches_git_blob_bytes_and_commit(self):
        content = self.bundle([("file.txt", b"hello\n")])
        verify_archive(content, self.commit, self.files)
        for commit, files in [("2" * 40, self.files), (self.commit, {}), (self.commit, {**self.files, "missing": ""})]:
            with self.subTest(commit=commit, files=files), self.assertRaises(ValueError):
                verify_archive(content, commit, files)

    def test_rejects_line_ending_change_and_duplicate(self):
        with self.assertRaises(ValueError):
            verify_archive(self.bundle([("file.txt", b"hello\r\n")]), self.commit, self.files)
        with self.assertWarns(UserWarning):
            duplicate = self.bundle([("file.txt", b"hello\n")] * 2)
        with self.assertRaises(ValueError):
            verify_archive(duplicate, self.commit, self.files)
