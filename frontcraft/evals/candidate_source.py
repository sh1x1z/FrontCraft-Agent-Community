"""Prepare a local, unpublished source ZIP from a pinned Git commit."""

import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile


def verify_archive(content: bytes, commit: str, files: dict[str, str]) -> None:
    with ZipFile(io.BytesIO(content)) as archive:
        if archive.comment != commit.encode("ascii"):
            raise ValueError("ZIP commit mismatch")
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        if sorted(entry.filename for entry in entries) != sorted(files):
            raise ValueError("ZIP file list differs from the Git tree")
        for entry in entries:
            body = archive.read(entry)
            # Git blob IDs cover the object header as well as the file bytes.
            header = f"blob {len(body)}\0".encode("ascii")
            if hashlib.sha1(header + body).hexdigest() != files[entry.filename]:
                raise ValueError(f"ZIP content mismatch: {entry.filename}")


def prepare(expected: str, output: Path) -> dict:
    root = Path(__file__).resolve().parents[2]

    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", *args], cwd=root)

    commit = git("rev-parse", "--verify", "HEAD").decode().strip()
    if commit != expected or len(commit) != 40:
        raise ValueError("Expected the full SHA of the checked out commit")
    if output.resolve().is_relative_to(root) or output.suffix.lower() != ".zip":
        raise ValueError("Choose a new ZIP outside this checkout")
    files = {}
    for record in git("ls-tree", "-rz", commit).split(b"\0"):
        if not record:
            continue
        metadata, name = record.split(b"\t", 1)
        mode, kind, oid = metadata.decode("ascii").split()
        if mode not in {"100644", "100755"} or kind != "blob":
            raise ValueError("Only regular tracked files can be packaged")
        files[name.decode("utf-8")] = oid
    content = git("-c", "core.autocrlf=false", "archive", "--format=zip", commit)
    verify_archive(content, commit, files)
    with output.open("xb") as stream:
        stream.write(content)
    return {"commit": commit, "files": len(files), "sha256": hashlib.sha256(content).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-commit", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.expected_commit, args.output)))
