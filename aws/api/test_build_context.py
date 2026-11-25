"""Build-context regression checks using SAM's actual Docker SDK tar packer.

Run with the Python environment containing SAM/Docker SDK. No daemon or network
is needed; all private-data fixtures below are synthetic.
"""
import tarfile
import tempfile
import unittest
from pathlib import Path
from docker.utils.build import tar

ROOT = Path(__file__).resolve().parents[2]


class BuildContextTests(unittest.TestCase):
    def test_api_and_worker_archives_exclude_private_siblings(self):
        allowed = [
            'aws/api/Dockerfile', 'aws/api/requirements.txt',
            'aws/jobs/Dockerfile', 'aws/jobs/requirements.txt',
            'aws/course-materials/Dockerfile', 'aws/course-materials/requirements.txt',
            'aws/course-materials/launch.py',
            'aws/shared/storage.py', 'aws/shared/backup.py',
            'abscribe_backend/abscribe_backend/shared_api.py',
            'abscribe_backend/abscribe_backend/api_gateway.py',
            'abscribe_backend/abscribe_backend/services/cloud_events.py',
            'abscribe_backend/abscribe_backend/services/event_logger.py',
            'abscribe_backend/abscribe_backend/services/prompt_library_firestore.py',
            'abscribe_backend/abscribe_backend/models/document.py',
            'abscribe_backend/abscribe_backend/models/authentication_models/user.py',
            'abscribe_backend/abscribe_backend/database/mongo_connection.py',
            'aws/course-materials/manage.py', 'aws/course-materials/storage.py',
            'abscribe_backend/course_materials_pipeline/UPSTREAM.json',
            'abscribe_backend/abscribe_backend/course_materials_api.py',
            'abscribe_backend/abscribe_backend/services/course_materials_auth.py',
            'abscribe_backend/abscribe_backend/services/course_materials_import.py',
            'abscribe_backend/course_materials_pipeline/scripts/providers/openai-provider.mjs',
            'abscribe_backend/course_materials_pipeline/schemas/learning-object.schema.json',
            'abscribe_backend/abscribe_backend/serverless_api.py',
            'abscribe_backend/abscribe_backend/services/cloud_jobs.py',
            'abscribe_backend/abscribe_backend/services/question_difficulty/difficulty_service.py',
            'abscribe_backend/abscribe_backend/services/question_difficulty/run_rasch.R',
            'abscribe_backend/abscribe_backend/services/question_difficulty/final_answer.py',
            'abscribe_backend/abscribe_backend/services/question_difficulty/anchors/anchor_params.csv',
            'abscribe_backend/abscribe_backend/services/question_difficulty/reference/human_item_params.csv',
        ]
        excluded = [
            '.env', '.aws/credentials', '.git/config',
            'aws/shared/.env', 'aws/shared/database-secret.json',
            'abscribe_backend/instance/shared-backups/private/document.bson',
            'abscribe_backend/abscribe_backend/database/.env',
            'abscribe_backend/abscribe_backend/models/private.json',
            'abscribe_backend/abscribe_backend/models/authentication_models/.env',
            'abscribe_backend/abscribe_backend/database/__pycache__/private.pyc',
            'abscribe_backend/.env', 'abscribe_backend/.env.course-materials',
            'abscribe_backend/instance/materials.sqlite3',
            'abscribe_backend/instance/course-materials/pipeline/documents/assets/figures/physics7a-17.5/rectified_image_2.png',
            'abscribe_backend/abscribe_backend/credentials.json',
            'abscribe_backend/abscribe_backend/services/service_account_file.json',
            'abscribe_backend/abscribe_backend/services/question_difficulty/anchors/private-run/responses.csv',
            'frontend/node_modules/private.txt',
            'abscribe_backend/course_materials_pipeline/.env',
            'abscribe_backend/course_materials_pipeline/node_modules/private.txt',
            'abscribe_backend/course_materials_pipeline/documents/raw/private.pdf',
            'abscribe_backend/course_materials_pipeline/scripts/private/credentials.json',
        ]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / '.dockerignore').write_text((ROOT / '.dockerignore').read_text())
            for name in allowed + excluded:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('SYNTHETIC_PRIVATE_SENTINEL' if name in excluded else 'public fixture')
            for dockerfile in ['aws/api/Dockerfile', 'aws/jobs/Dockerfile', 'aws/course-materials/Dockerfile']:
                with self.subTest(dockerfile=dockerfile):
                    patterns = [line for line in (root / '.dockerignore').read_text().splitlines() if line and not line.startswith('#')]
                    archive = tar(str(root), exclude=patterns, dockerfile=(dockerfile, None))
                    try:
                        with tarfile.open(fileobj=archive) as contents:
                            names = set(contents.getnames())
                            for name in allowed:
                                self.assertIn(name, names)
                            for name in excluded:
                                self.assertNotIn(name, names)
                        archive.seek(0)
                        self.assertNotIn(b'SYNTHETIC_PRIVATE_SENTINEL', archive.read())
                    finally:
                        archive.close()


if __name__ == '__main__':
    unittest.main()
