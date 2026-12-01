"""Convert a private, fixed-readTime Firestore export to existing Mongo models.

Never contacts or changes Firestore. Original records remain in the export;
non-ObjectId IDs have deterministic mappings recorded in the migration receipt.
"""
import datetime as dt
import hashlib
import json
from pathlib import Path

from bson import ObjectId

COLLECTIONS = {'documents': 'document', 'promptHints': 'prompt_hint',
               'prompt_hints': 'prompt_hint', 'scratchpadPromptHints': 'scratchpad_prompt_hint'}


def decode(value):
    kind, data = next(iter(value.items()))
    if kind == 'mapValue':
        return {k: decode(v) for k, v in data.get('fields', {}).items()}
    if kind == 'arrayValue':
        return [decode(v) for v in data.get('values', [])]
    if kind == 'integerValue': return int(data)
    if kind == 'doubleValue': return float(data)
    if kind == 'nullValue': return None
    if kind in ('stringValue', 'timestampValue', 'booleanValue'): return data
    raise ValueError('Unsupported Firestore value: ' + kind)


def date(value):
    if not isinstance(value, str): raise ValueError('Missing or unsupported source timestamp')
    return dt.datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(dt.timezone.utc).replace(tzinfo=None)


def prepare(directory):
    directory = Path(directory)
    inventory = json.loads((directory / 'inventory.json').read_text())
    source = {}; mapping = {}; aliases = {}; warnings = []
    for collection, target in COLLECTIONS.items():
        raw = (directory / (collection + '.json')).read_bytes()
        if hashlib.sha256(raw).hexdigest() != inventory['collections'][collection]['sha256']:
            raise ValueError('Export checksum mismatch: ' + collection)
        export = json.loads(raw)
        if export['readTime'] != inventory['readTime']: raise ValueError('Mixed snapshot times')
        if len(export['documents']) != inventory['collections'][collection]['count']:
            raise ValueError('Export count mismatch')
        for record in export['documents']:
            path = record['name']; short = path.rsplit('/', 1)[-1]
            if path in source: raise ValueError('Duplicate source path')
            source[path] = (collection, target, {k: decode(v) for k, v in record.get('fields', {}).items()})
            oid = ObjectId(short) if ObjectId.is_valid(short) else ObjectId(hashlib.sha256(path.encode()).digest()[:12])
            if any(v == (target, oid) for v in mapping.values()): raise ValueError('Target ID collision')
            mapping[path] = (target, oid)
            aliases.setdefault((target, short), []).append(path)
    scratch_aliases = {}
    for path, (collection, target, row) in source.items():
        if target == 'scratchpad_prompt_hint':
            key = row.get('scratchpadId', path.rsplit('/', 1)[-1])
            if key in scratch_aliases: raise ValueError('Duplicate scratchpad identity')
            scratch_aliases[key] = path

    def ref(value, target, origin):
        if not value: return None
        paths = aliases.get((target, str(value)), [])
        if target == 'scratchpad_prompt_hint' and str(value) in scratch_aliases:
            paths = [scratch_aliases[str(value)]]
        if len(paths) > 1: raise ValueError('Ambiguous reference')
        if not paths:
            warnings.append({'source': origin, 'missingReference': str(value), 'target': target})
            return None
        return mapping[paths[0]][1]

    records = {v: [] for v in COLLECTIONS.values()}
    for path, (collection, target, row) in source.items():
        data = {'_id': mapping[path][1]}
        if target == 'document':
            if row.get('owner_id') or row.get('owner') not in (None, '', 'None', 'null'):
                raise ValueError('Owned source document requires explicit account mapping')
            data.update({k: row[k] for k in ('name', 'content', 'chunks', 'creation_date', 'last_modified_date') if k in row})
            for key in ('creation_date', 'last_modified_date'): data[key] = date(data[key])
            for chunk in data.get('chunks', []):
                chunk['creation_date'] = date(chunk['creation_date'])
                for version in chunk.get('versions', []): version['creation_date'] = date(version['creation_date'])
        else:
            for source_key, key in [('userId', 'user_id'), ('status', 'status'), ('isTextbookLevel', 'is_textbook_level'),
                                    ('lessonName', 'lesson_name'), ('spreadsheetId', 'spreadsheet_id'), ('lessonsTested', 'lessons_tested')]:
                if source_key in row: data[key] = row[source_key]
            data['date_created'] = date(row['dateCreated'])
            data['user_messages'] = []
            for message in row['userMessages']:
                item = {k: message[k] for k in ('content', 'hidden', 'disabled', 'role') if k in message}
                item['message_id'] = message['id']
                for key in ('time_created', 'time_last_updated'): item[key] = date(message[key])
                data['user_messages'].append(item)
            if target == 'prompt_hint':
                data.update({k: row[k] for k in ('model', 'temperature') if k in row})
                data['liked_users'] = row.get('likedUsers', row.get('liked_users', []))
                data['parent'] = ref(row.get('parentId') or row.get('parent_id') or row.get('parent'), target, path)
                data['children'] = [r for value in row.get('childrenIds', row.get('children_ids', row.get('children', []))) if (r := ref(value, target, path)) is not None]
                data['scratchpad_prompt_hint'] = ref(row.get('scratchpadId') or row.get('scratchpad_id'), 'scratchpad_prompt_hint', path)
            else:
                data['scratchpad_id'] = row.get('scratchpadId', path.rsplit('/', 1)[-1])
                data['scratchpad_parent'] = ref(row.get('parentScratchpadId'), target, path)
                data['scratchpad_children'] = [r for value in row.get('childrenScratchpadIds', []) if (r := ref(value, target, path)) is not None]
                data['committed_children'] = [r for value in row.get('committedPromptIds', []) if (r := ref(value, 'prompt_hint', path)) is not None]
        records[target].append(data)
    # Validate against the actual deployed models before any destination writes.
    from abscribe_backend.models.document import Document
    from abscribe_backend.models.prompt_hint import PromptHint
    from abscribe_backend.models.prompt_hint_scratchpad import ScratchpadPromptHint
    models = {'document': Document, 'prompt_hint': PromptHint, 'scratchpad_prompt_hint': ScratchpadPromptHint}
    for target, rows in records.items():
        for row in rows: models[target]._from_son(row).validate(clean=False)
    receipt = {'readTime': inventory['readTime'], 'sourceProject': inventory['project'],
               'counts': {k: len(v) for k, v in records.items()}, 'warnings': warnings,
               'mapping': {k: {'collection': v[0], 'id': str(v[1])} for k, v in mapping.items()}}
    return records, receipt


def import_records(db, records):
    """Additive, repeatable import. Refuse conflicts before inserting any record."""
    from bson import BSON
    pending = []
    for collection, rows in records.items():
        for row in rows:
            existing = db[collection].find_one({'_id': row['_id']})
            if existing is not None and BSON.encode(existing) != BSON.encode(row):
                raise ValueError('Destination conflicts with source; refusing overwrite')
            if existing is None: pending.append((collection, row))
    for collection, row in pending: db[collection].insert_one(row)
    for collection, rows in records.items():
        for row in rows:
            if BSON.encode(db[collection].find_one({'_id': row['_id']})) != BSON.encode(row):
                raise ValueError('Imported record verification failed')
    return len(pending)
