"""Existing lab Firestore event schema, with bounded confirmation for cloud jobs."""
import logging
import os
import time

logger = logging.getLogger(__name__)
CONTEXT_FIELDS = {'userId', 'userName', 'spreadsheetId', 'lessonName', 'promptId',
                  'scratchpadId', 'generationRunId', 'clientTimestamp', 'userPromptHash',
                  'userPromptText', 'batchNumber', 'useOriginalItemsAsTemplates',
                  'useGeneratedItemsAsTemplates'}


def context(value, actor=None):
    result = {}
    if isinstance(value, dict):
        for key in CONTEXT_FIELDS:
            item = value.get(key)
            if isinstance(item, str): result[key] = item[:20000 if key == 'userPromptText' else 500]
            elif type(item) in (bool, int): result[key] = item
    if actor: result['userId'] = actor[:255]
    return result


def record(kind, *, started, payload, result=None, error=None, actor=None):
    if os.environ.get('PROMPTHIVE_EVENT_LOGGING') != 'firestore': return 'disabled'
    from . import event_logger
    event_logger.init()
    result = result if isinstance(result, dict) else {}
    # Preserve main's top-level link fields and cloud-specific nested context.
    nested = payload.get('loggingContext')
    ctx = context({**payload, **(nested if isinstance(nested, dict) else {})}, actor)
    try:
        common = dict(context=ctx, duration_ms=(time.monotonic() - started) * 1000, error=error)
        if kind == 'generation':
            future = event_logger.log_question_generation(
                messages=payload.get('messages'), requested_model=payload.get('model', 'gpt-4o'),
                used_model=result.get('model'), model_fallback=bool(result.get('modelFallback')),
                model_fallback_reason='Provider fallback' if result.get('modelFallback') else None, temperature=payload.get('temperature', 0),
                difficulty_filter=payload.get('difficultyFilter'), questions=result.get('questions'), **common)
        elif kind == 'hint_generation':
            future = event_logger.log_hint_generation(
                messages=payload.get('messages'), requested_model=payload.get('model', 'gpt-4o'),
                used_model=result.get('model'), model_fallback=bool(result.get('modelFallback')),
                temperature=payload.get('temperature', 0), hints=result.get('hints'), **common)
        else:
            meta = result.get('difficultyFilter', result)
            future = event_logger.log_difficulty_estimation(
                source='estimate_button' if payload.get('kind') == 'score' else 'after_generation',
                questions=payload.get('questions'), scores=result.get('scores'),
                n_respondents=result.get('nRespondents', meta.get('nRespondents', payload.get('nRespondents', (payload.get('difficultyFilter') or {}).get('nRespondents')))),
                calibration_meta=meta, **common)
        status = event_logger.confirm_write(future)
    except Exception as exc:
        logger.warning('Event logging failed (%s)', type(exc).__name__)
        status = 'failed'
    # Operational logs contain only category and outcome; research records stay in Firestore.
    logger.info('PromptHive event kind=%s persistence=%s', kind, status)
    return status
