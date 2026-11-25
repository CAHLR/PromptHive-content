import test from 'node:test';
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {build} from 'esbuild';

const compiled = await build({
  entryPoints:[new URL('../src/services/difficultyService.js',import.meta.url).pathname],
  bundle:true,write:false,format:'esm',loader:{'.jsx':'jsx'},
  define:{'import.meta.env':JSON.stringify({VITE_PROMPTHIVE_JOBS_API_BASE_URL:'/aws-api',VITE_REACT_APP_API_BASE_URL:'https://legacy.invalid'})},
});
const service = await import('data:text/javascript;base64,'+Buffer.from(compiled.outputFiles[0].text).toString('base64'));

test('authoring difficulty entry points use AWS jobs and preserve results/progress',async t=>{
  const values=new Map();
  const calls=[];
  const result={scores:[{index:0,scored:true,difficultyLogit:0.5}],questions:[{'Body Text':'synthetic'}],calibrationStatus:'calibrated'};
  const originals=Object.getOwnPropertyDescriptors(globalThis);
  Object.defineProperty(globalThis,'crypto',{configurable:true,value:webcrypto});
  Object.defineProperty(globalThis,'localStorage',{configurable:true,value:{getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)}});
  globalThis.fetch=async(url,options)=>{
    calls.push({url,method:options.method,body:options.body?JSON.parse(options.body):null});
    return new Response(JSON.stringify({status:'succeeded',result}));
  };
  t.after(()=>{for(const k of ['fetch','crypto','localStorage']){if(originals[k])Object.defineProperty(globalThis,k,originals[k]);else delete globalThis[k]}});
  const questions=[{'Body Text':'synthetic'}];
  const progress=[];
  assert.deepEqual(await service.scoreExistingQuestions(questions,{nRespondents:20,onProgress:p=>progress.push(p)}),result);
  assert.deepEqual(await service.calibrateGeneratedQuestions(questions,{nRespondents:20},{generationRunId:'run-main',userPromptHash:'hash-main',loggingContext:{scratchpadId:'pad-cloud'}}),result);
  assert.deepEqual(await service.calibrateGeneratedQuestionsJson(questions,{nRespondents:20},{generationRunId:'run-json',userPromptHash:'hash-json',loggingContext:{scratchpadId:'pad-json'}}),result);
  assert.equal(calls.length,3);
  assert.deepEqual(calls.map(c=>c.body.kind),['score','calibrate','calibrate']);
  for(const call of calls){assert.match(call.url,/^\/aws-api\/api\/jobs\/difficulty\/[0-9a-f]{32}$/);assert.equal(call.method,'POST');assert.deepEqual(call.body.questions,questions)}
  assert.equal(calls[0].body.nRespondents,20);
  assert.equal(calls[1].body.difficultyFilter.nRespondents,20);
  assert.equal(calls[1].body.loggingContext.generationRunId,'run-main');
  assert.equal(calls[1].body.loggingContext.userPromptHash,'hash-main');
  assert.equal(calls[1].body.loggingContext.scratchpadId,'pad-cloud');
  assert.equal(calls[2].body.loggingContext.generationRunId,'run-json');
  assert.equal(calls[2].body.loggingContext.userPromptHash,'hash-json');
  assert.equal(progress[0].phase,'queued');
  assert.equal(values.size,0);
});
