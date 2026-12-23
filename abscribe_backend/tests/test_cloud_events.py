from concurrent.futures import Future
from unittest.mock import Mock

from abscribe_backend.services import cloud_events, event_logger


def test_logging_is_explicit_and_context_does_not_trust_browser_identity(monkeypatch):
    monkeypatch.delenv('PROMPTHIVE_EVENT_LOGGING', raising=False)
    assert cloud_events.record('generation', started=0, payload={}) == 'disabled'
    value = cloud_events.context({'userId': 'forged', 'password': 'private', 'userPromptText': 'a' * 30000}, 'actual@example.edu')
    assert value['userId'] == 'actual@example.edu' and 'password' not in value
    assert len(value['userPromptText']) == 20000


def test_generation_waits_for_confirmed_write_and_keeps_model_metadata(monkeypatch):
    monkeypatch.setenv('PROMPTHIVE_EVENT_LOGGING', 'firestore')
    monkeypatch.setattr(event_logger, 'init', Mock())
    future = Future(); future.set_result(True)
    write = Mock(return_value=future); monkeypatch.setattr(event_logger, 'log_question_generation', write)
    status = cloud_events.record('generation', started=0, payload={'model': 'requested', 'loggingContext': {'userId': 'forged'}},
        result={'model': 'actual', 'modelFallback': True, 'questions': []}, actor='actual@example.edu')
    assert status == 'saved'
    assert write.call_args.kwargs['used_model'] == 'actual'
    assert write.call_args.kwargs['context']['userId'] == 'actual@example.edu'


def test_failed_write_is_not_reported_as_saved(monkeypatch):
    monkeypatch.setenv('PROMPTHIVE_EVENT_LOGGING', 'firestore')
    monkeypatch.setattr(event_logger, 'init', Mock())
    future = Future(); future.set_result(False)
    monkeypatch.setattr(event_logger, 'log_difficulty_estimation', Mock(return_value=future))
    assert cloud_events.record('difficulty', started=0, payload={'kind': 'score'}, result={'scores': []}) == 'failed'


def test_provider_errors_do_not_escape_or_expose_payload(monkeypatch, caplog):
    monkeypatch.setenv('PROMPTHIVE_EVENT_LOGGING', 'firestore')
    monkeypatch.setattr(event_logger, 'init', Mock())
    monkeypatch.setattr(event_logger, 'log_question_generation', Mock(side_effect=RuntimeError('SECRET')))
    assert cloud_events.record('generation', started=0, payload={}) == 'failed'
    assert 'SECRET' not in caplog.text


def test_event_schema_and_destination_match_existing_lab_collection(monkeypatch):
    client = Mock(); monkeypatch.setattr(event_logger, '_client', client)
    assert event_logger._write_document('questionGenerations', {'synthetic': True})
    client.collection.assert_called_with('PromptHive')
    client.collection.return_value.document.return_value.collection.assert_called_with('questionGenerations')


def test_merged_authoring_link_fields_reach_cloud_logger(monkeypatch):
    monkeypatch.setenv('PROMPTHIVE_EVENT_LOGGING', 'firestore')
    monkeypatch.setattr(event_logger, 'init', Mock())
    future = Future(); future.set_result(True)
    write = Mock(return_value=future)
    monkeypatch.setattr(event_logger, 'log_question_generation', write)
    payload = {'generationRunId': 'run-main', 'userPromptHash': 'hash-main',
               'loggingContext': {'scratchpadId': 'pad-cloud', 'userId': 'forged'}}
    assert cloud_events.record('generation', started=0, payload=payload, result={}, actor='author@example.edu') == 'saved'
    value = write.call_args.kwargs['context']
    assert value['generationRunId'] == 'run-main'
    assert value['userPromptHash'] == 'hash-main'
    assert value['scratchpadId'] == 'pad-cloud'
    assert value['userId'] == 'author@example.edu'


def test_authenticated_attribution_survives_background_job_context():
    session_id = 'a' * 32
    ctx = cloud_events.context({
        'userId': 'bad', 'userName': 'bad', 'authorEmail': 'bad', 'authorSessionId': 'bad',
    }, 'real@example.org', session_id)
    # The worker receives the API-sanitized context, not the gateway headers.
    persisted = event_logger._stamp_metadata('difficulty_estimation', cloud_events.context(ctx), 1, None, '')
    assert persisted['userId'] == persisted['userName'] == persisted['authorEmail'] == 'real@example.org'
    assert persisted['authorSessionId'] == session_id
    assert 'authorSessionId' not in cloud_events.context(ctx, 'instructor@example.org')
