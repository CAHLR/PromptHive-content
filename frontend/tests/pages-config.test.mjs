import test from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'esbuild';
const origin='https://testonly.cloudfront.net';
const bundled=await build({entryPoints:[new URL('../src/services/courseMaterialsService.js',import.meta.url).pathname],
 bundle:true,write:false,format:'esm',define:{'import.meta.env':JSON.stringify({VITE_COURSE_MATERIALS_API_BASE_URL:origin})}});
const service=await import('data:text/javascript;base64,'+Buffer.from(bundled.outputFiles[0].text).toString('base64'));
test('Pages uses the remote instructor session for upload/review API calls, without a second access code',async()=>{
 const saved=globalThis.fetch; const calls=[];
 globalThis.fetch=async(url,options)=>{
  calls.push({url,options});
  if(url.endsWith('/session')&&options.method==='POST') return new Response(JSON.stringify({authenticated:true,accessToken:'t'.repeat(43)}));
  if(url.endsWith('/session')) return new Response(JSON.stringify({authenticated:false}));
  return new Response(JSON.stringify({materials:[],courses:[]}));
 };
 try{
  await service.getSession();
  await service.signIn('synthetic@example.test','synthetic-password');
  await service.getCatalog(); await service.listMaterials();
  for(const {url,options} of calls){assert(url.startsWith(origin+'/api/course-materials/'));assert.equal(options.headers['X-PromptHive-Access-Code'],undefined);}
  assert.equal(calls[1].options.body.includes('"issueToken":true'),true);
  for(const {options} of calls.slice(2))assert.equal(options.headers.Authorization,'Bearer '+'t'.repeat(43));
  assert(service.reviewAssetUrl('id','figures/one.png').startsWith(origin+'/api/course-materials/'));
 }finally{globalThis.fetch=saved;}
});
