import test from 'node:test';
import assert from 'node:assert/strict';
import {isSharedApiPath,isShortApiPath,apiTargetFor} from '../src/services/apiTargets.js';

test('shared workflow paths route to the EC2 API without capturing cloud generation or jobs',()=>{
 for(const path of ['/documents','/documents?query=one','/documents/abc/chunks/0/versions','/documents/abc/feedback','/recipes/','/recipes/create','/api/prompt-library/commit-prompt']) assert.equal(isSharedApiPath(path),true,path);
 for(const path of ['/documents-elsewhere','/chatGPT/chat','/api/google-sheets/data','/jobs/one','/api/course-materials/catalog','https://other.example/documents']) assert.equal(isSharedApiPath(path),false,path);
 assert.equal(isShortApiPath('/chatGPT/chat'),true);
});

test('AWS-only routing refuses missing targets and legacy paths rather than contacting campus',()=>{
 const config={legacyBase:'https://campus.invalid',shortBase:'/aws-api',sharedBase:'/api/shared',cloudOnly:true};
 assert.equal(apiTargetFor('/documents',config),'/api/shared');
 assert.equal(apiTargetFor('/chatGPT/chat',config),'/aws-api');
 assert.throws(()=>apiTargetFor('/login',config),/disabled/);
 assert.throws(()=>apiTargetFor('/documents',{...config,sharedBase:''}),/not configured/);
 assert.throws(()=>apiTargetFor('/chatGPT/chat',{...config,shortBase:''}),/not configured/);
 assert.equal(apiTargetFor('/documents',{...config,sharedBase:'',cloudOnly:false}),config.legacyBase);
});
