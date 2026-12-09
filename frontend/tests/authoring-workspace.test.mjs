import test from 'node:test';
import assert from 'node:assert/strict';
import {canRestoreAuthoringWorkspace} from '../src/services/authoringWorkspace.js';
const saved = () => ({sheetId:'sheet-a',workspace:{sheetTitles:['Reading','Algebra'],selectedSheetTitleIndexes:[1],colHeaders:['Problem Name','Row Type'],selectedSheetData:[['test_b1_e1','step']],generatedScoredQuestionsAll:[{'Title':'Logging verification — December 8'}]}});
test('a completed generated workspace survives metadata refresh on reopening',()=>{
 const state=JSON.parse(JSON.stringify(saved()));
 assert.equal(canRestoreAuthoringWorkspace(state,'sheet-a',['Reading','Algebra']),true);
 assert.equal(state.workspace.generatedScoredQuestionsAll[0].Title,'Logging verification — December 8');
});
test('another spreadsheet or changed lesson positions requires live reload',()=>{
 assert.equal(canRestoreAuthoringWorkspace(saved(),'sheet-b',['Reading','Algebra']),false);
 assert.equal(canRestoreAuthoringWorkspace(saved(),'sheet-a',['Algebra','Reading']),false);
 assert.equal(canRestoreAuthoringWorkspace(saved(),'sheet-a',['Reading']),false);
});
test('empty and invalid cached workspaces never suppress lesson loading',()=>{
 for(const patch of [{selectedSheetData:null},{selectedSheetData:[]},{colHeaders:[]},{selectedSheetTitleIndexes:[]},{selectedSheetTitleIndexes:[-1]},{selectedSheetTitleIndexes:['1']}]){
  const value=saved();Object.assign(value.workspace,patch);
  assert.equal(canRestoreAuthoringWorkspace(value,'sheet-a',['Reading','Algebra']),false);
 }
 assert.equal(canRestoreAuthoringWorkspace(null,'sheet-a',[]),false);
});
