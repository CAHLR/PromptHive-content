"""Coordinate a consistent BSON backup, then upload to the existing private S3 bucket."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tarfile
import time
import uuid
import boto3
from pymongo import MongoClient
import launch
import shared_storage

@contextmanager
def exclusive(path):
    with Path(path).open('a') as lock:
        deadline=time.monotonic()+60
        while True:
            try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB); break
            except BlockingIOError:
                if time.monotonic()>deadline: raise ValueError('Shared API remained busy; backup not started')
                time.sleep(1)
        try: yield
        finally: fcntl.flock(lock,fcntl.LOCK_UN)

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--bucket',required=True); parser.add_argument('--region',default='us-west-1'); args=parser.parse_args()
    env=launch.configured_environment()
    client=MongoClient(env['PROMPTHIVE_MONGO_URI'],serverSelectionTimeoutMS=5000)
    name=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8]
    folder=Path('/data/shared-backups'); folder.mkdir(mode=0o700,exist_ok=True)
    destination=folder/name
    with exclusive('/data/shared-database.lock'):
        report=shared_storage.export_database(client.get_default_database(),destination,quiesced=True)
    client.close()
    archive=folder/(name+'.tar.gz')
    with tarfile.open(archive,'w:gz') as tar:
        tar.add(destination,arcname=name)
    os.chmod(archive,0o600)
    with archive.open('rb') as source: digest=hashlib.file_digest(source,'sha256').hexdigest()
    key='shared-backups/'+name+'.tar.gz'
    s3=boto3.client('s3',region_name=args.region)
    s3.upload_file(str(archive),args.bucket,key,ExtraArgs={'ServerSideEncryption':'AES256','Metadata':{'sha256':digest}})
    # Independently read uploaded bytes; metadata alone is not verification.
    remote=hashlib.sha256(); size=0
    body=s3.get_object(Bucket=args.bucket,Key=key)['Body']
    for chunk in body.iter_chunks(1024*1024): remote.update(chunk); size+=len(chunk)
    if remote.hexdigest()!=digest or size!=archive.stat().st_size: raise ValueError('Uploaded backup verification failed')
    receipt={'createdAt':datetime.now(timezone.utc).isoformat(),'bucket':args.bucket,'key':key,'sha256':digest,'bytes':size,'verified':True,'collections':{k:v['count'] for k,v in report['collections'].items()}}
    (folder/(name+'.receipt.json')).write_text(json.dumps(receipt,indent=2)); os.chmod(folder/(name+'.receipt.json'),0o600)
    print(json.dumps(receipt))

if __name__=='__main__':
    try: main()
    except Exception as error: raise SystemExit('Shared backup failed: '+(str(error) if isinstance(error,ValueError) else type(error).__name__))
