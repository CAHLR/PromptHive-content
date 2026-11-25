import io
import json
from unittest.mock import Mock
import pytest
from botocore.exceptions import ClientError
from flask import Flask
from abscribe_backend.services.cloud_jobs import Jobs, blueprint
from abscribe_backend.services.cloud_difficulty_worker import run
JOB = 'a' * 32
PAYLOAD = {'kind': 'score', 'questions': [{'Body Text': 'synthetic question'}], 'nRespondents': 2}
class S3:
    def __init__(self): self.data = {}
    def get_object(self, Bucket, Key):
        if Key not in self.data: raise ClientError({'Error': {'Code': 'NoSuchKey'}}, 'GetObject')
        return {'Body': io.BytesIO(self.data[Key])}
    def put_object(self, Bucket, Key, Body, **kw):
        if kw.get('IfNoneMatch') == '*' and Key in self.data:
            raise ClientError({'Error': {'Code': 'PreconditionFailed'}}, 'PutObject')
        self.data[Key] = Body
@pytest.fixture
def jobs():
    batch = Mock()
    batch.submit_job.return_value = {'jobId': 'aws-job'}
    batch.describe_jobs.return_value = {'jobs': [{'jobQueue': 'queue', 'jobDefinition': 'definition:1', 'status': 'RUNNING'}]}
    return Jobs(S3(), batch, 'bucket', 'queue', 'definition:1')
def client(jobs):
    app = Flask(__name__); app.register_blueprint(blueprint(lambda: jobs))
    return app.test_client()
def test_submit_is_durable_and_idempotent(jobs):
    for _ in range(2): assert client(jobs).post('/api/jobs/difficulty/' + JOB, json=PAYLOAD).status_code == 202
    assert jobs.read(JOB + '/input.json')['input'] == PAYLOAD
    assert jobs.batch.submit_job.call_count == 1
    args = jobs.batch.submit_job.call_args.kwargs
    assert args['containerOverrides']['environment'] == [{'name': 'PROMPTHIVE_JOB_ID', 'value': JOB}]
def test_reusing_id_for_different_input_rejected(jobs):
    jobs.submit(JOB, PAYLOAD)
    with pytest.raises(ValueError): jobs.submit(JOB, {**PAYLOAD, 'nRespondents': 3})
    assert jobs.batch.submit_job.call_count == 1
def test_logging_identity_does_not_restart_saved_paid_job(jobs):
    jobs.submit(JOB, PAYLOAD)
    assert jobs.submit(JOB, {**PAYLOAD, 'loggingContext': {'userId':'author'}})['status'] == 'running'
    assert jobs.batch.submit_job.call_count == 1
def test_lost_submission_response_reconciles_without_duplicate_paid_job(jobs):
    jobs.batch.submit_job.side_effect = TimeoutError()
    with pytest.raises(TimeoutError): jobs.submit(JOB, PAYLOAD)
    jobs.batch.get_paginator.return_value.paginate.return_value = [{'jobSummaryList': [{'jobId': 'recovered', 'jobName': 'ph-' + JOB}]}]
    assert jobs.submit(JOB, PAYLOAD)['status'] == 'running'
    assert jobs.read(JOB + '/submission.json')['batchId'] == 'recovered'
    assert jobs.batch.submit_job.call_count == 1
def test_uncertain_submission_not_blindly_retried(jobs):
    jobs.batch.submit_job.side_effect = TimeoutError()
    with pytest.raises(TimeoutError): jobs.submit(JOB, PAYLOAD)
    jobs.batch.get_paginator.return_value.paginate.return_value = [{'jobSummaryList': []}]
    assert jobs.submit(JOB, PAYLOAD)['status'] == 'submission_uncertain'
    assert jobs.batch.submit_job.call_count == 1
