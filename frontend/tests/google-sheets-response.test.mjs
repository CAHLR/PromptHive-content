import test from 'node:test';
import assert from 'node:assert/strict';
import {assertGoogleSheetsResponse} from '../src/services/googleSheetsResponse.js';

test('successful HTTP/2 Sheets reads work without a reason phrase', () => {
  for (const data of [['sample (1.1)'], 'Algebra practice', [['Problem Name', 'Row Type']]]) {
    assert.equal(assertGoogleSheetsResponse({status:200,statusText:'',data}, 'read Sheets'), data);
  }
});

test('all successful numeric statuses support Sheets write results', () => {
  for (const status of [200,201,204]) {
    const data = status === 204 ? undefined : {updated:true};
    assert.equal(assertGoogleSheetsResponse({status,statusText:'',data}, 'write Sheets'), data);
  }
});

test('a reason phrase cannot turn an unsuccessful status into success', () => {
  for (const status of [undefined,0,199,400,403,500]) {
    assert.throws(() => assertGoogleSheetsResponse({status,statusText:'OK',data:[]}, 'read Sheets'), /HTTP/);
  }
});

test('Google errors in an HTTP 200 response remain visible', () => {
  assert.throws(() => assertGoogleSheetsResponse({status:200,statusText:'',data:{error:'Spreadsheet access denied'}}, 'read Sheets'), /Spreadsheet access denied/);
});
