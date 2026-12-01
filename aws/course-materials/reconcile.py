"""Offline, reversible isolation of unpublished CLI work. S3 access is GET-only.

Preserve the full draft tree, not just its manifest: the global publisher includes
all local compiled artifacts. Imported review snapshots and SQLite are untouched.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil


def digest(data):
    return hashlib.sha256(data).hexdigest()


def hashes(root):
    return {'manifest': digest((root/'documents/manifest.json').read_bytes()),
            'plans': digest((root/'coursePlans.json').read_bytes())}


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name+'.tmp')
    with temporary.open('wb') as output:
        os.chmod(temporary, 0o600)
        output.write(value); output.flush(); os.fsync(output.fileno())
    temporary.replace(path)


def reconcile(data, archive_name, manifest_bytes, plans_bytes, target, expected,
              *, after_archive=lambda: None):
    data = Path(data).resolve()
    if not re.fullmatch(r'preserved-cli-[A-Za-z0-9_-]+', archive_name):
        raise ValueError('Use a safe preserved-cli archive name')
    active = data/'pipeline'; archive = data/archive_name
    stage = data/('.runtime-baseline-'+archive_name)
    receipt_path = data/'reconciliation'/(archive_name+'.json')
    remote_hashes = {'manifest': digest(manifest_bytes), 'plans': digest(plans_bytes)}
    remote_manifest, remote_plans = json.loads(manifest_bytes), json.loads(plans_bytes)
    if not isinstance(remote_manifest, dict) or not isinstance(remote_plans, list):
        raise ValueError('Invalid runtime configuration')
    with (data/'.host.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if receipt_path.exists():
            receipt = json.loads(receipt_path.read_text())
            if receipt.get('version') != 1 or receipt.get('target') != target or receipt.get('draftHashes') != expected or receipt.get('runtimeHashes') != remote_hashes:
                raise ValueError('Reconciliation inputs changed; preserve saved state and review before retrying')
        else:
            if archive.exists() or stage.exists():
                raise ValueError('Archive/staging path already exists without a receipt; refusing overwrite')
            if active.is_symlink() or hashes(active) != expected:
                raise ValueError('Working configuration changed since inspection; no changes made')
            state = active/'publication-state'
            for name in ('writer.lock', 'lock-recovery', 'compilation.json', 'config-sync.json'):
                if (state/name).exists(): raise ValueError('Recovery/lock state requires reconciliation first: '+name)
            for path in state.glob('*.json'):
                if (path.name.startswith('ph-') or path.name.startswith('cli-publication')) and json.loads(path.read_text()).get('phase') != 'verified':
                    raise ValueError('Unresolved publication journal; no changes made')
            baseline = json.loads((state/'baseline.json').read_text())
            ledger = json.loads((state/'runtime.json').read_text())
            if baseline.get('target') != target or baseline['manifest'] != remote_manifest or baseline['plans'] != remote_plans:
                raise ValueError('Runtime changed since the baseline; review the newer configuration first')
            registry = active/'documents/ui-materials.json'
            if ledger.get('managed') or (registry.exists() and json.loads(registry.read_text())):
                raise ValueError('Managed publications require an explicit preservation plan')
            changes = [{'documentId': key, 'fields': sorted(field for field in set(baseline['manifest'].get(key, {})) | set(value)
                        if baseline['manifest'].get(key, {}).get(field) != value.get(field))}
                       for key, value in json.loads((active/'documents/manifest.json').read_text()).items()
                       if baseline['manifest'].get(key) != value]
            if json.loads((active/'coursePlans.json').read_text()) != remote_plans:
                raise ValueError('Local course/lesson edits require review; no changes made')
            (stage/'documents').mkdir(parents=True, mode=0o700)
            shutil.copytree(state, stage/'publication-state')
            atomic(stage/'documents/manifest.json', manifest_bytes)
            atomic(stage/'coursePlans.json', plans_bytes)
            receipt = {'version': 1, 'target': target, 'draftHashes': expected,
                       'runtimeHashes': remote_hashes, 'archive': archive_name,
                       'changes': changes, 'phase': 'prepared'}
            atomic(receipt_path, json.dumps(receipt, indent=2).encode())
        # Replay uses actual directory contents, not a possibly interrupted phase write.
        if not archive.exists():
            if hashes(active) != expected or hashes(stage) != remote_hashes:
                raise ValueError('Prepared working files changed; refusing reconciliation')
            active.rename(archive)
            after_archive()
        if archive.is_symlink() or hashes(archive) != expected:
            raise ValueError('Preserved draft tree changed; stop for operator review')
        if not active.exists():
            if hashes(stage) != remote_hashes:
                raise ValueError('Prepared runtime baseline changed')
            stage.rename(active)
        if hashes(active) != remote_hashes:
            raise ValueError('Active configuration differs; refusing overwrite')
        receipt['phase'] = 'complete'
        atomic(receipt_path, json.dumps(receipt, indent=2).encode())
        return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', required=True)
    parser.add_argument('--expected-manifest-hash', required=True)
    parser.add_argument('--expected-plans-hash', required=True)
    args = parser.parse_args()
    data = Path(os.environ['COURSE_MATERIALS_DATA_DIR'])
    if Path(os.environ['COURSE_MATERIALS_PIPELINE_DATA_DIR']).resolve() != (data/'pipeline').resolve():
        raise SystemExit('Nonstandard pipeline directory requires explicit operator review')
    import boto3
    target = {'bucket': os.environ['COURSE_DOCS_RUNTIME_BUCKET'], 'region': os.environ['COURSE_DOCS_RUNTIME_REGION'],
              'prefix': os.environ.get('COURSE_DOCS_RUNTIME_PREFIX', 'documents').strip('/')}
    client = boto3.client('s3', region_name=target['region'])
    def get(name):
        body = client.get_object(Bucket=target['bucket'], Key=target['prefix']+'/'+name)['Body']
        try: return body.read()
        finally: body.close()
    result = reconcile(data, args.archive, get('manifest.json'), get('coursePlans.json'), target,
                       {'manifest': args.expected_manifest_hash, 'plans': args.expected_plans_hash})
    print(json.dumps(result))


if __name__ == '__main__':
    main()
