from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask
from werkzeug.security import generate_password_hash

from abscribe_backend.api_gateway import blueprint, target
from abscribe_backend.course_materials_api import course_materials
from abscribe_backend.services.course_materials import MaterialStore
from abscribe_backend.services.course_materials_auth import ensure_accounts

ORIGIN = {'Origin': 'http://localhost:5173', 'X-Course-Materials-Request': '1'}


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    monkeypatch.setenv('COURSE_MATERIALS_LOCAL_DEV', '0')
    monkeypatch.setenv('COURSE_MATERIALS_SECRET_KEY', 's' * 40)
    monkeypatch.setenv('COURSE_MATERIALS_ALLOWED_ORIGINS', ORIGIN['Origin'])
    monkeypatch.setenv('PROMPTHIVE_SHORT_API_URL', 'https://test.lambda-url.us-west-1.on.aws/')
    app = Flask(__name__); app.secret_key = 's' * 40
    app.config.update(TESTING=True, COURSE_MATERIALS_DATA_DIR=str(tmp_path))
    store = MaterialStore(tmp_path); ensure_accounts(store)
    with store.connect() as db:
        db.execute('INSERT INTO instructors VALUES (?,?,?,1)', ('author@example.edu', generate_password_hash('synthetic-only'), '[]'))
    upstream = SimpleNamespace(status_code=200, headers={'Content-Type': 'text/event-stream', 'Set-Cookie': 'must-not-forward'},
                              iter_content=lambda **kw: iter([b'data: first\n\n', b'data: second\n\n']), close=Mock())
    sender = Mock(return_value=upstream)
    app.register_blueprint(course_materials); app.register_blueprint(blueprint(sender))
    return SimpleNamespace(client=app.test_client(), sender=sender, upstream=upstream, store=store)


def login(gateway):
    r = gateway.client.post('/api/course-materials/session', json={'email': 'author@example.edu', 'password': 'synthetic-only', 'issueToken': True}, headers=ORIGIN)
    assert r.status_code == 200 and r.json['authenticated']
    return r.json['accessToken']


def test_one_session_controls_all_gateway_routes_and_revocation(gateway):
    c = gateway.client
    for path in ['/aws-api/health', '/aws-api/chatGPT/models', '/aws-api/api/jobs/difficulty/' + 'a' * 32]:
        assert c.get(path).status_code == 401
    gateway.sender.assert_not_called()
    login(gateway)
    assert c.get('/aws-api/chatGPT/models').status_code == 200
    with gateway.store.connect() as db: db.execute('UPDATE instructors SET active=0')
    assert c.get('/aws-api/chatGPT/models').status_code == 401


def test_session_suffix_cannot_bypass_authorization(gateway):
    assert gateway.client.get('/aws-api/session').status_code == 401


def test_sheet_range_is_encoded_before_forwarding_to_lambda(gateway):
    login(gateway)
    response = gateway.client.get(
        '/aws-api/api/google-sheets/data?spreadsheetId=test&range=sample%20(1.1)'
    )
    assert response.status_code == 200
    assert gateway.sender.call_args.args[0].endswith(
        '?spreadsheetId=test&range=sample%20%281.1%29'
    )
    response.close()


def test_bearer_access_without_cookies_is_hashed_expiring_and_revocable(gateway):
    r = gateway.client.post('/api/course-materials/session', json={'email':'author@example.edu',
        'password':'synthetic-only','issueToken':True}, headers=ORIGIN)
    token = r.json['accessToken']; assert len(token) == 43
    with gateway.store.connect() as db:
        row = db.execute('SELECT * FROM instructor_tokens').fetchone()
        assert row['token_hash'] != token and token not in str(dict(row))
    client = gateway.client.application.test_client(use_cookies=False)
    headers = {**ORIGIN, 'Authorization':'Bearer '+token}
    assert client.get('/aws-api/chatGPT/models', headers=headers).status_code == 200
    assert client.get('/api/course-materials/session', headers=headers).json['authenticated']
    with gateway.store.connect() as db: db.execute('UPDATE instructor_tokens SET expires_at=0')
    assert client.get('/aws-api/chatGPT/models', headers=headers).status_code == 401
    with gateway.store.connect() as db: db.execute('UPDATE instructor_tokens SET expires_at=9999999999')
    assert client.delete('/api/course-materials/session', headers=headers).status_code == 200
    assert client.get('/aws-api/chatGPT/models', headers=headers).status_code == 401


def test_invalid_bearer_does_not_fall_back_to_valid_cookie(gateway):
    login(gateway)
    assert gateway.client.get('/aws-api/health', headers={'Authorization':'Bearer invalid'}).status_code == 401


