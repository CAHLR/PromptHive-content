// Opt-in durable jobs. Store identifiers only, never question text or credentials.
import {authHeaders} from './instructorAuth.mjs';
export async function runDifficultyJob(base, payload, {
  onProgress, fetcher = fetch, storage = globalThis.localStorage,
  cryptoApi = globalThis.crypto, sleep = ms => new Promise(resolve => setTimeout(resolve, ms)),
  maxPolls = 2160, confirmRetry,
} = {}) {
  // Added/changed audit metadata must not abandon a saved pre-upgrade paid job.
  const semanticPayload = Object.fromEntries(Object.entries(payload).filter(([key]) => key !== 'loggingContext'));
  const digest = [...new Uint8Array(await cryptoApi.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify(semanticPayload))))]
    .map(byte => byte.toString(16).padStart(2, '0')).join('');
  const key = `prompthive:difficulty:${base}:${digest}`;
  let id;
  try { id = storage?.getItem(key); } catch { /* Storage may be disabled. */ }
  const resumed = Boolean(id && /^[0-9a-f]{32}$/.test(id));
  if (!resumed) {
    id = cryptoApi.randomUUID().replaceAll('-', '');
    // Save before submitting so a lost POST response does not duplicate paid work.
    try {
      storage.setItem(key, id);
      if (storage.getItem(key) !== id) throw new Error('Storage write failed');
    } catch {
      throw new Error('Enable browser local storage before starting AWS scoring so its job ID can survive refresh.');
    }
  }
  const url = `${base}/api/jobs/difficulty/${id}`;
  async function call(method) {
    const response = await fetcher(url, {method, credentials: 'include', headers: authHeaders({'Content-Type':'application/json'}),
      signal: AbortSignal.timeout(30_000),
      ...(method === 'POST' ? {body: JSON.stringify(payload)} : {})});
    const value = await response.json();
    if (!response.ok) throw new Error(value.error || `Difficulty job request failed (${response.status}). Job ID: ${id}`);
    return value;
  }
  // Re-posting the SAME ID is idempotent, including after a refresh/failed fetch.
  let state = await call('POST');
  onProgress?.({phase: 'queued', message: `${resumed ? 'Reconnecting to saved' : 'Queued'} scoring job`, jobId: id});
  for (let poll = 0; poll < maxPolls; poll++) {
    if (state.status === 'succeeded') {
      try { storage?.removeItem(key); } catch { /* Best effort. */ }
      return state.result;
    }
    if (['failed', 'unknown'].includes(state.status)) {
      if (resumed && state.status === 'failed' && confirmRetry && await confirmRetry(state)) {
        try { storage?.removeItem(key); } catch { throw new Error('Cannot save a new retry ID. Enable local storage before retrying.'); }
        return runDifficultyJob(base, payload, {onProgress, fetcher, storage, cryptoApi, sleep, maxPolls});
      }
      // Keep ID: repeating Generate reconnects instead of silently spending again.
      const error = new Error(`${state.error || 'Difficulty job failed.'} Job ID: ${id}${state.status === 'failed' ? ' Repeat this request to choose a new paid retry.' : ''}`);
      error.jobId = id;
      throw error;
    }
    onProgress?.({phase: state.progress?.phase || state.status, ...state.progress,
      message: state.status === 'submission_uncertain' ? state.error : state.status === 'running' ? 'Scoring questions…' : 'Waiting for scoring worker…', jobId: id});
    await sleep(5000);
    state = await call('GET');
  }
  throw new Error(`Stopped waiting; scoring continues in AWS. Run this request again to reconnect. Job ID: ${id}`);
}
