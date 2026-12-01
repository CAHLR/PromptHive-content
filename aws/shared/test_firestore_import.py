import hashlib
import json
import sys
from pathlib import Path

import mongomock
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'abscribe_backend'))
from firestore_import import COLLECTIONS, import_records, prepare

TIME = '2026-10-31T12:00:00.000Z'


def value(v):
    if v is None: return {'nullValue': None}
    if isinstance(v, bool): return {'booleanValue': v}
    if isinstance(v, list): return {'arrayValue': {'values': [value(x) for x in v]}}
    if isinstance(v, dict): return {'mapValue': {'fields': {k: value(x) for k, x in v.items()}}}
    return {'stringValue': v}


def export(tmp_path, owned=False, missing=False):
    message = {'id': 'm', 'content': 'Reference', 'role': 'user', 'hidden': False,
               'disabled': False, 'time_created': TIME, 'time_last_updated': TIME}
    prompt = {'userId': 'original-author', 'userMessages': [message], 'dateCreated': TIME,
              'status': 'active', 'spreadsheetId': 'sheet', 'isTextbookLevel': True,
              'parentId': 'unavailable' if missing else None}
    entries = {'documents': [('507f1f77bcf86cd799439011', {'name': 'Original', 'content': 'Body',
                'chunks': [], 'creation_date': TIME, 'last_modified_date': TIME, 'owner': 'owner' if owned else 'None'})],
               'promptHints': [('original-firestore-id', prompt)], 'prompt_hints': [], 'scratchpadPromptHints': []}
    inventory = {'project': 'test-project', 'readTime': TIME, 'collections': {}}
    for col in COLLECTIONS:
        docs = [{'name': f'projects/test/databases/(default)/documents/PromptHive/dev/{col}/{id}',
                 'fields': {k: value(v) for k, v in row.items()}} for id, row in entries[col]]
        raw = json.dumps({'readTime': TIME, 'documents': docs}).encode()
        (tmp_path / (col + '.json')).write_bytes(raw)
        inventory['collections'][col] = {'count': len(docs), 'sha256': hashlib.sha256(raw).hexdigest()}
    (tmp_path / 'inventory.json').write_text(json.dumps(inventory))


def test_preserves_document_id_content_and_deterministic_prompt_mapping(tmp_path):
    export(tmp_path)
    rows, receipt = prepare(tmp_path)
    assert str(rows['document'][0]['_id']) == '507f1f77bcf86cd799439011'
    assert rows['document'][0]['content'] == 'Body'
    assert rows['prompt_hint'][0]['user_id'] == 'original-author'
    assert prepare(tmp_path)[1]['mapping'] == receipt['mapping']
    assert receipt['warnings'] == []


def test_checksum_rejects_changed_export(tmp_path):
    export(tmp_path)
    (tmp_path / 'documents.json').write_text('{}')
    with pytest.raises(ValueError, match='checksum'): prepare(tmp_path)


def test_unknown_owner_requires_mapping(tmp_path):
    export(tmp_path, owned=True)
    with pytest.raises(ValueError, match='account mapping'): prepare(tmp_path)


def test_missing_source_reference_is_reported_without_broken_db_reference(tmp_path):
    export(tmp_path, missing=True)
    rows, receipt = prepare(tmp_path)
    assert receipt['warnings'][0]['missingReference'] == 'unavailable'
    assert rows['prompt_hint'][0]['parent'] is None


def test_import_retry_is_idempotent_and_retains_unrelated_records(tmp_path):
    export(tmp_path)
    rows, _ = prepare(tmp_path)
    db = mongomock.MongoClient().test
    db.recipe.insert_one({'name': 'Keep this'})
    assert import_records(db, rows) == 2
    assert import_records(db, rows) == 0
    assert db.recipe.find_one()['name'] == 'Keep this'


def test_conflict_detected_before_any_insert(tmp_path):
    export(tmp_path)
    rows, _ = prepare(tmp_path)
    db = mongomock.MongoClient().test
    db.prompt_hint.insert_one({'_id': rows['prompt_hint'][0]['_id'], 'content': 'Newer AWS edit'})
    with pytest.raises(ValueError, match='conflicts'): import_records(db, rows)
    assert db.document.count_documents({}) == 0
    assert db.prompt_hint.find_one()['content'] == 'Newer AWS edit'
