"""Offline checks for hosted configuration and private-store migration."""
import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + '.py'))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


launch, storage = module('launch'), module('storage')


def config():
    return {
        'COURSE_MATERIALS_UPLOAD_BUCKET': 'existing-upload', 'COURSE_MATERIALS_UPLOAD_REGION': 'us-west-2',
        'COURSE_DOCS_S3_BUCKET': 'existing-staging', 'COURSE_MATERIALS_COMPILE_REGION': 'us-west-2',
        'COURSE_DOCS_RUNTIME_BUCKET': 'existing-runtime', 'COURSE_DOCS_RUNTIME_REGION': 'us-west-1',
        'COURSE_DOCS_RUNTIME_PREFIX': 'documents', 'BDA_PROFILE_ARN': 'existing-profile',
    }


class ConfigurationTests(unittest.TestCase):
    def test_hosted_auth_and_explicit_paths_cannot_inherit_dev_bypass(self):
        with patch.dict(os.environ, {'COURSE_MATERIALS_LOCAL_DEV': '1', 'AWS_PROFILE': 'local-only', 'COMPILER_DRY_RUN': '1'}):
            env = launch.environment(config(), {'OPENAI_API_KEY': 'test-key', 'COURSE_MATERIALS_SECRET_KEY': 's' * 32, 'UNRELATED_SECRET': 'not-forwarded'})
        self.assertEqual(env['COURSE_MATERIALS_LOCAL_DEV'], '0')
        self.assertEqual(env['COURSE_MATERIALS_UPLOAD_MODE'], 's3')
        self.assertEqual(env['COURSE_MATERIALS_DATA_DIR'], '/data')
        self.assertEqual(env['COURSE_MATERIALS_PIPELINE_DATA_DIR'], '/data/pipeline')
        self.assertEqual(env['COURSE_MATERIALS_PROCESSING_ENABLED'], '0')
        self.assertEqual(env['COURSE_MATERIALS_PUBLISH_ENABLED'], '0')
        self.assertEqual(env['COURSE_MATERIALS_COMPILE_REGION'], 'us-west-2')
        self.assertEqual(env['AWS_REGION'], 'us-west-1')
        for name in ('AWS_PROFILE', 'COMPILER_DRY_RUN', 'UNRELATED_SECRET'):
            self.assertNotIn(name, env)

    def test_rejects_missing_secrets_and_unsupported_environment_injection(self):
        with self.assertRaisesRegex(ValueError, 'SECRET_KEY'):
            launch.environment(config(), {})
        with self.assertRaisesRegex(ValueError, 'Unsupported'):
            launch.environment({**config(), 'COURSE_MATERIALS_LOCAL_DEV': '1'}, {})
        with self.assertRaisesRegex(ValueError, 'OPENAI_API_KEY'):
            launch.environment(config(), {'COURSE_MATERIALS_SECRET_KEY': 's' * 32})
        missing = config()
        del missing['COURSE_DOCS_RUNTIME_PREFIX']
        with self.assertRaisesRegex(ValueError, 'COURSE_DOCS_RUNTIME_PREFIX'):
            launch.environment(missing, {'OPENAI_API_KEY': 'test', 'COURSE_MATERIALS_SECRET_KEY': 's' * 32})

    def test_existing_google_secret_is_forwarded_server_side(self):
        secret = {'OPENAI_API_KEY': 'test', 'COURSE_MATERIALS_SECRET_KEY': 's' * 32,
                  'GOOGLE_SERVICE_ACCOUNT_JSON': '{"type":"service_account"}'}
        env = launch.environment(config(), secret)
        self.assertEqual(env['GOOGLE_SERVICE_ACCOUNT_JSON'], secret['GOOGLE_SERVICE_ACCOUNT_JSON'])

    def test_supervisor_stops_sibling_when_worker_exits(self):
        class Child:
            def __init__(self, failed=False): self.failed, self.terminated = failed, False
            def poll(self): return 1 if self.failed else None
            def terminate(self): self.terminated = True
            def wait(self, timeout=None): return 0
        api, worker = Child(), Child(True)
        commands = []
        def popen(command, **kwargs):
            commands.append((command, kwargs))
            return api if len(commands) == 1 else worker
        with patch.object(launch.signal, 'signal'):
            self.assertEqual(launch.supervise({'test': 'value'}, popen), 1)
        self.assertTrue(api.terminated)
        self.assertIn('127.0.0.1:8082', commands[0][0])
        self.assertEqual(commands[1][0][-1], 'abscribe_backend.services.course_materials_worker')
        self.assertEqual(commands[0][1]['env'], commands[1][1]['env'])


