import json
import os
import uuid
import pytest
import mongomock
from flask import Flask, g
from mongoengine import connect, disconnect
from pymongo.errors import ServerSelectionTimeoutError
from abscribe_backend.shared_api import shared

@pytest.fixture
def client(tmp_path, monkeypatch):
    disconnect()
    real=os.environ.get('PROMPTHIVE_TEST_MONGO_URI')
    if real:
        assert real=='mongodb://127.0.0.1:27018'
        connection=connect('ph_test_'+uuid.uuid4().hex,host=real)
    else:
        connection=connect('ph_shared_test', mongo_client_class=mongomock.MongoClient)
    monkeypatch.setenv('PROMPTHIVE_MONGO_URI','mongodb://localhost/ph_shared_test')
    monkeypatch.setenv('COURSE_MATERIALS_LOCAL_DEV','1')
    # Exercise the real Firestore implementation against an isolated fake client.
    from tests import test_prompt_library_firestore as firestore_test
    import abscribe_backend.shared_api as api
    firestore_test._enable(firestore_test.FakeFirestoreClient())
    monkeypatch.setattr(firestore_test.lib, '_ARRAY_UNION', firestore_test.FakeArrayUnion)
    monkeypatch.setattr(firestore_test.lib, '_SERVER_TIMESTAMP', firestore_test.SERVER_TS)
    for name in ('archive_all_prompts', 'archive_prompt', 'archive_with_admin',
                 'commit_prompt_hint', 'commit_scratchpad_prompt_hint',
                 'get_active_prompt_hints', 'get_all_active_prompts',
                 'toggle_like_prompt_hint', 'trace_prompt', 'update_lessons_tested_on_prompt_hint',
                 'visualise_scratchpad_prompt_tree', 'visualize_prompt_tree'):
        monkeypatch.setattr(api, name, getattr(firestore_test.lib, name))

    app=Flask(__name__); app.secret_key='a'*40
    app.config.update(TESTING=True, COURSE_MATERIALS_DATA_DIR=str(tmp_path))
    from abscribe_backend.course_materials_api import course_materials
    app.register_blueprint(course_materials)
    app.register_blueprint(shared)
    yield app.test_client()
    if real:
        from mongoengine.connection import get_db
        connection.drop_database(get_db().name)
    disconnect()

H={'Origin':'http://localhost','X-Course-Materials-Request':'1'}
def test_session_named_recipe_is_not_an_auth_bypass(client, monkeypatch):
    monkeypatch.setenv('COURSE_MATERIALS_LOCAL_DEV','0')
    assert client.get('/api/shared/recipes/session').status_code == 401

def post(c,path,data): return c.post('/api/shared'+path,json=data,headers=H)

def test_shared_documents_chunks_versions_feedback(client):
    c=client; r=post(c,'/documents',{'name':'TEST shared','content':'Original'}); assert r.status_code==201,r.data
    id=r.json['_id']['$oid']
    assert [x for x in c.get('/api/shared/documents').json if isinstance(x,dict)][0]['name']=='TEST shared'
    assert c.put('/api/shared/documents/'+id,json={'content':'Revised'},headers=H).status_code==200
    assert post(c,f'/documents/{id}/chunks',{'chunk_data':{'frontend_id':'chunk-1','versions':[]}}).status_code==201
    assert post(c,f'/documents/{id}/chunks/0/versions',{'version_data':{'frontend_id':'version-1','text':'Version text'}}).status_code==201
    assert c.get(f'/api/shared/documents/{id}/chunks').json[0]['versions'][0]['text']=='Version text'
    r=post(c,f'/documents/{id}/feedback',{'content':'Useful reference'}); assert r.status_code==201,r.data
    assert c.get(f'/api/shared/documents/{id}/feedback').json[0]['content']=='Useful reference'
    assert post(c,f'/documents/{id}/chunks/chunk-1/feedback',{'content':'Chunk feedback'}).status_code==201
    assert post(c,f'/documents/{id}/versions/version-1/feedback',{'content':'Version feedback'}).status_code==201
    assert c.delete('/api/shared/documents/'+id,headers=H).status_code==200
    assert c.get('/api/shared/documents/'+id).status_code==404

