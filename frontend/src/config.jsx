// Backend API base URL.
//
// Resolution order:
//   1. VITE_REACT_APP_API_BASE_URL  (set in Netlify env vars, or frontend/.env.local
//      for local dev — this is the preferred way; no code change needed per env)
//   2. The fallback string below.
//
// For a production build, EITHER set VITE_REACT_APP_API_BASE_URL in Netlify's
// build environment, OR replace BACKEND_URL_HERE with your deployed backend URL
// (e.g. 'https://api.your-domain.edu' or 'https://<server-ip>:8081').
export const API_BASE_URL =
  import.meta.env.VITE_REACT_APP_API_BASE_URL || 'BACKEND_URL_HERE';

// Optional migration target. For a local UI use /aws-api with the IAM-signing Vite proxy.
// Leave unset to preserve the existing local/Quadro backend. Never set AWS credentials in VITE_* variables.
export const SHORT_API_BASE_URL = import.meta.env.VITE_PROMPTHIVE_SHORT_API_BASE_URL || (import.meta.env.VITE_PROMPTHIVE_CLOUD_ONLY === '1' ? '' : API_BASE_URL);

// Enable only after the jobs stack and API have passed live verification.
export const DIFFICULTY_JOBS_API_BASE_URL = import.meta.env.VITE_PROMPTHIVE_JOBS_API_BASE_URL || "";

// Same-origin EC2 proxy, reusing the Course Materials instructor session.
export const SHARED_API_BASE_URL = import.meta.env.VITE_PROMPTHIVE_SHARED_API_BASE_URL || "";

export const CLOUD_ONLY = import.meta.env.VITE_PROMPTHIVE_CLOUD_ONLY === "1";
