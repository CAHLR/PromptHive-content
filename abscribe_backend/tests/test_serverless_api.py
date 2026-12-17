"""All providers are mocked. These tests never invoke AWS, Google, or OpenAI."""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from abscribe_backend.serverless_api import create_app, load_secret


@pytest.fixture
def api():
    chat = SimpleNamespace(DEFAULT_GPT_MODEL="gpt-4o", list_vision_capable_models=Mock(return_value=[{"id": "gpt-4o"}]),
                           get_structured_output=Mock(return_value={"hints": [], "model": "gpt-4o"}), get_chat=Mock())
    sheets = SimpleNamespace(**{name: Mock(return_value={"updatedCells": 1}) for name in
        ["get_sheet_data", "get_sheet_titles", "get_file_name", "append_rows", "create_new_sheet", "update_columns", "delete_rows"]})
    app = create_app((chat, sheets));app.config["TESTING"] = True
    return SimpleNamespace(client=app.test_client(), chat=chat, sheets=sheets)


def test_health_and_models(api):
    assert api.client.get('/health').get_json()['service'] == 'prompthive-short-api'
    assert api.client.get('/chatGPT/models').get_json() == {'models': [{'id': 'gpt-4o'}], 'default': 'gpt-4o'}


def test_generation_contract_and_explicit_long_job_boundary(api):
    body = {'messages': [{'role': 'user', 'content': 'TEST ONLY'}], 'type': 'oatutor_hints', 'model': 'test', 'temperature': .5}
    assert api.client.post('/chatGPT/json', json=body).get_json()['hints'] == []
    assert api.chat.get_structured_output.call_args.kwargs['model'] == 'test'
    body['type'] = 'oatutor_questions'
    assert api.client.post('/chatGPT/json', json=body).status_code == 409
    body['difficultyFilter'] = {'skipCalibration': True}
    assert api.client.post('/chatGPT/json', json=body).status_code == 200
    for route in ['/chatGPT/calibrate-generated-questions', '/chatGPT/score-existing-questions', '/documents', '/api/course-materials/materials']:
        assert api.client.post(route, json={}).status_code == 404


@pytest.mark.parametrize('value', [None, [], {}, {'messages': []}, {'messages': ['bad']}])
def test_invalid_requests(api, value):
    assert api.client.post('/chatGPT/json', json=value).status_code == 400


def test_sse_is_incremental_and_closes_provider(api):
    events = []
    class Stream:
        def __iter__(self):
            for text in ['first', 'second\nline']:
                events.append(text)
                yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text))])
        def close(self): events.append('closed')
    api.chat.get_chat.return_value = Stream()
    response = api.client.post('/chatGPT/chat', json={'messages': [{'role': 'user', 'content': 'test'}]}, buffered=False)
    iterator = iter(response.response)
    assert next(iterator) == b'data: first\n\n'
    assert events == ['first']
    assert next(iterator) == b'data: second\ndata: line\n\n'
    list(iterator)
    assert events[-1] == 'closed'
    assert response.headers['Cache-Control'] == 'no-store'


def test_provider_errors_do_not_disclose_secrets(api):
    api.chat.get_structured_output.side_effect = RuntimeError('PRIVATE TEST VALUE')
    response = api.client.post('/chatGPT/json', json={'messages': [{'role': 'user', 'content': 'test'}]})
    assert response.status_code == 502
    assert b'PRIVATE TEST VALUE' not in response.data


@pytest.mark.parametrize('operation,method,query,body,expected', [
    ('data','get','?spreadsheetId=test&range=Lesson!A1',None,'get_sheet_data'),
    ('titles','get','?spreadsheetId=test',None,'get_sheet_titles'),
    ('file-name','get','?spreadsheetId=test',None,'get_file_name'),
    ('append','post','',{'spreadsheetId':'test','range':'Lesson!A1','values':[['TEST']]},'append_rows'),
    ('create','post','',{'spreadsheetId':'test','sheetTitle':'TEST'},'create_new_sheet'),
    ('update-columns','post','',{'spreadsheetId':'test','range':'Lesson!A1','values':[['TEST']]},'update_columns'),
    ('delete-rows','post','',{'spreadsheetId':'test','sheetName':'TEST','startIndex':0,'endIndex':1},'delete_rows'),
])
def test_sheet_contracts(api, operation, method, query, body, expected):
    response = getattr(api.client,method)('/api/google-sheets/'+operation+query, **({'json':body} if body else {}))
    assert response.status_code == 200
    getattr(api.sheets,expected).assert_called_once()


def test_sheet_validation(api):
    assert api.client.get('/api/google-sheets/data?spreadsheetId=test').status_code == 400
    assert api.client.post('/api/google-sheets/delete-rows', json={'spreadsheetId':'test','sheetName':'test','startIndex':True,'endIndex':1}).status_code == 400