def test_shared_recipes_serialization_and_roundtrip(client):
    c=client
    r=post(c,'/recipes/create',{'id':'test-recipe','name':'TEST recipe','prompt':'Improve','home_document_id':'test'}); assert r.status_code==200,r.data
    assert r.json['name']=='TEST recipe'
    assert c.get('/api/shared/recipes/').json[0]['frontend_id']=='test-recipe'
    assert post(c,'/recipes/update',{'recipe_id':'test-recipe','new_name':'Updated','new_prompt':'Revise'}).status_code==200
    assert c.get('/api/shared/recipes/test-recipe').json['name']=='Updated'
    assert c.delete('/api/shared/recipes/delete/test-recipe',headers=H).status_code==200

@pytest.fixture
def prompt():
    return {'userId':'browser-spoof','spreadsheetId':'test-sheet','lessonName':None,'isTextbookLevel':True,'lessonsTested':[],'temperature':0,'model':'test','userMessages':[{'id':'msg1','role':'user','content':'Test prompt','hidden':False,'disabled':False,'time_created':'2026-10-31T00:00:00.000Z','time_last_updated':'2026-10-31T00:00:00.000Z'}]}

def test_prompt_save_read_archive_and_scratchpad(client,prompt):
    c=client; r=post(c,'/api/prompt-library/commit-prompt',prompt); assert r.status_code==201,r.data
    assert r.json['userId']=='local-instructor'; id=r.json['id']
    assert len(c.get('/api/shared/api/prompt-library/active?spreadsheetId=test-sheet').json)==1
    assert post(c,'/api/prompt-library/toggle-like-prompt',{'promptId':id,'userId':'spoof'}).status_code==201
    prompt.update(scratchpadId='test-scratch')
    assert post(c,'/api/prompt-library/commit-scratchpad-prompt',prompt).status_code==201
    assert len(c.get('/api/shared/api/prompt-library/visualize-scratchpad-tree?spreadsheetId=test-sheet').json)==1
    assert c.put('/api/shared/api/prompt-library/archive-prompt',json={'promptId':id,'userId':'spoof'},headers=H).status_code==201
    assert c.get('/api/shared/api/prompt-library/active?spreadsheetId=test-sheet').json==[]

def test_db_failure_is_not_reported_as_saved(client,monkeypatch,prompt):
    def fail(*args,**kwargs): raise ServerSelectionTimeoutError('private server details')
    monkeypatch.setattr('abscribe_backend.shared_api.commit_prompt_hint',fail)
    r=post(client,'/api/prompt-library/commit-prompt',prompt)
    assert r.status_code==503 and 'not saved' in r.json['error']

def test_anonymous_and_origin_checks(client,monkeypatch):
    monkeypatch.setenv('COURSE_MATERIALS_LOCAL_DEV','0')
    assert client.get('/api/shared/documents').status_code==401
    monkeypatch.setenv('COURSE_MATERIALS_LOCAL_DEV','1')
    # Exercise the real Firestore implementation against an isolated fake client.
    from tests import test_prompt_library_firestore as firestore_test
    import abscribe_backend.shared_api as api
    firestore_test._enable(firestore_test.FakeFirestoreClient())
    monkeypatch.setattr(firestore_test.lib, '_ARRAY_UNION', firestore_test.FakeArrayUnion)
    monkeypatch.setattr(firestore_test.lib, '_SERVER_TIMESTAMP', firestore_test.SERVER_TS)
    for name in ('archive_all_prompts', 'archive_prompt', 'archive_with_admin',
                 'commit_prompt_hint', 'commit_scratchpad_prompt_hint',
                 'get_active_prompt_hints', 'get_all_active_prompts',
                 'toggle_like_prompt_hint', 'trace_prompt', 'update_lessons_tested_on_prompt_hint',
                 'visualise_scratchpad_prompt_tree', 'visualize_prompt_tree'):
        monkeypatch.setattr(api, name, getattr(firestore_test.lib, name))

    assert post(client,'/documents',{'content':'x'}).status_code==201
    assert client.post('/api/shared/documents',json={'content':'x'},headers={'Origin':'https://evil.example','X-Course-Materials-Request':'1'}).status_code==403

