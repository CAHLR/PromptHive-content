"""Offline migration of the complete private store, including recovery journals.

No AWS operations. Stop BOTH API and worker first. Archives contain instructor
password hashes and private content: transfer privately and never commit them.
"""
import argparse
from contextlib import closing, contextmanager
import fcntl
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import os
import sqlite3
import tarfile
import tempfile


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@contextmanager
def offline_lock(directory):
    with (directory / '.host.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Stop the Course Materials service before taking a backup')
        yield


def backup(directory, output, *, services_stopped=False):
    directory, output = Path(directory).resolve(), Path(output).absolute()
    if not services_stopped:
        raise ValueError('Stop both API and worker; then acknowledge --services-stopped')
    if not directory.is_dir() or not (directory / 'materials.sqlite3').is_file():
        raise ValueError('Expected a Course Materials directory containing materials.sqlite3')
    if output.exists() or output.is_relative_to(directory):
        raise ValueError('Use a new backup path outside the data directory')
    with offline_lock(directory), tempfile.TemporaryDirectory() as temporary:
        snapshot = Path(temporary) / 'materials.sqlite3'
        with closing(sqlite3.connect((directory / 'materials.sqlite3').as_uri() + '?mode=ro', uri=True)) as source:
            active = source.execute("SELECT count(*) FROM materials WHERE status IN ('extracting','compiling','validating','publishing')").fetchone()[0]
            if active:
                raise ValueError('Active/interrupted jobs exist; reconcile their state before migration')
            with closing(sqlite3.connect(snapshot)) as destination:
                source.backup(destination)
                if destination.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise ValueError('SQLite integrity check failed')
        files = {}
        for path in sorted(directory.rglob('*')):
            if path.is_symlink():
                raise ValueError('Symlink in private store; resolve it explicitly before migration')
            if path.is_dir():
                continue
            name = path.relative_to(directory).as_posix()
            if name in ('.host.lock', 'materials.sqlite3-wal', 'materials.sqlite3-shm', 'materials.sqlite3-journal'):
                continue
            if name == '.migration.json' or not path.is_file():
                raise ValueError('Unexpected private store entry')
            files[name] = snapshot if name == 'materials.sqlite3' else path
        receipt = {'format': 1, 'files': {name: digest(path) for name, path in files.items()}}
        output.parent.mkdir(parents=True, exist_ok=True)
        fd, partial = tempfile.mkstemp(prefix='.materials-backup-', dir=output.parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                with tarfile.open(fileobj=stream, mode='w:gz') as archive:
                    for name, path in files.items():
                        archive.add(path, arcname=name, recursive=False)
                    value = json.dumps(receipt, sort_keys=True).encode()
                    entry = tarfile.TarInfo('.migration.json')
                    entry.size, entry.mode = len(value), 0o600
                    archive.addfile(entry, io.BytesIO(value))
                stream.flush()
                os.fsync(stream.fileno())
            # Hard link refuses an existing target, including a concurrent backup.
            os.link(partial, output)
        finally:
            Path(partial).unlink(missing_ok=True)
        return receipt


def restore(archive_path, directory):
    directory = Path(directory).absolute()
    if directory.exists():
        raise ValueError('Restore only into a new directory; existing state is never overwritten')
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.materials-restore-', dir=directory.parent) as temporary:
        stage = Path(temporary) / 'store'
        stage.mkdir(mode=0o700)
        with tarfile.open(archive_path, mode='r:gz') as archive:
            seen = set()
            for entry in archive:
                name = PurePosixPath(entry.name)
                if not entry.isfile() or name.is_absolute() or '..' in name.parts or '\\' in entry.name or entry.name in seen:
                    raise ValueError('Unsafe or duplicate backup member')
                seen.add(entry.name)
                target = stage.joinpath(*name.parts)
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with archive.extractfile(entry) as source, target.open('xb') as output:
                    os.chmod(target, 0o600)
                    while chunk := source.read(1024 * 1024):
                        output.write(chunk)
        receipt = json.loads((stage / '.migration.json').read_text())
        expected = receipt.get('files', {})
        if receipt.get('format') != 1 or set(expected) != seen - {'.migration.json'} or 'materials.sqlite3' not in expected:
            raise ValueError('Invalid backup inventory')
        for name, expected_hash in expected.items():
            if digest(stage / name) != expected_hash:
                raise ValueError('Backup checksum mismatch')
        with closing(sqlite3.connect((stage / 'materials.sqlite3').as_uri() + '?mode=ro', uri=True)) as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Restored SQLite integrity check failed')
        (stage / '.migration.json').unlink()
        if directory.exists():
            raise ValueError('Destination appeared during restore; refusing overwrite')
        stage.rename(directory)
        return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    save = commands.add_parser('backup')
    save.add_argument('--data', type=Path, required=True)
    save.add_argument('--output', type=Path, required=True)
    save.add_argument('--services-stopped', action='store_true')
    load = commands.add_parser('restore')
    load.add_argument('--archive', type=Path, required=True)
    load.add_argument('--data', type=Path, required=True)
    args = parser.parse_args()
    receipt = backup(args.data, args.output, services_stopped=args.services_stopped) if args.action == 'backup' else restore(args.archive, args.data)
    print(json.dumps({'action': args.action, 'verifiedFiles': len(receipt['files'])}))


if __name__ == '__main__':
    main()
