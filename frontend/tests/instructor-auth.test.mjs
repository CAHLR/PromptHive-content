import test from 'node:test';
import assert from 'node:assert/strict';
import {authHeaders, rememberSession, authenticatedFetch} from '../src/services/instructorAuth.mjs';

test('one short-lived token is shared by requests and cleared on signout/401', async () => {
  const oldStorage=globalThis.sessionStorage, oldFetch=globalThis.fetch;
  const values=new Map();
  globalThis.sessionStorage={getItem:key=>values.get(key),setItem:(key,value)=>values.set(key,value),removeItem:key=>values.delete(key)};
  try {
    const token='t'.repeat(43);
    rememberSession({accessToken:token,authenticated:true});
    assert.equal(authHeaders().Authorization,'Bearer '+token);
    assert.equal(authHeaders()['X-Course-Materials-Request'],'1');
    globalThis.fetch=async (url,options)=>{
      assert.equal(options.headers.Authorization,'Bearer '+token);
      assert.equal(options.credentials,'include'); return {status:401};
    };
    await authenticatedFetch('/api/shared/documents');
    assert.equal(authHeaders().Authorization,undefined);
    rememberSession({accessToken:token}); rememberSession({authenticated:false});
    assert.equal(values.size,0);
  } finally {globalThis.sessionStorage=oldStorage;globalThis.fetch=oldFetch;}
});


test('expired cloud login emits the shared instructor-sign-in event', () => {
  const previous = globalThis.window;
  const target = new EventTarget();
  globalThis.window = target;
  let events = 0;
  target.addEventListener('prompthive:instructor-sign-in-required', () => events++);
  try { rememberSession({authenticated:false}); assert.equal(events,1); }
  finally { globalThis.window = previous; }
});