def test_owned_document_and_admin_operations_require_permission(client,monkeypatch):
    from abscribe_backend.models.document import Document
    from abscribe_backend.models.authentication_models.user import User
    user=User(email='other@example.test',fs_uniquifier='owner').save()
    d=Document(content='private',owner=user).save()
    def scoped(*, allow_author=False): g.material_user='scoped@example.test'; g.material_courses=['one']; g.material_local=False
    monkeypatch.setattr('abscribe_backend.shared_api.authorize',scoped)
    assert client.get('/api/shared/documents/'+str(d.id)).status_code==403
    assert client.get('/api/shared/documents').json==[]
    assert post(client,'/api/prompt-library/archive-all-admin-vfr567uhfr',{'spreadsheetId':'test'}).status_code==403

def test_database_configuration_is_required(client,monkeypatch):
    monkeypatch.delenv('PROMPTHIVE_MONGO_URI')
    assert client.get('/api/shared/documents').status_code==503


def test_backup_lock_blocks_shared_requests_without_fake_success(client):
    import fcntl
    from pathlib import Path
    with (Path(client.application.config['COURSE_MATERIALS_DATA_DIR'])/'shared-database.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        r=client.get('/api/shared/documents')
        assert r.status_code==503 and 'backup' in r.json['error']
    assert client.get('/api/shared/documents').status_code==200


def test_empty_prompt_does_not_archive_a_working_prompt(client,prompt):
    assert post(client,'/api/prompt-library/commit-prompt',prompt).status_code==201
    prompt['userMessages'][0]['content']=''
    assert post(client,'/api/prompt-library/commit-prompt',prompt).status_code==400
    assert len(client.get('/api/shared/api/prompt-library/active?spreadsheetId=test-sheet').json)==1


def test_document_rename_preserves_latest_body_and_empty_content_can_be_saved(client):
    doc=post(client,'/documents',{'name':'Original name','content':'First body'}).json['_id']['$oid']
    assert client.put('/api/shared/documents/'+doc,json={'content':'Latest body'},headers=H).status_code==200
    result=client.put('/api/shared/documents/'+doc,json={'name':'Renamed'},headers=H)
    assert result.status_code==200 and result.json['content']=='Latest body'
    result=client.put('/api/shared/documents/'+doc,json={'content':''},headers=H)
    assert result.status_code==200 and result.json['content']=='' and result.json['name']=='Renamed'


def test_prompt_library_uses_firestore_without_mongo(client, monkeypatch, prompt):
    monkeypatch.delenv('PROMPTHIVE_MONGO_URI')
    assert post(client, '/api/prompt-library/commit-prompt', prompt).status_code == 201
    assert len(client.get('/api/shared/api/prompt-library/active?spreadsheetId=test-sheet').json) == 1
    assert client.get('/api/shared/documents').status_code == 503


def test_firestore_failure_does_not_report_a_successful_save(client, monkeypatch, prompt):
    import abscribe_backend.shared_api as api
    def fail(_payload):
        raise api.LibraryUnavailable('private provider detail')
    monkeypatch.setattr(api, 'commit_prompt_hint', fail)
    response = post(client, '/api/prompt-library/commit-prompt', prompt)
    assert response.status_code == 503
    assert 'private provider' not in response.get_data(as_text=True)


def test_shared_author_permissions(client, monkeypatch):
    monkeypatch.setenv('COURSE_MATERIALS_LOCAL_DEV', '0')
    monkeypatch.setenv('COURSE_MATERIALS_SECRET_KEY', 'a' * 40)
    monkeypatch.setenv('PROMPTHIVE_AUTHOR_PASSWORD', 'synthetic-shared-password')
    response = client.post('/api/course-materials/session', headers=H, json={
        'email': 'external@example.org', 'password': 'synthetic-shared-password',
        'issueToken': True, 'allowAuthor': True,
    })
    assert response.status_code == 200
    headers = {**H, 'Authorization': 'Bearer ' + response.json['accessToken']}
    library = '/api/shared/api/prompt-library'
    assert client.get(library + '/active?spreadsheetId=synthetic', headers=headers).status_code == 200
    assert client.get('/api/shared/identity', headers=headers).json == {
        'userId': 'external@example.org', 'admin': False,
    }
    assert client.get('/api/shared/documents', headers=headers).status_code == 403
    assert client.post(library + '/archive-all-admin-vfr567uhfr', headers=headers, json={}).status_code == 403
    assert client.put(library + '/archive-prompt', headers=headers, json={}).status_code == 403
