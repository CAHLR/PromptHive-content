"""One Batch task, one saved difficulty request; no HTTP request lifetime."""
from __future__ import annotations
import os
import time
from botocore.exceptions import ClientError
from .cloud_jobs import ID, Jobs


def run(jobs, job_id, execute):
    if not ID.fullmatch(job_id):
        raise ValueError('Invalid job ID')
    if jobs.read(job_id + '/result.json') is not None:
        return 0  # Do not repeat completed paid calls on accidental restart.
    record = jobs.read(job_id + '/input.json')
    if record is None:
        raise ValueError('Job input is missing')
    try:
        jobs.write(job_id + '/execution.json', {'startedAt': time.time()}, IfNoneMatch='*')
    except ClientError as e:
        if e.response['Error']['Code'] in ('PreconditionFailed', '412', 'ConditionalRequestConflict'):
            # An interrupted run must be explicitly retried under a new job ID;
            # replaying it could duplicate calls already billed by the provider.
            print('Execution already started; refusing duplicate paid work.', flush=True)
            return 1
        raise
    last = [0.0]
    def progress(done, total, phase='simulating'):
        now = time.monotonic()
        if now - last[0] >= 3 or done == total:
            jobs.write(job_id + '/progress.json', {'done': int(done), 'total': int(total), 'phase': phase})
            last[0] = now
    try:
        started = time.monotonic()
        payload = execute(record['input'], progress)
        expected = 'scores' if record['input']['kind'] == 'score' else 'questions'
        if not isinstance(payload, dict) or not isinstance(payload.get(expected), list):
            raise ValueError('Worker returned an invalid scoring result')
        # Existing scoring can soft-fail. Preserve its diagnostic payload, but
        # never present a calibration error as a successful job.
        meta = payload.get('difficultyFilter', payload)
        if meta.get('calibrationStatus') in ('error', 'calibration_failed') or payload.get('difficultyFilterError'):
            raise RuntimeError('Calibration reported a failure')
        from .cloud_events import record as log_event
        logging_status = log_event('difficulty', started=started, payload=record['input'], result=payload)
        jobs.write(job_id + '/result.json', {'status': 'succeeded', 'result': payload, 'eventLogging': logging_status, 'finishedAt': time.time()})
        return 0
    except Exception as e:
        # A successful S3 write with a lost response must not be overwritten by
        # a failure receipt. Reconcile the saved result before recording failure.
        saved = jobs.read(job_id + '/result.json')
        if saved and saved.get('status') == 'succeeded':
            return 0
        # Provider errors can contain prompts or credentials. Keep them out of
        # API responses and logs; record a safe, actionable failure category.
        print('Difficulty worker failed: ' + type(e).__name__, flush=True)
        from .cloud_events import record as log_event
        log_event('difficulty', started=started, payload=record['input'], error=type(e).__name__)
        jobs.write(job_id + '/result.json', {'status': 'failed', 'error': 'Scoring failed (' + type(e).__name__ + '). Check worker configuration and private logs before retrying.', 'finishedAt': time.time()})
        return 1


def execute(payload, progress):
    from .question_difficulty.difficulty_service import sanitize_for_json, score_existing_questions
    if payload['kind'] == 'score':
        return sanitize_for_json(score_existing_questions(payload['questions'], n_respondents=payload.get('nRespondents'), progress_callback=progress))
    from .chatgpt_service import apply_difficulty_filter_to_questions
    questions, meta = apply_difficulty_filter_to_questions(payload['questions'], payload.get('difficultyFilter'), progress_callback=progress)
    return sanitize_for_json({'questions': questions, 'difficultyFilter': meta})


def main():
    # Load the same approved secret as the short API, before importing model clients.
    from abscribe_backend.serverless_api import load_secret
    load_secret()
    import boto3
    jobs = Jobs(boto3.client('s3'), None, os.environ['PROMPTHIVE_JOBS_BUCKET'], '', '')
    raise SystemExit(run(jobs, os.environ['PROMPTHIVE_JOB_ID'], execute))


if __name__ == '__main__':
    main()
