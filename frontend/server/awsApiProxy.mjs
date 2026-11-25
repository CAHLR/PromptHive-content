// Node/Vite only. Never import this module into browser code.
import { defaultProvider } from '@aws-sdk/credential-provider-node';
import { SignatureV4 } from '@smithy/signature-v4';
import { HttpRequest } from '@smithy/protocol-http';
import { Sha256 } from '@aws-crypto/sha256-js';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';

const reads = new Set(['/health', '/chatGPT/models', '/api/google-sheets/data', '/api/google-sheets/titles', '/api/google-sheets/file-name']);
const writes = new Set(['/chatGPT/chat', '/chatGPT/json', '/api/google-sheets/append', '/api/google-sheets/create', '/api/google-sheets/delete-rows', '/api/google-sheets/update-columns']);
export function parseTarget(value) {
  const url = new URL(value);
  const match = url.hostname.match(/^[a-z0-9]+\.lambda-url\.([a-z0-9-]+)\.on\.aws$/);
  if (url.protocol !== 'https:' || !match || url.username || url.password || url.port || url.pathname !== '/' || url.search || url.hash) throw new Error('PROMPTHIVE_AWS_API_URL must be an HTTPS Lambda Function URL origin.');
  return {url, region: match[1]};
}
export function createAwsApiProxy({target, profile, credentials = defaultProvider(profile ? {profile} : {}), fetcher = fetch}) {
  const {url, region} = parseTarget(target);
  const signer = new SignatureV4({credentials, service: 'lambda', region, sha256: Sha256});
  return async (req, res, next) => {
    if (!req.url?.startsWith('/aws-api/')) return next();
    const reply = (status, error) => {res.writeHead(status, {'Content-Type':'application/json', 'Cache-Control':'no-store'});res.end(JSON.stringify({error}));};
    try {
      const local = new URL(`http://${req.headers.host}`);
      const origin = req.headers.origin;
      if (!['localhost','127.0.0.1','[::1]'].includes(local.hostname) || origin && origin !== local.origin) return reply(403,'AWS API proxy is restricted to the same local browser origin.');
      const requested = new URL(req.url.slice('/aws-api'.length),url);
      const jobRoute = /^\/api\/jobs\/difficulty\/[0-9a-f]{32}$/.test(requested.pathname) && ['GET','POST'].includes(req.method);
      if (requested.origin !== url.origin || !(req.method === 'GET' && reads.has(requested.pathname) || req.method === 'POST' && writes.has(requested.pathname) || jobRoute)) return reply(404,'This route is not part of the short AWS API.');
      if (req.method === 'POST' && !req.headers['content-type']?.startsWith('application/json')) return reply(415,'Use application/json.');
      const chunks = [];let size=0;
      for await (const chunk of req) {size += chunk.length;if (size>5*1024*1024)return reply(413,'Request exceeds 5 MB.');chunks.push(chunk);}
      const body = req.method === 'POST' ? Buffer.concat(chunks) : undefined;
      const query = {};
      for (const [key,value] of requested.searchParams) {query[key] = query[key] === undefined ? value : [...(Array.isArray(query[key]) ? query[key] : [query[key]]),value];}
      const signed = await signer.sign(new HttpRequest({protocol:'https:',hostname:url.hostname,method:req.method,path:requested.pathname,query,
        headers:{host:url.hostname, ...(body ? {'content-type':'application/json'} : {}),accept:req.headers.accept || 'application/json'},body}));
      const controller = new AbortController();
      res.once('close',()=>controller.abort());
      const upstream = await fetcher(requested,{method:req.method,headers:signed.headers,body,redirect:'manual',signal:controller.signal});
      if (upstream.status>=300 && upstream.status<400) return reply(502,'Unexpected AWS API redirect.');
      const headers={'Cache-Control':'no-store'};
      for (const name of ['content-type','x-accel-buffering']) if(upstream.headers.has(name))headers[name]=upstream.headers.get(name);
      res.writeHead(upstream.status,headers);res.flushHeaders();
      if(upstream.body) await pipeline(Readable.fromWeb(upstream.body),res);else res.end();
    } catch {
      if(res.headersSent)res.destroy();else reply(502,'AWS API unavailable. Check the Function URL, AWS profile, session expiry, and invoke permissions.');
    }
  };
}
export function awsApiPlugin(env) {
  return {name:'prompthive-aws-api',configureServer(server){
    if(env.PROMPTHIVE_AUTHENTICATED_API_URL || env.PROMPTHIVE_USE_SESSION_GATEWAY === '1') return;
    if(env.PROMPTHIVE_AWS_API_URL)server.middlewares.use(createAwsApiProxy({target:env.PROMPTHIVE_AWS_API_URL,profile:env.AWS_PROFILE || process.env.AWS_PROFILE}));
  }};
}
