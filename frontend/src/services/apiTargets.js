// Only the short API migrates in Step 2. Durable jobs and Mongo routes remain separate.
export const SHORT_API_PATHS = new Set([
  '/chatGPT/chat', '/chatGPT/json', '/chatGPT/models',
  '/api/google-sheets/data', '/api/google-sheets/titles', '/api/google-sheets/file-name',
  '/api/google-sheets/append', '/api/google-sheets/create', '/api/google-sheets/delete-rows', '/api/google-sheets/update-columns',
]);
export function isShortApiPath(path) {
  return SHORT_API_PATHS.has(String(path || '').split('?')[0]);
}

// Shared workflows retain their existing paths and response shapes.
export function isSharedApiPath(path) {
  return /^\/(documents(?:\/|$|\?)|recipes(?:\/|$)|api\/prompt-library\/)/.test(String(path || ''));
}

export function apiTargetFor(path, {legacyBase, shortBase, sharedBase, cloudOnly=false}) {
  if (isShortApiPath(path)) {
    if (cloudOnly && !shortBase) throw new Error('AWS short API is not configured.');
    return shortBase || legacyBase;
  }
  if (isSharedApiPath(path)) {
    if (cloudOnly && !sharedBase) throw new Error('AWS shared API is not configured.');
    return sharedBase || legacyBase;
  }
  if (cloudOnly) throw new Error('This legacy API route is disabled in AWS-only mode. Use Course materials for instructor sign-in.');
  return legacyBase;
}
