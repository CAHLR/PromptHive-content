"""Durable difficulty jobs: immutable S3 inputs/results and on-demand AWS Batch.

The API never runs calibration. All lab authors share the same IAM-protected pilot
workspace. IDs are server-validated UUIDs, never S3 paths supplied by callers.
"""
from __future__ import annotations
import hashlib
import json
import logging
import os
import re
import time
from functools import lru_cache

from flask import Blueprint, jsonify, request
from botocore.exceptions import ClientError

ID = re.compile(r'^[0-9a-f]{32}$')
KINDS = {'score', 'calibrate'}
PREFIX = 'difficulty/'
logger = logging.getLogger(__name__)


def validate(payload):
    if not isinstance(payload, dict) or payload.get('kind') not in KINDS:
        raise ValueError('Choose score or calibrate.')
    questions = payload.get('questions')
    if not isinstance(questions, list) or not 1 <= len(questions) <= 200 or not all(isinstance(q, dict) for q in questions):
        raise ValueError('Provide between 1 and 200 question objects.')
    count = payload.get('nRespondents')
    settings = payload.get('difficultyFilter')
    if settings is not None and not isinstance(settings, dict):
        raise ValueError('difficultyFilter must be an object.')
    if payload['kind'] == 'calibrate':
        filter_count = (settings or {}).get('nRespondents')
        if filter_count is None:
            filter_count = (settings or {}).get('n_respondents')
        if filter_count is not None:
            count = filter_count
    if count is not None and (type(count) is not int or not 1 <= count <= 300):
        raise ValueError('nRespondents must be an integer between 1 and 300.')
    # Persist only supported fields, never arbitrary environment/command overrides.
    normalized = {k: payload[k] for k in ('kind', 'questions', 'nRespondents', 'difficultyFilter') if k in payload}
    if 'loggingContext' in payload:
        from .cloud_events import context
        normalized['loggingContext'] = context(payload['loggingContext'])
    if payload['kind'] == 'calibrate' and count is not None:
        # The existing calibration function reads the count from its filter,
        # while score-existing reads a top-level argument. Never validate a
        # caller's small count and then accidentally run the larger fallback.
        normalized['difficultyFilter'] = {**(settings or {}), 'nRespondents': count}
        normalized.pop('nRespondents', None)
    return normalized


class Jobs:
    def __init__(self, s3, batch, bucket, queue, definition):
        self.s3, self.batch = s3, batch
        self.bucket, self.queue, self.definition = bucket, queue, definition

    def read(self, key):
        try:
            return json.loads(self.s3.get_object(Bucket=self.bucket, Key=PREFIX + key)['Body'].read())
        except ClientError as e:
            if e.response['Error']['Code'] in ('NoSuchKey', '404'):
                return None
            raise

    def write(self, key, value, **extra):
        self.s3.put_object(Bucket=self.bucket, Key=PREFIX + key, Body=json.dumps(value, allow_nan=False).encode(), ContentType='application/json', **extra)

    def submit(self, job_id, payload):
        if not ID.fullmatch(job_id):
            raise ValueError('Invalid job ID.')
        normalized = validate(payload)
        # Logging metadata must not change job identity or invalidate saved pre-migration IDs.
        semantic_input = {k: v for k, v in normalized.items() if k != 'loggingContext'}
        fingerprint = hashlib.sha256(json.dumps(semantic_input, sort_keys=True, allow_nan=False).encode()).hexdigest()
        entry = {'id': job_id, 'fingerprint': fingerprint, 'createdAt': time.time(),
                 'queue': self.queue, 'definition': self.definition, 'input': normalized}
        # Conditional creation is both the retry boundary and submission lock. If
        # SubmitJob's reply is lost, never blindly submit the paid work twice.
        try:
            self.write(job_id + '/input.json', entry, IfNoneMatch='*')
        except ClientError as e:
            if e.response['Error']['Code'] not in ('PreconditionFailed', '412', 'ConditionalRequestConflict'):
                raise
            old = self.read(job_id + '/input.json')
            if not old or old['fingerprint'] != fingerprint:
                raise ValueError('This job ID belongs to a different request.')
            return self.status(job_id)
        response = self.batch.submit_job(jobName='ph-' + job_id, jobQueue=self.queue, jobDefinition=self.definition,
            containerOverrides={'environment': [{'name': 'PROMPTHIVE_JOB_ID', 'value': job_id}]})
        self.write(job_id + '/submission.json', {'batchId': response['jobId']})
        return {'id': job_id, 'status': 'queued'}

    def status(self, job_id):
        entry = self.read(job_id + '/input.json')
        if entry is None:
            return None
        result = self.read(job_id + '/result.json')
        if result is not None:
            return {'id': job_id, **result}
        submission = self.read(job_id + '/submission.json')
        if not submission:
            # Recover a successful submission whose API response/write was lost.
            matches = []
            pages = self.batch.get_paginator('list_jobs').paginate(jobQueue=entry['queue'],
                filters=[{'name': 'JOB_NAME', 'values': ['ph-' + job_id]}])
            for page in pages:
                matches.extend(j for j in page.get('jobSummaryList', []) if j['jobName'] == 'ph-' + job_id)
            if len(matches) == 1:
                submission = {'batchId': matches[0]['jobId']}
                self.write(job_id + '/submission.json', submission)
            else:
                return {'id': job_id, 'status': 'submission_uncertain',
                    'error': 'Submission is being reconciled. Do not start another paid run; check AWS Batch if this persists.'}
        described = self.batch.describe_jobs(jobs=[submission['batchId']]).get('jobs', [])
        if not described:
            return {'id': job_id, 'status': 'unknown', 'error': 'AWS Batch no longer has this job. No saved result was found; operator investigation is required.'}
        job = described[0]
        if job['jobQueue'] != entry['queue'] or job['jobDefinition'] != entry['definition']:
            raise ValueError('Job does not belong to the configured PromptHive queue/definition.')
        state = job['status']
        if state in ('FAILED', 'SUCCEEDED'):
            # A Batch success alone is not proof of a valid scoring result.
            failure = {'status': 'failed', 'error': 'Worker stopped without a verified result. Check the private AWS Batch/CloudWatch logs before retrying.'}
            self.write(job_id + '/result.json', failure)
            return {'id': job_id, **failure}
        progress = self.read(job_id + '/progress.json')
        return {'id': job_id, 'status': 'running' if state == 'RUNNING' else 'queued', 'progress': progress}


