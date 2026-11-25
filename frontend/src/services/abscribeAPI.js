import axios from "axios";
import {authHeaders, rememberSession} from './instructorAuth.mjs';
import { API_BASE_URL, SHORT_API_BASE_URL, SHARED_API_BASE_URL, CLOUD_ONLY } from "../config";

import { apiTargetFor, isSharedApiPath, isShortApiPath } from "./apiTargets";

const apiClient = axios.create({
  baseURL: API_BASE_URL, // Replace with your API's base URL
  headers: {
    "Content-Type": "application/json",
  },
});

apiClient.interceptors.request.use((config) => {
  config.baseURL = apiTargetFor(config.url, {legacyBase:API_BASE_URL, shortBase:SHORT_API_BASE_URL, sharedBase:SHARED_API_BASE_URL, cloudOnly:CLOUD_ONLY});
  if (SHARED_API_BASE_URL && isSharedApiPath(config.url)) {
    config.baseURL = SHARED_API_BASE_URL;
    config.withCredentials = true;
    config.headers['X-Course-Materials-Request'] = '1';
  }
  if (SHORT_API_BASE_URL && isShortApiPath(config.url)) {
    config.withCredentials = true;
    config.headers['X-Course-Materials-Request'] = '1';
  }
  if (config.withCredentials) Object.assign(config.headers, authHeaders());
  return config;
});
apiClient.interceptors.response.use(response => response, error => {
  if (error.response?.status === 401) rememberSession({authenticated:false});
  return Promise.reject(error);
});

export default apiClient;
