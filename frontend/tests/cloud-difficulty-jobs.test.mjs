import test from 'node:test';
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {runDifficultyJob} from '../src/services/cloudDifficultyJobs.mjs';
const body = {kind:'score',questions:[{'Body Text':'synthetic'}]};
function fixture() {
  const values = new Map();
  return {getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k),values};
}
const ok = value => new Response(JSON.stringify(value));
test('polling returns the unchanged scoring result and clears only its saved ID',async()=>{
  const storage=fixture();let calls=[];const result={scores:[{index:0,scored:true}]};
  const value=await runDifficultyJob('/aws-api',body,{storage,cryptoApi:webcrypto,sleep:async()=>{},fetcher:async(url,options)=>{
    calls.push([url,options.method]);return ok(options.method==='POST'?{status:'queued'}:{status:'succeeded',result});
  }});
  assert.deepEqual(value,result);assert.equal(calls.length,2);assert.equal(calls[0][0],calls[1][0]);assert.equal(storage.values.size,0);
});
test('lost submission response survives refresh and reuses exactly the same ID',async()=>{
  const storage=fixture();let firstUrl;
  await assert.rejects(runDifficultyJob('/aws-api',body,{storage,cryptoApi:webcrypto,fetcher:async url=>{firstUrl=url;throw new Error('connection lost');}}));
  let resumedUrl;
  await runDifficultyJob('/aws-api',body,{storage,cryptoApi:webcrypto,fetcher:async url=>{resumedUrl=url;return ok({status:'succeeded',result:{scores:[]}});}});
  assert.equal(firstUrl,resumedUrl);
});
test('adding login/logging metadata reconnects to a saved pre-upgrade job',async()=>{
  const storage=fixture();let firstUrl,resumedUrl;
  await assert.rejects(runDifficultyJob('/aws-api',body,{storage,cryptoApi:webcrypto,fetcher:async url=>{firstUrl=url;throw new Error('connection lost');}}));
  await runDifficultyJob('/aws-api',{...body,loggingContext:{userId:'signed-in-author'}},{storage,cryptoApi:webcrypto,fetcher:async url=>{resumedUrl=url;return ok({status:'succeeded',result:{scores:[]}});}});
  assert.equal(firstUrl,resumedUrl);
});
test('failures retain the ID so repeated actions cannot silently rerun paid work',async()=>{
  const storage=fixture();let urls=[];
  for(let i=0;i<2;i++)await assert.rejects(runDifficultyJob('/aws-api',body,{storage,cryptoApi:webcrypto,fetcher:async url=>{
    urls.push(url);return ok({status:'failed',error:'worker interrupted'});
  }}),/worker interrupted/);
  assert.equal(urls[0],urls[1]);assert.equal(storage.values.size,1);
  assert.ok(![...storage.values.values()][0].includes('synthetic'));
});
test('API failure surfaces its actionable error',async()=>{
  await assert.rejects(runDifficultyJob('/aws-api',body,{storage:fixture(),cryptoApi:webcrypto,fetcher:async()=>new Response(JSON.stringify({error:'Deploy the jobs stack'}),{status:503})}),/Deploy the jobs stack/);
});
test('confirmed retry of a saved failed job uses a new ID; no implicit retry',async()=>{
  const storage=fixture();const urls=[];
  await assert.rejects(runDifficultyJob('/aws-api',body,{storage,cryptoApi:webcrypto,fetcher:async url=>{
    urls.push(url);return ok({status:'failed',error:'failed'});
  }}));
  const result=await runDifficultyJob('/aws-api',body,{storage,cryptoApi:webcrypto,confirmRetry:async()=>true,fetcher:async url=>{
    urls.push(url);return ok(url===urls[0]?{status:'failed',error:'failed'}:{status:'succeeded',result:{scores:[]}});
  }});
  assert.equal(urls[0],urls[1]);assert.notEqual(urls[1],urls[2]);assert.deepEqual(result,{scores:[]});
});
test('unavailable browser storage is reported before paid submission',async()=>{
  let calls=0;
  await assert.rejects(runDifficultyJob('/aws-api',body,{storage:{getItem:()=>null,setItem:()=>{throw new Error('blocked');}},cryptoApi:webcrypto,fetcher:async()=>{calls++;return ok({});}}),/Enable browser local storage/);
  assert.equal(calls,0);
});
