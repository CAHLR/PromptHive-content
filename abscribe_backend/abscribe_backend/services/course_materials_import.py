"""Register existing CLI artifacts for read-only library review. Never compile/publish.

Run on the designated host, with the service stopped and the same environment.
Runtime checks are GETs only. Import status is distinct from publication approval.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import ijson
from .course_materials import MaterialStore, DOCUMENT_TYPES, VISIBILITIES, pipeline_package_root, pipeline_data_root, source_snapshot
from .course_materials_review import file_hash, ensure_index


def safe_file(root, relative):
    if not isinstance(relative, str) or not relative or '\\' in relative or Path(relative).is_absolute() or '..' in Path(relative).parts:
        raise ValueError('Unsafe manifest/artifact path')
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError('Missing or unsafe manifest/artifact file')
    return path


def bindings(plans, document_id):
    result = {}
    for course in plans:
        if course.get('editor') or course.get('courseName', '').startswith('!!'):
            continue
        for lesson in course.get('lessons', []):
            if not lesson.get('type') and lesson.get('id') and document_id in lesson.get('chat_documents', []):
                result.setdefault(course['courseName'], set()).add(lesson['id'])
    return {name: sorted(ids) for name, ids in result.items()}


def references(compiled):
    assets = set()
    document_id = None
    with compiled.open('rb') as stream:
        for prefix, event, value in ijson.parse(stream):
            if prefix == 'document_id' and event == 'string': document_id = value
            if event == 'string' and prefix.split('.')[-1] in ('path', 'csv_path', 'crop_path') and value.startswith('assets/'):
                assets.add(value)
    return document_id, assets


def runtime_check(client, bucket, prefix, manifest, plans, document_id, local_hash, local_entry):
    result = {'checkedAt': time.time(), 'status': 'not_registered', 'boundLessonCount': 0,
              'assetsVerified': False, 'compiledMatchesLocal': False}
    entry = manifest.get(document_id)
    if not entry: return result
    relative = entry.get('compiled', '')
    if not isinstance(relative, str) or not relative.startswith('compiled/') or Path(relative).is_absolute() or '..' in Path(relative).parts or '\\' in relative:
        return {**result, 'status': 'verification_failed', 'reason': 'Unsafe runtime compiled path'}
    try:
        response = client.get_object(Bucket=bucket, Key=prefix+'/'+relative)
        digest = hashlib.sha256()
        with tempfile.SpooledTemporaryFile(max_size=1024*1024) as temporary:
            body = response['Body']
            try:
                for block in iter(lambda: body.read(1024*1024), b''):
                    digest.update(block); temporary.write(block)
            finally: body.close()
            temporary.seek(0)
            identity = None
            for path, event, value in ijson.parse(temporary):
                if path == 'document_id' and event == 'string': identity = value
        if identity != document_id: raise ValueError('Runtime document identity mismatch')
        assigned = bindings(plans, document_id)
        return {**result, 'status': 'reference_found', 'compiledHash': digest.hexdigest(),
                'compiledMatchesLocal': digest.hexdigest() == local_hash,
                'manifestMatchesLocal': entry == local_entry,
                'boundLessonCount': sum(len(ids) for ids in assigned.values())}
    except Exception as error:
        code = getattr(error, 'response', {}).get('Error', {}).get('Code')
        return {**result, 'status': 'verification_failed', 'reason': code or type(error).__name__}


def import_one(store, root, snapshot, document_id, entry, validation, owner, runtime, apply=False):
    existing = next((record for record in store.list() if record['documentId'] == document_id), None)
    if existing is not None: return existing  # Includes hidden/deleted records; never resurrect or overwrite.
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', document_id):
        raise ValueError('Unsupported document ID')
    if entry.get('document_type') not in DOCUMENT_TYPES or entry.get('visibility') not in VISIBILITIES:
        raise ValueError('Missing/unsupported manifest type or visibility; metadata required')
    if not isinstance(entry.get('title'), str) or not entry['title'].strip():
        raise ValueError('Manifest title required')
    source = safe_file(root / 'documents', entry['source'])
    compiled = safe_file(root / 'documents', entry['compiled'])
    identity, assets = references(compiled)
    if identity != document_id: raise ValueError('Local compiled document identity mismatch')
    assigned = bindings(snapshot['plans'], document_id)
    if len(assigned) > 1:
        raise ValueError('Multiple-course bindings require an explicit import mapping')
    # Unassigned materials retain the manifest course code. Do not guess a catalog course.
    name = next(iter(assigned), entry.get('course', ''))
    if not isinstance(name, str) or not name: raise ValueError('Course metadata required')
    record_id = 'ph-import-'+hashlib.sha256(document_id.encode()).hexdigest()[:32]
    compiled_hash = file_hash(compiled)
    now = time.time()
    record = {'id': record_id, 'documentId': document_id, 'owner': owner,
              'title': entry['title'], 'author': entry.get('author', ''), 'documentType': entry['document_type'],
              'visibility': entry['visibility'], 'courseName': name,
              'courseId': hashlib.sha256(name.encode()).hexdigest()[:20] if assigned else '',
              'lessonIds': assigned.get(name, []), 'filename': source.name, 'fileSize': source.stat().st_size,
              'contentType': 'application/pdf', 'storage': 'imported', 'sha256': file_hash(source),
              'status': 'imported', 'imported': True, 'importedAt': now,
              'importSource': {'manifestEntry': entry, 'unassigned': not bool(assigned)},
              'runtimeReference': runtime, 'reviewAvailable': True, 'approval': None,
              'attempt': 0, 'error': None, 'createdAt': now, 'updatedAt': now,
              'manifestHash': snapshot['manifestHash'], 'coursePlansHash': snapshot['coursePlansHash'],
              'history': [{'status': 'imported', 'at': now}]}
    relative_compiled = f'compiled/{document_id}.json'
    artifacts = {relative_compiled: compiled_hash}
    warnings = list(validation.get('warnings', []))
    available_assets = {}
    for relative in sorted(assets):
        try: available_assets[relative] = safe_file(root / 'documents', relative)
        except ValueError: warnings.append('Missing local source asset: '+relative)
    for relative, path in available_assets.items(): artifacts[relative] = file_hash(path)
    metadata = {'documentId': document_id, 'compiledHash': compiled_hash, 'artifacts': artifacts,
                'validation': {'ok': validation.get('ok') is True and validation.get('schemaOk') is True,
                               'errors': validation.get('errors', []), 'warnings': warnings},
                'uncertainties': ['Imported CLI output: no instructor approval or publication is implied.']}
    fingerprint = hashlib.sha256(json.dumps({'entry': entry, 'artifacts': artifacts}, sort_keys=True).encode()).hexdigest()
    target = store.directory / record_id
    if apply:
        if target.exists():
            marker = target / 'import-origin.json'
            if not marker.is_file() or json.loads(marker.read_text()).get('fingerprint') != fingerprint:
                raise ValueError('Existing import workspace differs; refusing overwrite')
        else:
            with tempfile.TemporaryDirectory(prefix='.material-import-', dir=store.directory) as temporary:
                stage = Path(temporary) / 'workspace'; stage.mkdir(mode=0o700)
                sources = {relative_compiled: compiled, **available_assets}
                for relative, original in sources.items():
                    destination = stage / 'documents' / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(original, destination)
                    if file_hash(destination) != artifacts[relative]: raise ValueError('Source changed while importing')
                (stage/'review.json').write_text(json.dumps(metadata))
                (stage/'import-origin.json').write_text(json.dumps({'fingerprint': fingerprint}))
                ensure_index(stage, record, metadata)
                stage.rename(target)
        store.insert(record)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--owner', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    from .course_materials_auth import account
    store = MaterialStore(os.environ['COURSE_MATERIALS_DATA_DIR'])
    actor = account(store, args.owner)
    if not actor or not actor['active'] or not actor['admin']:
        raise SystemExit('Import requires an active provisioned administrator')
    root = pipeline_data_root(); snapshot = source_snapshot()
    # Same lock as the hosted supervisor: imports run offline, never alongside a worker.
    import fcntl
    with (store.directory / '.host.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        destination = store.directory / 'import-reports'; destination.mkdir(mode=0o700, exist_ok=True)
        run = str(time.time_ns()); validation_path = destination / (run+'-validation.json')
        if args.apply:
            import sqlite3
            from contextlib import closing
            with store.connect() as source, closing(sqlite3.connect(destination/(run+'-before.sqlite3'))) as backup:
                source.backup(backup)
            os.chmod(destination/(run+'-before.sqlite3'), 0o600)
        command = ['npm', 'run', 'validate-docs', '--', '--report', str(validation_path)]
        checked = subprocess.run(command, cwd=pipeline_package_root(), capture_output=True, text=True, timeout=600)
        if checked.returncode not in (0, 1) or not validation_path.is_file():
            raise SystemExit('Existing validator failed; no records imported')
        reports = {v['document_id']: v for v in json.loads(validation_path.read_text())['results']}
        import boto3
        client = boto3.client('s3', region_name=os.environ['COURSE_DOCS_RUNTIME_REGION'])
        bucket = os.environ['COURSE_DOCS_RUNTIME_BUCKET']; prefix = os.environ.get('COURSE_DOCS_RUNTIME_PREFIX', 'documents').strip('/')
        def configuration(name):
            body = client.get_object(Bucket=bucket, Key=prefix+'/'+name)['Body']
            try: return json.loads(body.read())
            finally: body.close()
        manifest, plans = configuration('manifest.json'), configuration('coursePlans.json')
        existing = {r['documentId'] for r in store.list()}
        def inspect(item):
            document_id, entry = item
            if document_id in existing: return document_id, entry, None
            try:
                compiled = safe_file(root/'documents', entry['compiled'])
                return document_id, entry, runtime_check(client,bucket,prefix,manifest,plans,document_id,file_hash(compiled),entry)
            except (ValueError, KeyError): return document_id, entry, {'status': 'verification_failed', 'reason': 'Local compiled file unavailable'}
        summary = {'applied': args.apply, 'imported': [], 'skippedExisting': [], 'failed': [], 'unassigned': [], 'runtimeReferences': 0, 'runtimeMatchingLocal': 0}
        with ThreadPoolExecutor(max_workers=4) as pool:
            for document_id, entry, runtime in pool.map(inspect, snapshot['manifest'].items()):
                if document_id in existing: summary['skippedExisting'].append(document_id); continue
                try:
                    record = import_one(store,root,snapshot,document_id,entry,reports.get(document_id,{}),args.owner,runtime,args.apply)
                    summary['imported'].append(document_id)
                    if not record['lessonIds']: summary['unassigned'].append(document_id)
                    if runtime.get('status') == 'reference_found': summary['runtimeReferences'] += 1
                    if runtime.get('compiledMatchesLocal'): summary['runtimeMatchingLocal'] += 1
                except Exception as error:
                    summary['failed'].append({'documentId':document_id,'error':str(error)})
        after = source_snapshot()
        if (after['manifestHash'],after['coursePlansHash']) != (snapshot['manifestHash'],snapshot['coursePlansHash']):
            raise SystemExit('Shared configuration changed during import; inspect report before continuing')
        (destination/(run+'-import.json')).write_text(json.dumps(summary,indent=2))
        print(json.dumps(summary))
        return bool(summary['failed'])


if __name__ == '__main__':
    raise SystemExit(main())
