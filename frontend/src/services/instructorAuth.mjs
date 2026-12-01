// Per-tab, short-lived opaque token. Passwords are never stored in the browser.
export const AUTH_REQUIRED_EVENT = 'prompthive:instructor-sign-in-required';
const KEY = 'prompthive:instructor-access-token';
let memoryToken;
export function authHeaders(headers = {}) {
  let token = memoryToken;
  try { token ||= globalThis.sessionStorage?.getItem(KEY); } catch { /* Use the in-memory token if browser storage is blocked. */ }
  return {...headers, 'X-Course-Materials-Request': '1', ...(token ? {Authorization: `Bearer ${token}`} : {})};
}
export function rememberSession(value) {
  if (typeof value?.accessToken === 'string' && /^[A-Za-z0-9_-]{43}$/.test(value.accessToken)) memoryToken = value.accessToken;
  else if (value?.authenticated === false) memoryToken = undefined;
  try {
    if (typeof value?.accessToken === 'string' && /^[A-Za-z0-9_-]{43}$/.test(value.accessToken)) globalThis.sessionStorage?.setItem(KEY, value.accessToken);
    else if (value?.authenticated === false) globalThis.sessionStorage?.removeItem(KEY);
  } catch { /* Session cookies continue to work through the local proxy. */ }
  if (value?.authenticated === false && typeof globalThis.window?.dispatchEvent === 'function') {
    globalThis.window.dispatchEvent(new Event(AUTH_REQUIRED_EVENT));
  }
}
export async function authenticatedFetch(url, options = {}) {
  const response = await fetch(url, {...options, credentials: 'include', headers: authHeaders(options.headers)});
  if (response.status === 401) rememberSession({authenticated:false});
  return response;
}