def test_hosted_cors_accepts_bearer_preflight_without_third_party_cookies(tmp_path, monkeypatch):
    from abscribe_backend.course_materials_api import create_local_app
    monkeypatch.setenv('COURSE_MATERIALS_LOCAL_DEV','0')
    monkeypatch.setenv('COURSE_MATERIALS_SECRET_KEY','s'*40)
    monkeypatch.setenv('COURSE_MATERIALS_ALLOWED_ORIGINS',ORIGIN['Origin'])
    monkeypatch.setenv('COURSE_MATERIALS_DATA_DIR',str(tmp_path))
    monkeypatch.setenv('PROMPTHIVE_SHARED_ENABLED','0')
    app=create_local_app();c=app.test_client(use_cookies=False)
    r=c.options('/aws-api/chatGPT/json',headers={'Origin':ORIGIN['Origin'],
        'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'authorization,content-type,x-course-materials-request'})
    assert r.status_code==200
    assert r.headers['Access-Control-Allow-Origin']==ORIGIN['Origin']
    assert 'authorization' in r.headers['Access-Control-Allow-Headers'].lower()


def test_post_requires_trusted_origin_and_explicit_header(gateway):
    login(gateway)
    for headers in [{}, {'Origin': 'https://attacker.invalid', 'X-Course-Materials-Request': '1'}]:
        assert gateway.client.post('/aws-api/chatGPT/json', json={}, headers=headers).status_code == 403
    gateway.sender.assert_not_called()


def test_streaming_actor_identity_and_headers(gateway):
    token = login(gateway)
    r = gateway.client.post('/aws-api/chatGPT/chat', json={'messages': []}, headers={**ORIGIN, 'X-PromptHive-Actor': 'forged-author', 'Authorization': 'Bearer '+token})
    assert r.status_code == 200 and r.data == b'data: first\n\ndata: second\n\n'
    url, region, method, body, headers = gateway.sender.call_args.args
    assert region == 'us-west-1' and headers['X-PromptHive-Actor'] == 'author@example.edu'
    assert 'Authorization' not in headers and 'Cookie' not in headers
    assert 'must-not-forward' not in str(r.headers)
    gateway.upstream.close.assert_called_once()


def test_gateway_allowlist_rejects_arbitrary_paths_and_redirects(gateway):
    login(gateway)
    for path in ['/aws-api/admin', '/aws-api/api/jobs/difficulty/not-a-valid-id', '/aws-api/http://other.invalid']:
        assert gateway.client.get(path).status_code == 404
    gateway.sender.assert_not_called()
    gateway.upstream.status_code = 302
    assert gateway.client.get('/aws-api/health').status_code == 502
    gateway.upstream.close.assert_called_once()


def test_signout_revokes_access_and_upstream_errors_are_private(gateway):
    login(gateway)
    gateway.sender.side_effect = RuntimeError('PRIVATE PROVIDER DETAILS')
    r = gateway.client.get('/aws-api/health')
    assert r.status_code == 502 and b'PRIVATE PROVIDER DETAILS' not in r.data
    assert gateway.client.delete('/api/course-materials/session', headers=ORIGIN).status_code == 200
    assert gateway.client.get('/aws-api/health').status_code == 401


@pytest.mark.parametrize('value', ['http://test.lambda-url.us-west-1.on.aws/', 'https://example.com/',
    'https://test.lambda-url.us-west-1.on.aws/elsewhere', 'https://secret@test.lambda-url.us-west-1.on.aws/',
    'https://test.lambda-url.us-west-1.on.aws/?token=secret'])
def test_gateway_target_is_fixed_and_validated(value):
    with pytest.raises(ValueError): target(value)


def shared_sign_in(client, email, password='synthetic-shared-password'):
    return client.post('/api/course-materials/session', json={
        'email': email, 'password': password, 'issueToken': True, 'allowAuthor': True,
    }, headers=ORIGIN)


def test_shared_session_has_trusted_attribution_and_no_instructor_access(gateway, monkeypatch):
    monkeypatch.setenv('PROMPTHIVE_AUTHOR_PASSWORD', 'synthetic-shared-password')
    # The same claimed email belongs to an instructor administrator.
    with gateway.store.connect() as db:
        db.execute('INSERT INTO instructor_admins VALUES (?)', ('author@example.edu',))
    client = gateway.client.application.test_client(use_cookies=False)
    session = shared_sign_in(client, ' Author@Example.EDU ').json
    assert session['email'] == 'author@example.edu'
    assert session['scope'] == 'author'
    assert session['sessionId'] != session['accessToken']
    headers = {**ORIGIN, 'Authorization': 'Bearer ' + session['accessToken']}
    assert client.get('/api/course-materials/session', headers=headers).json['sessionId'] == session['sessionId']
    assert client.get('/api/course-materials/catalog', headers=headers).status_code == 403
    response = client.post('/aws-api/chatGPT/json', headers={
        **headers, 'X-PromptHive-Actor': 'forged', 'X-PromptHive-Session-Id': 'forged',
    }, json={}, buffered=True)
    assert response.status_code == 200
    upstream_headers = gateway.sender.call_args.args[-1]
    assert upstream_headers['X-PromptHive-Actor'] == 'author@example.edu'
    assert upstream_headers['X-PromptHive-Session-Id'] == session['sessionId']
    assert client.delete('/api/course-materials/session', headers=headers).status_code == 200
    assert client.get('/aws-api/health', headers=headers).status_code == 401


def test_shared_sign_in_accepts_external_email_and_revokes_on_rotation(gateway, monkeypatch):
    monkeypatch.setenv('PROMPTHIVE_AUTHOR_PASSWORD', 'synthetic-shared-password')
    client = gateway.client
    assert shared_sign_in(client, 'bad..format@example.com').status_code == 401
    session = shared_sign_in(client, 'new.author+work@example.org').json
    assert session['email'] == 'new.author+work@example.org'
    headers = {**ORIGIN, 'Authorization': 'Bearer ' + session['accessToken']}
    assert client.get('/aws-api/health', headers=headers, buffered=True).status_code == 200
    monkeypatch.setenv('PROMPTHIVE_AUTHOR_EMAILS', 'another@example.org')
    assert client.get('/aws-api/health', headers=headers).status_code == 401
    monkeypatch.setenv('PROMPTHIVE_AUTHOR_EMAILS', ' New.Author+work@Example.ORG ')
    assert client.get('/aws-api/health', headers=headers, buffered=True).status_code == 200
    monkeypatch.setenv('PROMPTHIVE_AUTHOR_PASSWORD', 'rotated-shared-password')
    assert client.get('/aws-api/health', headers=headers).status_code == 401
    assert login(gateway)