@lru_cache(maxsize=1)
def configured_jobs():
    names = ['PROMPTHIVE_JOBS_BUCKET', 'PROMPTHIVE_BATCH_QUEUE', 'PROMPTHIVE_BATCH_DEFINITION']
    if not all(os.environ.get(n) for n in names):
        return None
    import boto3
    from botocore.config import Config
    # SubmitJob has no idempotency token. SDK retries after a lost response could
    # enqueue a second paid run before our reconciliation code sees the first.
    batch = boto3.client('batch', config=Config(retries={'total_max_attempts': 1, 'mode': 'standard'}))
    return Jobs(boto3.client('s3'), batch, *(os.environ[n] for n in names))


def blueprint(provider=configured_jobs):
    bp = Blueprint('cloud_jobs', __name__)

    @bp.route('/api/jobs/difficulty/<job_id>', methods=['GET', 'POST'])
    def job(job_id):
        if not ID.fullmatch(job_id):
            return jsonify(error='Invalid job ID.'), 400
        jobs = provider()
        if jobs is None:
            return jsonify(error='AWS difficulty jobs are not configured. Deploy the jobs stack and configure its outputs.'), 503
        try:
            if request.method == 'POST':
                payload = request.get_json(silent=True)
                if isinstance(payload, dict) and request.headers.get('X-PromptHive-Actor'):
                    from .cloud_events import context
                    payload['loggingContext'] = context(
                        payload.get('loggingContext'), request.headers['X-PromptHive-Actor'],
                        request.headers.get('X-PromptHive-Session-Id'))
                value = jobs.submit(job_id, payload)
            else:
                value = jobs.status(job_id)
            if value is None:
                return jsonify(error='Job not found.'), 404
            return jsonify(value), 202 if request.method == 'POST' else 200
        except ValueError as e:
            return jsonify(error=str(e)), 400
        except ClientError as e:
            # AWS error codes/operation names are useful diagnostics; the full
            # service exception can include request data and stays out of logs.
            code = e.response.get('Error', {}).get('Code', 'Unknown')
            logger.error('Difficulty job AWS operation %s failed (%s)', e.operation_name, code)
            return jsonify(error=f'AWS difficulty job request failed ({code}). Check the job bucket, Batch queue and IAM permissions. Reconnect with the same job ID before retrying.'), 502
    return bp
