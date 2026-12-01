"""Run existing instructor/recovery CLIs with the same hosted environment."""
import os
import sys
from launch import configured_environment


COMMANDS = {'account': 'abscribe_backend.services.course_materials_auth',
            'import-materials': 'abscribe_backend.services.course_materials_import',
            'recover': 'abscribe_backend.services.course_materials_recovery'}


if __name__ == '__main__':
    if len(sys.argv) < 2 or sys.argv[1] not in (*COMMANDS, 'pipeline'):
        raise SystemExit('Usage: python /app/manage.py account|recover|pipeline|import-materials [arguments]')
    env = configured_environment()
    if sys.argv[1] == 'pipeline':
        if len(sys.argv) < 3 or sys.argv[2] not in ('sync-config', 'compile-docs', 'validate-docs', 'embed-docs', 'publish-docs'):
            raise SystemExit('Choose an existing pipeline npm script')
        os.chdir('/app/course_materials_pipeline')
        os.execvpe('npm', ['npm', 'run', sys.argv[2], '--', *sys.argv[3:]], env)
    os.execvpe(sys.executable, [sys.executable, '-m', COMMANDS[sys.argv[1]], *sys.argv[2:]], env)