@pytest.mark.parametrize('payload', [None, {}, {'kind': 'publish'}, {**PAYLOAD, 'questions': []}, {**PAYLOAD, 'questions': ['bad']}, {**PAYLOAD, 'nRespondents': 301}, {**PAYLOAD, 'nRespondents': True}, {**PAYLOAD, 'difficultyFilter': []}])
def test_invalid_requests_make_no_cloud_calls(jobs, payload):
    with pytest.raises(ValueError): jobs.submit(JOB, payload)
    jobs.batch.submit_job.assert_not_called()
    assert not jobs.s3.data
def test_path_and_missing_config_and_missing_record(jobs):
    assert client(jobs).get('/api/jobs/difficulty/bad-id').status_code == 400
    assert client(None).get('/api/jobs/difficulty/' + JOB).status_code == 503
    assert client(jobs).get('/api/jobs/difficulty/' + JOB).status_code == 404
def test_worker_result_and_progress_survive_new_api_instance(jobs):
    jobs.submit(JOB, PAYLOAD)
    result = {'scores': [{'index': 0, 'difficultyLogit': 1.2, 'scored': True}], 'calibrationStatus': 'calibrated'}
    def execute(payload, progress):
        assert payload == PAYLOAD
        progress(1, 2, 'simulating'); return result
    assert run(jobs, JOB, execute) == 0
    restarted = Jobs(jobs.s3, jobs.batch, 'bucket', 'queue', 'definition:1')
    assert restarted.status(JOB)['result'] == result
    assert restarted.read(JOB + '/progress.json')['done'] == 1
    assert run(restarted, JOB, lambda *_: pytest.fail('Repeated paid processing')) == 0
def test_worker_exception_persists_safe_failure(jobs):
    jobs.submit(JOB, PAYLOAD)
    def broken(*_): raise RuntimeError('SECRET_DO_NOT_EXPOSE')
    assert run(jobs, JOB, broken) == 1
    result = jobs.status(JOB)
    assert result['status'] == 'failed'
    assert 'SECRET_DO_NOT_EXPOSE' not in json.dumps(result)
def test_soft_calibration_failure_is_not_success(jobs):
    jobs.submit(JOB, PAYLOAD)
    assert run(jobs, JOB, lambda *_: {'difficultyFilter': {'calibrationStatus': 'calibration_failed'}}) == 1
    assert jobs.status(JOB)['status'] == 'failed'
@pytest.mark.parametrize('state', ['FAILED', 'SUCCEEDED'])
def test_batch_terminal_without_result_is_never_reported_success(jobs, state):
    jobs.submit(JOB, PAYLOAD)
    jobs.batch.describe_jobs.return_value['jobs'][0]['status'] = state
    assert jobs.status(JOB)['status'] == 'failed'
    assert jobs.read(JOB + '/result.json')['status'] == 'failed'
def test_wrong_queue_or_definition_is_rejected(jobs):
    jobs.submit(JOB, PAYLOAD)
    jobs.batch.describe_jobs.return_value['jobs'][0]['jobQueue'] = 'unrelated'
    with pytest.raises(ValueError): jobs.status(JOB)
def test_worker_executes_existing_functions(monkeypatch):
    from abscribe_backend.services import cloud_difficulty_worker as worker
    from abscribe_backend.services.question_difficulty import difficulty_service
    from abscribe_backend.services import chatgpt_service
    score = Mock(return_value={'scores': [], 'calibrationStatus': 'calibrated'})
    calibrate = Mock(return_value=([{'Body Text': 'retained'}], {'calibrationStatus': 'calibrated'}))
    monkeypatch.setattr(difficulty_service, 'score_existing_questions', score)
    monkeypatch.setattr(chatgpt_service, 'apply_difficulty_filter_to_questions', calibrate)
    progress = Mock()
    assert worker.execute(PAYLOAD, progress)['scores'] == []
    score.assert_called_once_with(PAYLOAD['questions'], n_respondents=2, progress_callback=progress)
    payload = {'kind': 'calibrate', 'questions': PAYLOAD['questions'], 'difficultyFilter': {'noFilter': True}}
    assert worker.execute(payload, progress)['questions'] == [{'Body Text': 'retained'}]
    calibrate.assert_called_once_with(PAYLOAD['questions'], payload['difficultyFilter'], progress_callback=progress)

