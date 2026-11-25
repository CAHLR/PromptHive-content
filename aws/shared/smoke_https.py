"""Operator HTTPS smoke test; no model calls, publication or existing-record edits."""
import hashlib,json,os,time,uuid
from pathlib import Path
import requests
import launch
os.environ.update(launch.configured_environment())
from abscribe_backend.services.course_materials import MaterialStore
from abscribe_backend.services.course_materials_auth import account,issue_token
from abscribe_backend.services import event_logger
store=MaterialStore('/data');actor=account(store,os.environ.get('PROMPTHIVE_TEST_ADMIN_EMAIL','gharijanto@berkeley.edu'))
assert actor and actor['active'] and actor['admin']
prefix='TEST-PH-CONTENT-'+uuid.uuid4().hex
base='https://d314a7f4agzoc4.cloudfront.net';origin='https://cahlr.github.io'
token=issue_token(store,actor['id']); token_hash=hashlib.sha256(token.encode()).hexdigest()
with store.connect() as db:db.execute('UPDATE instructor_tokens SET expires_at=? WHERE token_hash=?',(time.time()+900,token_hash))
headers={'Origin':origin,'X-Course-Materials-Request':'1','Authorization':'Bearer '+token}
results=[];doc_id=None;prompt_id=None;scratch_created=False;passed=False
config_paths=['/data/pipeline/documents/manifest.json','/data/pipeline/coursePlans.json']
before={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in config_paths}
def call(method,path,body=None,status=200,authenticated=True):
 r=requests.request(method,base+path,json=body,headers=headers if authenticated else {'Origin':origin},timeout=80)
 assert r.status_code==status,(method,path,r.status_code)
 assert r.headers.get('Access-Control-Allow-Origin')==origin,('CORS',path)
 results.append({'method':method,'path':path.split('?')[0],'status':r.status_code})
 return r.json() if r.content else None
try:
 call('GET','/api/shared/documents',status=401,authenticated=False)
 session=call('GET','/api/course-materials/session');assert session['authenticated']
 assert call('GET','/aws-api/health')['status']=='ok'
 health=call('GET','/api/shared/health');assert health['promptStorage']=='firestore' and health['promptLibraryConfigured']
 event_logger.init()
 from google.cloud.firestore_v1.base_query import FieldFilter
 from urllib.parse import urlencode
 existing = event_logger.get_client().collection('PromptHive').document(event_logger.get_env()).collection('prompt_hints').where(filter=FieldFilter('status','==','active')).stream(timeout=10)
 for snapshot in existing:
  data=snapshot.to_dict();query={'spreadsheetId':data['spreadsheetId']}
  if data.get('lessonName'):query['lessonName']=data['lessonName']
  assert snapshot.id in {row['id'] for row in call('GET','/api/shared/api/prompt-library/active?'+urlencode(query))}
  assert call('GET','/api/shared/api/prompt-library/trace-prompt-origin?'+urlencode({'promptId':snapshot.id}))

 assert call('GET','/api/course-materials/catalog')['courses']
 materials=call('GET','/api/course-materials/materials')['materials'];assert len(materials)>=155
 reviewable=next((m for m in materials if m.get('reviewAvailable')),None)
 if reviewable:call('GET','/api/course-materials/materials/'+reviewable['id']+'/review')
 tabs=call('GET','/aws-api/api/google-sheets/titles?spreadsheetId=1LYfot2hej2Rtm-J1f8DxUz4K9tJtO-z4KbxcwnBGeB8')
 assert not isinstance(tabs,dict) or 'error' not in tabs,'Approved test spreadsheet read failed'
 doc=call('POST','/api/shared/documents',{'name':prefix,'content':'Synthetic HTTPS persistence test.'},201);doc_id=doc['_id']['$oid']
 call('PUT','/api/shared/documents/'+doc_id,{'content':'Revised synthetic content.'})
 assert call('GET','/api/shared/documents/'+doc_id)['content']=='Revised synthetic content.'
 message={'id':prefix,'role':'user','content':'Synthetic prompt persistence '+prefix,'hidden':False,'disabled':False,'time_created':'2026-11-24T00:00:00.000Z','time_last_updated':'2026-11-24T00:00:00.000Z'}
 payload={'userId':'ignored-client-identity','spreadsheetId':prefix,'lessonName':None,'isTextbookLevel':True,'lessonsTested':[],'temperature':0,'model':'test','userMessages':[message]}
 result=call('POST','/api/shared/api/prompt-library/commit-prompt',payload,201);prompt_id=result['id'];assert result['userId']==actor['id']
 saved=call('GET','/api/shared/api/prompt-library/active?spreadsheetId='+prefix);assert len(saved)==1 and saved[0]['id']==prompt_id
 scratch={**payload,'scratchpadId':prefix};call('POST','/api/shared/api/prompt-library/commit-scratchpad-prompt',scratch,201);scratch_created=True
 assert call('GET','/api/shared/api/prompt-library/visualize-scratchpad-tree?spreadsheetId='+prefix)
 bad=requests.get(base+'/api/course-materials/materials',headers={**headers,'Origin':'https://not-an-author.example'},timeout=20)
 assert bad.status_code==200 and not bad.headers.get('Access-Control-Allow-Origin')
 bad=requests.post(base+'/api/course-materials/materials/nonexistent-test-only/cancel',headers={**headers,'Origin':'https://not-an-author.example'},timeout=20)
 assert bad.status_code==403 and not bad.headers.get('Access-Control-Allow-Origin')
 results.append({'check':'untrusted_origin_write_rejected','status':403})
 passed=True
finally:
 try:
  if doc_id:
   call('DELETE','/api/shared/documents/'+doc_id)
   call('GET','/api/shared/documents/'+doc_id,status=404)
  event_logger.init();client=event_logger.get_client();assert client is not None
  for collection,key in [('promptHints',prompt_id),('scratchpadPromptHints',prefix if scratch_created else None)]:
   if not key:continue
   ref=client.collection('PromptHive').document(event_logger.get_env()).collection(collection).document(key)
   snap=ref.get(timeout=10)
   if snap.exists:
    value=snap.to_dict();assert value.get('spreadsheetId')==prefix and value.get('userId')==actor['id']
    ref.delete(timeout=10);assert not ref.get(timeout=10).exists
 finally:
  with store.connect() as db:db.execute('DELETE FROM instructor_tokens WHERE token_hash=?',(token_hash,))
 assert before=={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in config_paths}
 receipt={'passed':passed,'checks':results,'syntheticPrefix':prefix,'cleanupVerified':True,'configurationUnchanged':True,'modelCalls':0,'browserLoginTested':False}
 path=Path('/data')/(prefix+'.receipt.json');path.write_text(json.dumps(receipt,indent=2));os.chmod(path,0o600)
 print(json.dumps({'passed':passed,'checks':len(results),'cleanupVerified':True,'configurationUnchanged':True,'receipt':str(path)}))