class SharedSecretTests(unittest.TestCase):
    def test_disabled_shared_storage_does_not_request_database_credentials(self):
        env={'PROMPTHIVE_API_SECRET_ARN':'api','PROMPTHIVE_MATERIALS_SECRET_ARN':'session','PROMPTHIVE_DATABASE_SECRET_ARN':'database'}
        self.assertEqual(launch.secret_arns({'PROMPTHIVE_SHARED_ENABLED':'0'},env),['api','session'])
        self.assertEqual(launch.secret_arns({'PROMPTHIVE_SHARED_ENABLED':'1'},env),['api','session','database'])

    def test_enabled_shared_storage_requires_an_explicit_secret(self):
        with self.assertRaisesRegex(ValueError,'PROMPTHIVE_DATABASE_SECRET_ARN'):
            launch.secret_arns({'PROMPTHIVE_SHARED_ENABLED':'1'},{'PROMPTHIVE_API_SECRET_ARN':'api','PROMPTHIVE_MATERIALS_SECRET_ARN':'session'})


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data = self.root / 'source'
        self.data.mkdir()
        with sqlite3.connect(self.data / 'materials.sqlite3') as db:
            db.execute('CREATE TABLE materials(id TEXT, status TEXT, data TEXT)')
            db.execute("INSERT INTO materials VALUES ('ph-existing','publication_uncertain','unchanged')")
            db.execute('CREATE TABLE instructors(id TEXT, password_hash TEXT)')
            db.execute("INSERT INTO instructors VALUES ('teacher','hashed-password')")
        db.close()
        self.files = {'ph-existing/documents/raw/ph-existing.pdf': b'%PDF-1.4 test',
                      'pipeline/documents/manifest.json': b'{"existing":{"title":"Keep me"}}',
                      'pipeline/coursePlans.json': b'[{"courseName":"Keep course","lessons":[]}]',
                      'pipeline/publication-state/cli-publication.json': b'{"phase":"activating","documentId":"ph-existing"}',
                      'ph-existing/review.json': b'{"validation":{"ok":true}}'}
        for name, value in self.files.items():
            target = self.data / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(value)
        self.archive = self.root / 'private.tar.gz'

    def test_round_trip_preserves_accounts_bindings_and_unresolved_journal(self):
        saved = storage.backup(self.data, self.archive, services_stopped=True)
        restored = self.root / 'restored'
        receipt = storage.restore(self.archive, restored)
        self.assertEqual(saved, receipt)
        self.assertEqual(self.archive.stat().st_mode & 0o777, 0o600)
        for name, value in self.files.items():
            self.assertEqual((restored / name).read_bytes(), value)
            self.assertEqual((self.data / name).read_bytes(), value)
        with sqlite3.connect(restored / 'materials.sqlite3') as db:
            self.assertEqual(db.execute('SELECT password_hash FROM instructors').fetchone()[0], 'hashed-password')
            self.assertEqual(db.execute('SELECT status FROM materials').fetchone()[0], 'publication_uncertain')
        db.close()
        self.assertFalse((restored / '.host.lock').exists())

    def test_backup_requires_stopped_services_and_refuses_live_host_lock(self):
        with self.assertRaisesRegex(ValueError, 'Stop both'):
            storage.backup(self.data, self.archive)
        with (self.data / '.host.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError, 'Stop the'):
                storage.backup(self.data, self.archive, services_stopped=True)

    def test_refuses_active_jobs_and_existing_destination(self):
        with sqlite3.connect(self.data / 'materials.sqlite3') as db:
            db.execute("UPDATE materials SET status='publishing'")
        db.close()
        with self.assertRaisesRegex(ValueError, 'Active/interrupted'):
            storage.backup(self.data, self.archive, services_stopped=True)
        with self.assertRaisesRegex(ValueError, 'never overwritten'):
            storage.restore(self.archive, self.data)

    def test_refuses_symlinks_and_path_traversal(self):
        (self.data / 'linked').symlink_to(self.data / 'materials.sqlite3')
        with self.assertRaisesRegex(ValueError, 'Symlink'):
            storage.backup(self.data, self.archive, services_stopped=True)
        with tarfile.open(self.archive, 'w:gz') as archive:
            entry = tarfile.TarInfo('../escape')
            entry.size = 1
            archive.addfile(entry, io.BytesIO(b'x'))
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            storage.restore(self.archive, self.root / 'restored')
        self.assertFalse((self.root / 'escape').exists())

    def test_detects_corrupt_content_before_exposing_restored_store(self):
        storage.backup(self.data, self.archive, services_stopped=True)
        corrupt = self.root / 'corrupt.tar.gz'
        with tarfile.open(self.archive, 'r:gz') as source, tarfile.open(corrupt, 'w:gz') as target:
            for entry in source:
                value = source.extractfile(entry).read()
                if entry.name.endswith('manifest.json'):
                    value = b'corrupted'
                    entry.size = len(value)
                target.addfile(entry, io.BytesIO(value))
        with self.assertRaisesRegex(ValueError, 'checksum'):
            storage.restore(corrupt, self.root / 'restored')
        self.assertFalse((self.root / 'restored').exists())


if __name__ == '__main__':
    unittest.main()
