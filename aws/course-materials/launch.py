"""One host, one container, existing API + worker and durable publication state.

Secrets are fetched before either child imports application modules. No shell,
no credentials written into Docker arguments, files, or logs.
"""
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

CONFIG_KEYS = {
    'PROMPTHIVE_FIRESTORE_ENV', 'PROMPTHIVE_APP_VERSION',
    'PROMPTHIVE_SHORT_API_URL', 'PROMPTHIVE_HTTP_BIND', 'PROMPTHIVE_TRUST_PROXY',
    'COURSE_MATERIALS_UPLOAD_BUCKET', 'COURSE_MATERIALS_UPLOAD_REGION',
    'COURSE_DOCS_S3_BUCKET', 'COURSE_MATERIALS_COMPILE_REGION',
    'COURSE_DOCS_RUNTIME_BUCKET', 'COURSE_DOCS_RUNTIME_REGION', 'COURSE_DOCS_RUNTIME_PREFIX',
    'BDA_PROJECT_ARN', 'BDA_PROFILE_ARN', 'AWS_ACCOUNT_ID',
    'SEMANTIC_COMPILER_PROVIDER', 'OPENAI_COMPILER_MODEL', 'OPENAI_COMPILER_MAX_TOKENS',
    'COURSE_MATERIALS_ALLOWED_ORIGINS', 'COURSE_MATERIALS_PROCESSING_ENABLED',
    'COURSE_MATERIALS_PUBLISH_ENABLED', 'EMBEDDING_MODEL', 'EMBEDDING_DIMENSIONS', 'PROMPTHIVE_SHARED_ENABLED',
}
SECRET_KEYS = {'OPENAI_API_KEY', 'COURSE_MATERIALS_SECRET_KEY', 'PROMPTHIVE_MONGO_URI', 'GOOGLE_SERVICE_ACCOUNT_JSON',
               'PROMPTHIVE_AUTHOR_PASSWORD', 'PROMPTHIVE_AUTHOR_EMAILS'}


def environment(config, secrets):
    unknown = set(config) - CONFIG_KEYS
    if unknown:
        raise ValueError('Unsupported configuration keys: ' + ', '.join(sorted(unknown)))
    if any(not isinstance(v, str) for v in config.values()):
        raise ValueError('Configuration values must be strings')
    env = {k: v for k, v in os.environ.items() if k in ('PATH', 'LANG', 'PYTHONUNBUFFERED', 'PYTHONDONTWRITEBYTECODE')}
    env.update(config)
    env.update({k: v for k, v in secrets.items() if k in SECRET_KEYS and isinstance(v, str)})
    if len(env.get('COURSE_MATERIALS_SECRET_KEY', '')) < 32:
        raise ValueError('Materials secret needs COURSE_MATERIALS_SECRET_KEY (32+ characters)')
    for key in ('COURSE_MATERIALS_UPLOAD_BUCKET', 'COURSE_MATERIALS_UPLOAD_REGION',
                'COURSE_DOCS_S3_BUCKET', 'COURSE_MATERIALS_COMPILE_REGION',
                'COURSE_DOCS_RUNTIME_BUCKET', 'COURSE_DOCS_RUNTIME_REGION', 'COURSE_DOCS_RUNTIME_PREFIX'):
        if not env.get(key):
            raise ValueError('Missing ' + key)
    if env.get('SEMANTIC_COMPILER_PROVIDER', 'openai') == 'openai' and not env.get('OPENAI_API_KEY'):
        raise ValueError('Model secret needs OPENAI_API_KEY')
    if not (env.get('BDA_PROFILE_ARN') or env.get('AWS_ACCOUNT_ID')):
        raise ValueError('Missing BDA_PROFILE_ARN or AWS_ACCOUNT_ID')
    # Hosted mode never trusts loopback as an instructor or loads a baked-in .env.
    env.update(COURSE_MATERIALS_LOCAL_DEV='0', COURSE_MATERIALS_UPLOAD_MODE='s3',
               COURSE_MATERIALS_DATA_DIR='/data', COURSE_MATERIALS_PIPELINE_DATA_DIR='/data/pipeline',
               COURSE_MATERIALS_ENV_FILE='/nonexistent/prompthive.env',
               AWS_REGION=env['COURSE_DOCS_RUNTIME_REGION'], AWS_DEFAULT_REGION=env['COURSE_DOCS_RUNTIME_REGION'],
               NPM_CONFIG_CACHE='/tmp/npm-cache')
    env.setdefault('COURSE_MATERIALS_PROCESSING_ENABLED', '0')
    env.setdefault('COURSE_MATERIALS_PUBLISH_ENABLED', '0')
    if env.get('PROMPTHIVE_HTTP_BIND', '127.0.0.1:8082') not in ('127.0.0.1:8082', '0.0.0.0:8082'):
        raise ValueError('Unsupported HTTP bind address')
    if env.get('PROMPTHIVE_SHORT_API_URL'):
        from abscribe_backend.api_gateway import target
        target(env['PROMPTHIVE_SHORT_API_URL'])
    return env


def supervise(env, popen=subprocess.Popen):
    children = []
    stopping = [False]
    def stop(_signum, _frame):
        stopping[0] = True
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, stop)
    try:
        for command in (
            [sys.executable, '-m', 'gunicorn', '--bind', env.get('PROMPTHIVE_HTTP_BIND', '127.0.0.1:8082'), '--workers', '1',
             '--threads', '4', '--timeout', '120', '--error-logfile', '-',
             'abscribe_backend.course_materials_api:create_local_app()'],
            [sys.executable, '-m', 'abscribe_backend.services.course_materials_worker'],
        ):
            children.append(popen(command, cwd='/app', env=env))
        while not stopping[0] and all(child.poll() is None for child in children):
            time.sleep(1)
        return 0 if stopping[0] else 1
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        deadline = time.monotonic() + 20
        for child in children:
            try:
                child.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def secret_arns(config, environ):
    arns = [environ['PROMPTHIVE_API_SECRET_ARN'], environ['PROMPTHIVE_MATERIALS_SECRET_ARN']]
    if config.get('PROMPTHIVE_SHARED_ENABLED') == '1':
        if not environ.get('PROMPTHIVE_DATABASE_SECRET_ARN'):
            raise ValueError('Shared storage requires PROMPTHIVE_DATABASE_SECRET_ARN')
        arns.append(environ['PROMPTHIVE_DATABASE_SECRET_ARN'])
    return list(dict.fromkeys(arns))


def configured_environment():
    import boto3
    config = json.loads(Path('/run/prompthive/config.json').read_text())
    client = boto3.client('secretsmanager', region_name=os.environ['PROMPTHIVE_SECRET_REGION'])
    values = {}
    for arn in secret_arns(config, os.environ):
        values.update({k: v for k, v in json.loads(client.get_secret_value(SecretId=arn)['SecretString']).items() if k in SECRET_KEYS})
    return environment(config, values)


def main():
    env = configured_environment()
    # This file must be on EBS, not the container overlay. Refuse a second host process.
    with Path('/data/.host.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another Course Materials service owns this data directory')
        return supervise(env)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        # Never print provider exceptions, config values or secret contents.
        detail = str(error) if isinstance(error, ValueError) and not isinstance(error, json.JSONDecodeError) else type(error).__name__
        if hasattr(error, 'response') and isinstance(error.response, dict):
            detail = str(getattr(error, 'operation_name', 'AWS request')) + ' (' + str(error.response.get('Error', {}).get('Code', 'Unknown')) + ')'
        print('Course Materials startup failed: ' + detail, file=sys.stderr)
        raise SystemExit(1)
