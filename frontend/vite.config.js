import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import { awsApiPlugin } from './server/awsApiProxy.mjs';
import { materialsTunnelPlugin, courseMaterialsProxyError } from './server/materialsTunnel.mjs';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const gateway = env.PROMPTHIVE_AUTHENTICATED_API_URL;
  if (gateway && !/^https:\/\/[a-z0-9]+\.cloudfront\.net\/?$/.test(gateway)) {
    throw new Error('PROMPTHIVE_AUTHENTICATED_API_URL must be the approved CloudFront HTTPS origin.');
  }
  const backend = gateway || env.VITE_COURSE_MATERIALS_PROXY_TARGET || 'http://127.0.0.1:8082';
  const tunnelEnv = gateway ? {...env, PROMPTHIVE_MATERIALS_SSM_INSTANCE: ''} : env;
  return {
    base: './',
    build: {
      outDir: 'build',
    },
    plugins: [react(), awsApiPlugin(env), materialsTunnelPlugin(tunnelEnv)],
    server: {
      proxy: {
        ...((gateway || env.PROMPTHIVE_USE_SESSION_GATEWAY === '1') ? {'/aws-api': {
          target: backend, changeOrigin: true,
          configure(proxy) { proxy.removeAllListeners('error'); proxy.on('error', (error, request, response) => courseMaterialsProxyError(error, request, response, Boolean(gateway))); },
        }} : {}),
        '/api/shared': {
          target: backend,
          changeOrigin: true,
          configure(proxy) {
            proxy.removeAllListeners('error');
            proxy.on('error', (error, request, response) => courseMaterialsProxyError(error, request, response, Boolean(gateway)));
          },
        },
        '/api/course-materials': {
          target: backend,
          changeOrigin: true,
          configure(proxy) {
            proxy.removeAllListeners('error');
            proxy.on('error', (error, request, response) => courseMaterialsProxyError(error, request, response, Boolean(gateway)));
          },
        },
        '/api': {
          target: env.VITE_REACT_APP_API_PROXY_URL,
          changeOrigin: true,
          secure: false,
          rewrite: (path) => path.replace(/^\/api/, '')
        },
        cors: false
      },
    },
  };
});
