"""BSON/index-preserving offline Mongo backup/import. No source writes or drops.

Call with quiesced=True only after stopping ALL source writers. Mongo stays up.
Credentials come from environment, never command arguments or printed errors.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from bson import BSON, decode_file_iter, json_util
from pymongo import MongoClient

SAFE = re.compile(r'^[A-Za-z0-9_-]+$')
def safe(name):
    if not SAFE.fullmatch(name): raise ValueError('Unsupported database/collection name')
    return name

def export_database(db, destination, *, quiesced=False):
    if not quiesced: raise ValueError('Stop all source writers and confirm source-quiesced first')
    destination=Path(destination)
    if destination.exists(): raise ValueError('Backup destination already exists')
    destination.parent.mkdir(parents=True,exist_ok=True)
    stage=Path(tempfile.mkdtemp(prefix='.mongo-backup-',dir=destination.parent)); os.chmod(stage,0o700)
    report={'version':1,'database':db.name,'collections':{}}
    for info in sorted(db.list_collections(),key=lambda c:c['name']):
        name=safe(info['name'])
        if info.get('type','collection')!='collection': raise ValueError('Views require an explicit migration plan')
        path=stage/(name+'.bson'); count=0; digest=hashlib.sha256()
        with path.open('xb') as f:
            os.chmod(path,0o600)
            for row in db[name].find().sort('_id',1):
                data=BSON.encode(row); f.write(data); digest.update(data); count+=1
            f.flush(); os.fsync(f.fileno())
        indexes=list(db[name].list_indexes())
        report['collections'][name]={'count':count,'sha256':digest.hexdigest(),'indexes':indexes,'options':info.get('options',{})}
    manifest=stage/'manifest.json'; manifest.write_text(json_util.dumps(report,indent=2)); os.chmod(manifest,0o600)
    stage.rename(destination)
    return report

def validate_backup(source):
    source=Path(source)
    if source.is_symlink(): raise ValueError('Backup symlinks are not allowed')
    if (source/'manifest.json').is_symlink(): raise ValueError('Backup manifest symlinks are not allowed')
    manifest=json_util.loads((source/'manifest.json').read_text())
    if manifest.get('version')!=1: raise ValueError('Unsupported backup version')
    for name,info in manifest['collections'].items():
        p=source/(safe(name)+'.bson')
        if p.is_symlink(): raise ValueError('Backup symlinks are not allowed')
        with p.open('rb') as f: checksum=hashlib.file_digest(f,'sha256').hexdigest()
        if checksum!=info['sha256']: raise ValueError('Backup checksum mismatch: '+name)
        with p.open('rb') as f:
            if sum(1 for _ in decode_file_iter(f))!=info['count']: raise ValueError('Backup count mismatch: '+name)
    return manifest

def restore_database(db, source):
    source=Path(source); manifest=validate_backup(source)
    if db.list_collection_names(): raise ValueError('Destination must be empty; existing data is never overwritten')
    for name,info in manifest['collections'].items():
        db.create_collection(name,**info.get('options',{}))
        with (source/(name+'.bson')).open('rb') as f:
            batch=[]
            for row in decode_file_iter(f):
                batch.append(row)
                if len(batch)>=100: db[name].insert_many(batch); batch=[]
            if batch: db[name].insert_many(batch)
        for idx in info['indexes']:
            if idx['name']=='_id_': continue
            options={k:v for k,v in idx.items() if k not in ('key','v','ns')}
            db[name].create_index(list(idx['key'].items()),**options)
    verify_database(db,source)
    return manifest

def verify_database(db, source):
    manifest=validate_backup(source)
    if set(db.list_collection_names())!=set(manifest['collections']): raise ValueError('Collection set mismatch')
    for name,info in manifest['collections'].items():
        digest=hashlib.sha256(); count=0
        for row in db[name].find().sort('_id',1): digest.update(BSON.encode(row)); count+=1
        if digest.hexdigest()!=info['sha256'] or count!=info['count']: raise ValueError('Restored content mismatch: '+name)
        # Ignore server's index version; preserve the actual index definitions.
        normalize=lambda values:{i['name']:{k:v for k,v in i.items() if k not in ('v','ns')} for i in values}
        if normalize(db[name].list_indexes())!=normalize(info['indexes']): raise ValueError('Restored indexes mismatch: '+name)
    return True

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=['inventory','backup','restore','verify'])
    parser.add_argument('--database',required=True); parser.add_argument('--directory',type=Path)
    parser.add_argument('--uri-env',default='PROMPTHIVE_MONGO_URI'); parser.add_argument('--source-quiesced',action='store_true')
    args=parser.parse_args(); uri=os.environ.get(args.uri_env)
    if not uri: raise ValueError('Missing configured Mongo URI: '+args.uri_env)
    db=MongoClient(uri,serverSelectionTimeoutMS=5000)[safe(args.database)]
    if args.operation=='inventory':
        print(json.dumps({name:db[name].count_documents({}) for name in db.list_collection_names()},sort_keys=True)); return
    if not args.directory: raise ValueError('--directory is required')
    if args.operation=='backup': report=export_database(db,args.directory,quiesced=args.source_quiesced)
    elif args.operation=='restore': report=restore_database(db,args.directory)
    else: verify_database(db,args.directory); report=validate_backup(args.directory)
    print(json.dumps({'database':args.database,'verified':True,'collections':{k:v['count'] for k,v in report['collections'].items()}}))

if __name__=='__main__':
    try: main()
    except Exception as error:
        # Provider exceptions can include connection credentials. Never print them.
        detail=str(error) if isinstance(error,ValueError) else type(error).__name__
        raise SystemExit('Mongo operation failed: '+detail)
