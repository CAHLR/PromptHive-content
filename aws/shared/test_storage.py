import importlib.util
from pathlib import Path
import tempfile
import os
import uuid
from pymongo import MongoClient
import unittest
import mongomock
from bson import ObjectId
from datetime import datetime
spec=importlib.util.spec_from_file_location('storage',Path(__file__).with_name('storage.py')); storage=importlib.util.module_from_spec(spec); spec.loader.exec_module(storage)
class StorageTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.path=Path(self.tmp.name)/'backup'; self.c=MongoClient('mongodb://127.0.0.1:27018') if os.environ.get('PROMPTHIVE_TEST_MONGO_URI') else mongomock.MongoClient(); self.db=self.c['ph_test_'+uuid.uuid4().hex]; self.addCleanup(self.c.close)
  self.db.documents.insert_one({'_id':ObjectId(),'content':'keep','when':datetime(2026,10,31),'versions':[{'text':'old'}]})
  self.target=self.c['ph_test_'+uuid.uuid4().hex]; self.addCleanup(lambda:self.c.drop_database(self.target.name)); self.addCleanup(lambda:self.c.drop_database(self.db.name)); self.db.recipes.create_index('frontend_id',unique=True); self.db.recipes.insert_one({'frontend_id':'one'})
 def test_bson_indexes_and_ids_roundtrip(self):
  # mongomock lacks list_collections; the Mongo contents and index operations are real-shaped.
  class DB:
   name='source'
   def __getitem__(_,key): return self.db[key]
   def list_collections(_): return [{'name':x,'type':'collection','options':{}} for x in self.db.list_collection_names()]
  report=storage.export_database(DB(),self.path,quiesced=True)
  storage.restore_database(self.target,self.path)
  self.assertTrue(storage.verify_database(self.target,self.path)); self.assertEqual(self.db.documents.find_one(),self.target.documents.find_one())
  self.assertEqual((self.path/'documents.bson').stat().st_mode&0o777,0o600)
  with self.assertRaises(ValueError): storage.restore_database(self.target,self.path)
 def test_requires_quiescence_and_refuses_corrupt_backup_before_writes(self):
  with self.assertRaises(ValueError): storage.export_database(self.db,self.path)
  (self.path).mkdir(); (self.path/'manifest.json').write_text('{"version":1,"collections":{"documents":{"sha256":"bad","count":1}}}')
  (self.path/'documents.bson').write_bytes(b'corrupted')
  with self.assertRaises(ValueError): storage.restore_database(self.target,self.path)
  self.assertEqual(self.target.list_collection_names(),[])
if __name__=='__main__': unittest.main()