def test_question_generation_confirms_event_without_changing_response(api, monkeypatch):
    from abscribe_backend.services import cloud_events
    log = Mock(return_value='saved'); monkeypatch.setattr(cloud_events, 'record', log)
    api.chat.get_structured_output.return_value = {'questions': [], 'model': 'test-model'}
    response = api.client.post('/chatGPT/json', json={'messages': [{'role':'user','content':'test'}],
        'type':'oatutor_questions','difficultyFilter':{'skipCalibration':True}}, headers={'X-PromptHive-Actor':'author@example.edu'})
    assert response.status_code == 200 and response.json == {'questions': [], 'model':'test-model'}
    assert response.headers['X-PromptHive-Event-Log'] == 'saved'
    assert log.call_args.kwargs['actor'] == 'author@example.edu'


def test_secret_loading_is_private_and_disables_interactive_google(monkeypatch):
    import boto3
    monkeypatch.setenv('PROMPTHIVE_API_SECRET_ARN','TEST-SECRET')
    for key in ['OPENAI_API_KEY','GOOGLE_SERVICE_ACCOUNT_FILE','GOOGLE_ALLOW_INTERACTIVE_AUTH']:
        monkeypatch.setenv(key,'TEST-OLD')
    client = Mock();client.get_secret_value.return_value = {'SecretString': json.dumps({'OPENAI_API_KEY':'TEST-NOT-A-KEY','GOOGLE_SERVICE_ACCOUNT_JSON': {'type':'service_account','private_key':'TEST ONLY'}})}
    monkeypatch.setattr(boto3,'client',lambda *a,**kw:client)
    load_secret()
    import os
    path = Path(os.environ['GOOGLE_SERVICE_ACCOUNT_FILE'])
    try:
        assert path.stat().st_mode & 0o777 == 0o600
        assert os.environ['GOOGLE_ALLOW_INTERACTIVE_AUTH'] == '0'
    finally: path.unlink()


def test_short_wsgi_import_does_not_start_legacy_app_or_scoring_engine():
    subprocess.run([sys.executable,'-c',"import sys;import abscribe_backend.serverless_wsgi;assert 'abscribe_backend.app' not in sys.modules;assert 'abscribe_backend.services.question_difficulty.difficulty_service' not in sys.modules"],check=True)


def test_delete_rows_resolves_numeric_sheet_id(monkeypatch):
    from abscribe_backend.services import google_sheet_service as sheets
    service = Mock();sheets_api = service.spreadsheets.return_value
    monkeypatch.setattr(sheets,'get_sheet_id',lambda *args:0)
    monkeypatch.setattr(sheets,'get_credentials',lambda *args:object())
    monkeypatch.setattr(sheets,'build',lambda *args,**kw:service)
    sheets.delete_rows('TEST','Lesson',0,1)
    assert sheets_api.batchUpdate.call_args.kwargs['body']['requests'][0]['deleteRange']['range']['sheetId'] == 0


def test_empty_google_sheet_returns_empty_rows_without_formatting(monkeypatch):
    from abscribe_backend.services import google_sheet_service as sheets
    service = Mock()
    service.spreadsheets.return_value.values.return_value.get.return_value.execute.return_value = {}
    monkeypatch.setattr(sheets, '_sheets_service', lambda *args: service)
    formatter = Mock()
    monkeypatch.setattr(sheets, 'annotate_sheet_data', formatter)
    assert sheets.get_sheet_data('TEST', 'Sheet1!A1:P10') == []
    formatter.assert_not_called()


def test_nonempty_google_sheet_still_uses_existing_formatter(monkeypatch):
    from abscribe_backend.services import google_sheet_service as sheets
    service = Mock()
    rows = [['Title', 'Answer'], ['TEST', '2']]
    service.spreadsheets.return_value.values.return_value.get.return_value.execute.return_value = {'values': rows}
    monkeypatch.setattr(sheets, '_sheets_service', lambda *args: service)
    formatter = Mock()
    monkeypatch.setattr(sheets, 'annotate_sheet_data', formatter)
    assert sheets.get_sheet_data('TEST', 'Sheet1!A1:P10') == rows
    formatter.assert_called_once_with(sheet=rows)


def test_hint_generation_is_logged(api, monkeypatch):
    from abscribe_backend.services import cloud_events
    log = Mock(return_value='saved'); monkeypatch.setattr(cloud_events, 'record', log)
    api.chat.get_structured_output.return_value = {'hints': [], 'model': 'test-model'}
    response = api.client.post('/chatGPT/json', json={'messages': [{'role':'user','content':'test'}],
        'type':'oatutor_hints'}, headers={'X-PromptHive-Actor':'author@example.edu'})
    assert response.status_code == 200
    assert response.headers['X-PromptHive-Event-Log'] == 'saved'
    assert log.call_args.args[0] == 'hint_generation'
