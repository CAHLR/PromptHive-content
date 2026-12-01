"""Operator-only cloud integration check. Creates only tagged synthetic records.

Uses an in-process test session for the already provisioned administrator; does
not change accounts or weaken real HTTP authentication. Browser login and save
are verified separately through the actual UI. No model calls or Sheets writes.
"""
import json
import os
from pathlib import Path
import uuid
import launch
os.environ.update(launch.configured_environment())
from abscribe_backend.course_materials_api import create_local_app
from abscribe_backend.services.course_materials_auth import account
from abscribe_backend.services.course_materials import MaterialStore
from pymongo import MongoClient
from bson import ObjectId

store=MaterialStore('/data'); actor=account(store,'gharijanto@berkeley.edu')
assert actor and actor['active'] and actor['admin']
app=create_local_app(); c=app.test_client()
assert c.get('/api/shared/health').status_code==401
with c.session_transaction() as session: session['course_materials_instructor']=actor['id']
headers={'Origin':'http://localhost:5173','X-Course-Materials-Request':'1'}
prefix='TEST-PH-STEP4-'+uuid.uuid4().hex
results=[]; created={'prefix':prefix,'documentIds':[],'recipeIds':[],'promptIds':[],'scratchpadIds':[],'feedbackIds':[]}
def call(method,path,body=None,status=200):
 r=c.open('/api/shared'+path,method=method,json=body,headers=headers)
 assert r.status_code==status,(method,path,r.status_code,r.get_data(as_text=True)[:300])
 results.append({'method':method,'path':path,'status':r.status_code})
 return r.json
call('GET','/health'); doc=call('POST','/documents',{'name':prefix,'content':'Synthetic '+prefix},201); id=doc['_id']['$oid']; created['documentIds'].append(id)
call('PUT','/documents/'+id,{'content':'Revised '+prefix,'name':prefix}); assert 'Revised' in call('GET','/documents/'+id)['content']
call('POST',f'/documents/{id}/chunks',{'chunk_data':{'frontend_id':prefix+'-chunk','versions':[]}},201)
call('POST',f'/documents/{id}/chunks/0/versions',{'version_data':{'frontend_id':prefix+'-version','text':'Original version'}},201)
call('PUT',f'/documents/{id}/chunks/0/versions',{'version_data':{'text':'Revised version'},'version_index':0})
assert call('GET',f'/documents/{id}/chunks')[0]['versions'][0]['text']=='Revised version'
for path in [f'/documents/{id}/feedback',f'/documents/{id}/chunks/{prefix}-chunk/feedback',f'/documents/{id}/versions/{prefix}-version/feedback']:
 feedback=call('POST',path,{'content':prefix+' feedback'},201); created['feedbackIds'].append(feedback['_id']['$oid']); assert call('GET',path)
call('POST','/recipes/create',{'id':prefix,'name':prefix,'prompt':'Rewrite '+prefix,'home_document_id':id}); created['recipeIds'].append(prefix)
call('POST','/recipes/update',{'recipe_id':prefix,'new_name':prefix,'new_prompt':'Updated '+prefix}); assert call('GET','/recipes/'+prefix)['prompt']=='Updated '+prefix
message={'id':prefix,'role':'user','content':'Synthetic '+prefix,'hidden':False,'disabled':False,'time_created':'2026-10-31T00:00:00.000Z','time_last_updated':'2026-10-31T00:00:00.000Z'}
prompt={'userId':'ignored-client-identity','spreadsheetId':prefix,'lessonName':None,'isTextbookLevel':True,'lessonsTested':[],'temperature':0,'model':'test','userMessages':[message]}
p=call('POST','/api/prompt-library/commit-prompt',prompt,201); created['promptIds'].append(p['id']); assert p['userId']==actor['id']
assert call('GET','/api/prompt-library/active?spreadsheetId='+prefix)[0]['userMessages'][0]['content']=='Synthetic '+prefix
call('POST','/api/prompt-library/toggle-like-prompt',{'userId':'ignored','promptId':p['id']},201)
scratch={**prompt,'scratchpadId':prefix}; call('POST','/api/prompt-library/commit-scratchpad-prompt',scratch,201); created['scratchpadIds'].append(prefix)
call('GET','/api/prompt-library/visualize-scratchpad-tree?spreadsheetId='+prefix)
# Retain tagged fixtures until backup/restore and service-restart checks complete.
created['results']=results; path=Path('/data/shared-smoke-'+prefix+'.json'); path.write_text(json.dumps(created,indent=2)); os.chmod(path,0o600)
print(json.dumps({'ok':True,'checks':len(results),'receipt':str(path),'syntheticPrefix':prefix}))
