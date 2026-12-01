import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import {createAwsApiProxy, parseTarget, awsApiPlugin} from '../server/awsApiProxy.mjs';

const target='https://testonly.lambda-url.us-west-2.on.aws/';
const credentials={accessKeyId:'TESTONLYACCESS',secretAccessKey:'TESTONLYSECRET',sessionToken:'TESTONLYTOKEN'};
const {build}=await import('esbuild');
const compiled = await build({entryPoints:[new URL('../src/services/apiTargets.js',import.meta.url).pathname],bundle:true,write:false,format:'esm'});
const {isShortApiPath} = await import('data:text/javascript;base64,'+Buffer.from(compiled.outputFiles[0].text).toString('base64'));

test('only the short API is selected; background and database APIs stay on their backend',()=>{
  assert.ok(isShortApiPath('/api/google-sheets/data?spreadsheetId=test'));
  assert.ok(isShortApiPath('/chatGPT/json'));
  for(const path of ['/documents','/chatGPT/score-existing-questions','/api/course-materials/materials','https://other.test/chatGPT/chat'])assert.equal(isShortApiPath(path),false);
});
test('signing target must be a Lambda HTTPS origin',()=>{
  for(const url of ['http://testonly.lambda-url.us-west-2.on.aws/','https://example.test','https://a:b@testonly.lambda-url.us-west-2.on.aws/','https://testonly.lambda-url.us-west-2.on.aws/path'])assert.throws(()=>parseTarget(url));
  assert.equal(parseTarget(target).region,'us-west-2');
});
async function fixture(t,fetcher){
  const middleware=createAwsApiProxy({target,credentials,fetcher});
  const server=http.createServer((req,res)=>middleware(req,res,()=>{res.writeHead(404);res.end();}));
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  t.after(()=>new Promise(resolve=>{server.closeAllConnections();server.close(resolve);}));
  return 'http://127.0.0.1:'+server.address().port;
}
test('signs query/body without forwarding browser credentials and streams SSE',async t=>{
  const base=await fixture(t,async(url,options)=>{
    assert.equal(url.searchParams.get('spreadsheetId'),'a b');
    assert.match(options.headers.authorization,/AWS4-HMAC-SHA256/);
    assert.equal(options.headers['x-amz-security-token'],'TESTONLYTOKEN');
    assert.equal(options.headers.cookie,undefined);
    assert.equal(options.redirect,'manual');
    assert.equal(JSON.parse(options.body.toString()).messages[0].content,'test');
    return new Response('data: first\n\ndata: second\n\n',{headers:{'Content-Type':'text/event-stream'}});
  });
  const response=await fetch(base+'/aws-api/chatGPT/chat?spreadsheetId=a%20b',{method:'POST',headers:{'Content-Type':'application/json',Cookie:'PRIVATE',Authorization:'PRIVATE'},body:JSON.stringify({messages:[{role:'user',content:'test'}]})});
  assert.equal(response.status,200);assert.match(response.headers.get('content-type'),/event-stream/);
  assert.equal(await response.text(),'data: first\n\ndata: second\n\n');
});
test('cross-site callers, unsupported routes and redirects are blocked',async t=>{
  let calls=0;const base=await fixture(t,async()=>{calls++;return new Response(null,{status:302});});
  assert.equal((await fetch(base+'/aws-api/chatGPT/models',{headers:{Origin:'https://evil.test'}})).status,403);
  assert.equal((await fetch(base+'/aws-api/documents')).status,404);
  assert.equal(calls,0);
  assert.equal((await fetch(base+'/aws-api/chatGPT/models')).status,502);
});
test('durable job routes are signed, but arbitrary IDs and unsupported methods are blocked',async t=>{
  let calls=0;const base=await fixture(t,async(url,options)=>{
    calls++;assert.match(options.headers.authorization,/AWS4-HMAC-SHA256/);
    return new Response(JSON.stringify({status:'queued'}));
  });
  const path=base+'/aws-api/api/jobs/difficulty/'+'a'.repeat(32);
  assert.equal((await fetch(path)).status,200);
  assert.equal((await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})).status,200);
  assert.equal((await fetch(path,{method:'DELETE'})).status,404);
  assert.equal((await fetch(base+'/aws-api/api/jobs/difficulty/not-a-uuid')).status,404);
  assert.equal(calls,2);
});

test('authenticated gateway mode disables laptop IAM signing even with stale local settings',()=>{
  for (const configuration of [
    {PROMPTHIVE_AUTHENTICATED_API_URL:'https://testonly.cloudfront.net'},
    {PROMPTHIVE_USE_SESSION_GATEWAY:'1'},
  ]) {
    let uses=0;
    awsApiPlugin({...configuration,PROMPTHIVE_AWS_API_URL:'invalid-stale-target',AWS_PROFILE:'nonexistent'})
      .configureServer({middlewares:{use(){uses++;}}});
    assert.equal(uses,0);
  }
});