def test_interrupted_worker_does_not_repeat_calls(jobs):
    jobs.submit(JOB, PAYLOAD)
    jobs.write(JOB + '/execution.json', {'startedAt': 1})
    execute = Mock()
    assert run(jobs, JOB, execute) == 1
    execute.assert_not_called()
    jobs.batch.describe_jobs.return_value['jobs'][0]['status'] = 'FAILED'
    assert jobs.status(JOB)['status'] == 'failed'


def test_invalid_result_is_not_success(jobs):
    jobs.submit(JOB, PAYLOAD)
    assert run(jobs, JOB, lambda *_: {'unexpected': []}) == 1
    assert jobs.status(JOB)['status'] == 'failed'


def test_invalid_respondents_alias_rejected(jobs):
    with pytest.raises(ValueError):
        jobs.submit(JOB, {'kind': 'calibrate', 'questions': [{}], 'difficultyFilter': {'n_respondents': 500}})
    jobs.batch.submit_job.assert_not_called()

def test_updating_worker_definition_preserves_existing_job_status(jobs):
    jobs.submit(JOB, PAYLOAD)
    upgraded = Jobs(jobs.s3, jobs.batch, 'bucket', 'queue', 'definition:2')
    assert upgraded.status(JOB)['status'] == 'running'
    assert upgraded.submit(JOB, PAYLOAD)['status'] == 'running'
    assert jobs.batch.submit_job.call_count == 1

def test_sdk_cannot_automatically_retry_nonidempotent_batch_submit(monkeypatch):
    import boto3
    from abscribe_backend.services.cloud_jobs import configured_jobs
    calls = []
    def make_client(service, **kwargs):
        calls.append((service, kwargs)); return Mock()
    monkeypatch.setattr(boto3, 'client', make_client)
    for key, value in {'PROMPTHIVE_JOBS_BUCKET': 'bucket', 'PROMPTHIVE_BATCH_QUEUE': 'queue', 'PROMPTHIVE_BATCH_DEFINITION': 'definition'}.items():
        monkeypatch.setenv(key, value)
    configured_jobs.cache_clear()
    try:
        configured_jobs()
        config = next(kwargs['config'] for service, kwargs in calls if service == 'batch')
        assert config.retries['total_max_attempts'] == 1
    finally:
        configured_jobs.cache_clear()


def test_saved_success_survives_lost_s3_write_response(jobs, monkeypatch):
    jobs.submit(JOB, PAYLOAD)
    original = jobs.write
    def write(key, value, **kwargs):
        original(key, value, **kwargs)
        if key.endswith('/result.json') and value['status'] == 'succeeded':
            raise TimeoutError('response lost')
    monkeypatch.setattr(jobs, 'write', write)
    assert run(jobs, JOB, lambda *_: {'scores': []}) == 0
    assert jobs.status(JOB)['status'] == 'succeeded'

def test_calibration_top_level_count_reaches_the_existing_filter(jobs):
    jobs.submit(JOB, {'kind': 'calibrate', 'questions': [{}], 'nRespondents': 2})
    saved = jobs.read(JOB + '/input.json')['input']
    assert saved['difficultyFilter']['nRespondents'] == 2
    assert 'nRespondents' not in saved

def test_cloud_permission_failure_has_safe_actionable_diagnostics(jobs):
    jobs.batch.submit_job.side_effect = ClientError({'Error': {'Code': 'AccessDeniedException', 'Message': 'SECRET_MESSAGE'}}, 'SubmitJob')
    response = client(jobs).post('/api/jobs/difficulty/' + JOB, json=PAYLOAD)
    assert response.status_code == 502
    assert 'AccessDeniedException' in response.json['error']
    assert 'SECRET_MESSAGE' not in response.json['error']
    assert jobs.read(JOB + '/input.json') is not None
