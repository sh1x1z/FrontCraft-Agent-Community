"""Freeze and verify an offline evaluation holdout kept outside Git checkouts."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys


REPO = Path(__file__).resolve().parents[2]
ROLES = ('inputs', 'judgments')
TASK_FILES = tuple(f'{index:02}.md' for index in range(1, 7))
FILE_IDS = {f'{role}/{name}' for role in ROLES for name in TASK_FILES}
MANIFEST = 'manifest.json'
SHA256 = re.compile(r'[0-9a-f]{64}')


class HoldoutError(ValueError):
    pass


def external_root(directory):
    absolute = directory.absolute()
    resolved = absolute.resolve()
    for candidate in (absolute, resolved):
        if candidate.is_relative_to(REPO) or any(
            (parent / '.git').exists() or (parent / '.git').is_symlink()
            for parent in (candidate, *candidate.parents)
        ):
            raise HoldoutError('keep the holdout outside Git checkouts')
    if resolved != absolute or not resolved.is_dir():
        raise HoldoutError('use a regular holdout directory and its direct path')
    return resolved


def plain_path(path, label, *, directory=False):
    kind = 'directory' if directory else 'file'
    if path.is_symlink() or path.resolve() != path:
        raise HoldoutError(f'not a regular {kind}: {label}')
    if not path.exists():
        raise HoldoutError(f'missing: {label}')
    if not (path.is_dir() if directory else path.is_file()):
        raise HoldoutError(f'not a regular {kind}: {label}')
    return path


def reject_extra_entries(directory, allowed, label):
    if any(entry.name not in allowed for entry in directory.iterdir()):
        raise HoldoutError(f'unexpected entry in {label}')


def file_fingerprints(root):
    reject_extra_entries(root, (*ROLES, MANIFEST), 'holdout directory')
    fingerprints = {}
    for role in ROLES:
        folder = plain_path(root / role, role, directory=True)
        reject_extra_entries(folder, TASK_FILES, role)
        for name in TASK_FILES:
            label = f'{role}/{name}'
            contents = plain_path(folder / name, label).read_bytes()
            try:
                filled = contents.decode('utf-8-sig').strip()
            except UnicodeError:
                raise HoldoutError(f'not UTF-8: {label}') from None
            if not filled:
                raise HoldoutError(f'empty: {label}')
            fingerprints[label] = hashlib.sha256(contents).hexdigest()
    return fingerprints


def freeze(root):
    target = root / MANIFEST
    if target.exists() or target.is_symlink():
        raise HoldoutError('manifest.json already exists; original was not overwritten')
    fingerprints = file_fingerprints(root)
    now = datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    manifest = {'schemaVersion': 1, 'frozenAtUtc': now, 'files': fingerprints}
    contents = (json.dumps(manifest, indent=2, sort_keys=True) + '\n').encode('utf-8')
    try:
        with target.open('xb') as output:
            output.write(contents)
    except FileExistsError:
        raise HoldoutError('manifest.json already exists; original was not overwritten') from None
    return hashlib.sha256(contents).hexdigest()


def frozen_fingerprints(contents):
    try:
        manifest = json.loads(contents)
        if not isinstance(manifest, dict) or set(manifest) != {'schemaVersion', 'frozenAtUtc', 'files'}:
            raise ValueError
        if type(manifest['schemaVersion']) is not int or manifest['schemaVersion'] != 1:
            raise ValueError
        timestamp = manifest['frozenAtUtc']
        if not isinstance(timestamp, str) or not timestamp.endswith('Z'):
            raise ValueError
        datetime.fromisoformat(timestamp)
        fingerprints = manifest['files']
        if not isinstance(fingerprints, dict) or set(fingerprints) != FILE_IDS or not all(
            isinstance(digest, str) and SHA256.fullmatch(digest) for digest in fingerprints.values()
        ):
            raise ValueError
    except (ValueError, RecursionError):
        raise HoldoutError('invalid manifest') from None
    return fingerprints


def verify(root, expected):
    expected = expected.lower()
    if not SHA256.fullmatch(expected):
        raise HoldoutError('expected manifest fingerprint must be 64 hex digits')
    contents = plain_path(root / MANIFEST, MANIFEST).read_bytes()
    if hashlib.sha256(contents).hexdigest() != expected:
        raise HoldoutError('manifest fingerprint does not match the independently saved value')
    original = frozen_fingerprints(contents)
    current = file_fingerprints(root)
    for label, digest in current.items():
        if digest != original[label]:
            raise HoldoutError(f'changed: {label}')
    return len(current)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    freeze_cli = commands.add_parser('freeze', help='write manifest.json and print its SHA-256')
    verify_cli = commands.add_parser('verify', help='compare the independently saved fingerprint and file bytes')
    for command in (freeze_cli, verify_cli):
        command.add_argument('directory', type=Path)
    verify_cli.add_argument('--expected-manifest-sha256', required=True)
    args = parser.parse_args(argv)
    try:
        root = external_root(args.directory)
        if args.command == 'freeze':
            print(freeze(root))
        else:
            count = verify(root, args.expected_manifest_sha256)
            print(f'Verified: {count} files match the frozen manifest.')
    except HoldoutError as exc:
        print(f'Holdout: {exc}', file=sys.stderr)
        return 1
    except (OSError, RuntimeError):
        # OS and path errors may embed private paths; never forward them to the terminal.
        print('Holdout: could not access the directory or its files', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
