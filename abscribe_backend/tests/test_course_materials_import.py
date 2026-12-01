import io
import json
from pathlib import Path
import pytest
from abscribe_backend.services.course_materials import MaterialStore
from abscribe_backend.services.course_materials_import import import_one, runtime_check, bindings, safe_file
from abscribe_backend import course_materials_api as api


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    root=tmp_path/'pipeline'; docs=root/'documents'; (docs/'raw').mkdir(parents=True); (docs/'compiled').mkdir()
    (docs/'raw/legacy.pdf').write_bytes(b'%PDF-1.4\nTEST ONLY\n%%EOF')
    compiled={'document_id':'legacy-doc','sections':[{'section_id':'s','title':'TEST section','notes':[{'text':'TEST reference content'}]}]}
    (docs/'compiled/legacy.json').write_text(json.dumps(compiled))
    entry={'source':'raw/legacy.pdf','compiled':'compiled/legacy.json','title':'Existing title','course':'legacy-code','document_type':'textbook','visibility':'student'}
    plans=[{'courseName':'Existing course','lessons':[{'id':'a','chat_documents':['other','legacy-doc']},{'id':'a','chat_documents':['legacy-doc']}]}]
    (docs/'manifest.json').write_text(json.dumps({'legacy-doc':entry}));(root/'coursePlans.json').write_text(json.dumps(plans))
    monkeypatch.setenv('COURSE_MATERIALS_PIPELINE_DATA_DIR',str(root));monkeypatch.setenv('COURSE_MATERIALS_LOCAL_DEV','1');monkeypatch.setenv('COURSE_MATERIALS_DATA_DIR',str(tmp_path/'store'))
    from abscribe_backend.services.course_materials import source_snapshot
    return MaterialStore(tmp_path/'store'),root,source_snapshot(),entry


def execute(f,apply=True):
    store,root,snapshot,entry=f
    return import_one(store,root,snapshot,'legacy-doc',entry,{'ok':True,'schemaOk':True,'errors':[],'warnings':[]},'teacher',{'status':'reference_found','compiledMatchesLocal':False,'boundLessonCount':1},apply)


def test_import_preserves_ids_metadata_duplicate_bindings_and_shared_files(fixture):
    store,root,snapshot,entry=fixture
    paths=[root/'documents/manifest.json',root/'coursePlans.json',root/'documents/raw/legacy.pdf',root/'documents/compiled/legacy.json']
    before={p:p.read_bytes() for p in paths}
    record=execute(fixture)
    assert record['documentId']=='legacy-doc' and record['title']=='Existing title'
    assert record['courseName']=='Existing course' and record['lessonIds']==['a']
    assert record['status']=='imported' and record['approval'] is None and 'publication' not in record
    assert record['importSource']['manifestEntry']==entry
    assert all(p.read_bytes()==before[p] for p in paths)
    client=api.create_local_app().test_client()
    assert client.get(f"/api/course-materials/materials/{record['id']}/review").status_code==200
    response=client.get('/api/course-materials/materials').json['materials'][0]
    assert response['actions']['review'] and not response['actions']['publish']
    for route in ('process','publish','approval','retry'):
        assert client.post(f"/api/course-materials/materials/{record['id']}/{route}",json={}).status_code==409


def test_dry_run_and_repeated_import_do_not_duplicate_or_resurrect(fixture):
    store,*_=fixture
    execute(fixture,False);assert store.list()==[]
    record=execute(fixture);store.change(record['id'],('imported',),{'deletedAt':123})
    again=execute(fixture);assert len(store.list())==1 and again['deletedAt']==123


def test_unassigned_metadata_not_guessed_and_multiple_courses_not_guessed(fixture):
    store,root,snapshot,entry=fixture
    snapshot['plans']=[]
    record=execute(fixture,False)
    assert record['courseName']=='legacy-code' and record['courseId']=='' and record['lessonIds']==[]
    snapshot['plans']=[{'courseName':name,'lessons':[{'id':'a','chat_documents':['legacy-doc']}]} for name in ('one','two')]
    with pytest.raises(ValueError,match='Multiple-course'):execute(fixture)


def test_missing_metadata_or_unsafe_paths_fail_without_records(fixture):
    store,root,snapshot,entry=fixture
    entry.pop('visibility')
    with pytest.raises(ValueError,match='metadata required'):execute(fixture)
    assert not store.list()
    with pytest.raises(ValueError):safe_file(root,'../outside')


@pytest.mark.parametrize('identity,expected',[('legacy-doc','reference_found'),('wrong','verification_failed')])
def test_runtime_verification_uses_gets_and_never_implies_asset_or_publication_verification(identity,expected):
    class Cloud:
        def get_object(self,**kwargs):
            assert kwargs=={'Bucket':'existing-bucket','Key':'documents/compiled/legacy.json'}
            return {'Body':io.BytesIO(json.dumps({'document_id':identity,'sections':[]}).encode())}
    entry={'compiled':'compiled/legacy.json'}
    result=runtime_check(Cloud(),'existing-bucket','documents',{'legacy-doc':entry},[],'legacy-doc','different',entry)
    assert result['status']==expected
    assert result['assetsVerified'] is False and result['compiledMatchesLocal'] is False
    assert 'publishedAt' not in result
