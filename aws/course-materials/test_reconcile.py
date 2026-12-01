import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('reconcile', Path(__file__).with_name('reconcile.py'))
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(); self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name); self.active = self.root/'pipeline'
        state = self.active/'publication-state'; state.mkdir(parents=True)
        docs = self.active/'documents'; (docs/'compiled').mkdir(parents=True); (docs/'raw').mkdir()
        self.target = {'bucket':'existing', 'region':'us-west-1', 'prefix':'documents'}
        self.manifest = b'{"existing":{"title":"Runtime title"}}'
        self.plans = b'[{"courseName":"Keep course","lessons":[{"id":"a","chat_documents":["existing"]}]}]'
        (docs/'manifest.json').write_text('{"existing":{"title":"Unpublished local title"}}')
        (self.active/'coursePlans.json').write_bytes(self.plans)
        (docs/'compiled/existing.json').write_bytes(b'UNPUBLISHED LOCAL COMPILED OUTPUT')
        (docs/'raw/existing.pdf').write_bytes(b'ORIGINAL PDF')
        (state/'baseline.json').write_text(json.dumps({'target':self.target,'manifest':json.loads(self.manifest),'plans':json.loads(self.plans)}))
        (state/'runtime.json').write_text(json.dumps({'managed':{},'keep':'ledger evidence'}))
        self.expected = module.hashes(self.active)

    def run_reconcile(self, **kwargs):
        return module.reconcile(self.root,'preserved-cli-test',self.manifest,self.plans,self.target,self.expected,**kwargs)

    def test_preserves_every_draft_and_keeps_unpublished_outputs_out_of_publisher(self):
        result=self.run_reconcile();archive=self.root/'preserved-cli-test'
        self.assertEqual(result['phase'],'complete')
        self.assertEqual((archive/'documents/compiled/existing.json').read_bytes(),b'UNPUBLISHED LOCAL COMPILED OUTPUT')
        self.assertEqual((archive/'documents/raw/existing.pdf').read_bytes(),b'ORIGINAL PDF')
        self.assertEqual(module.hashes(archive),self.expected)
        self.assertEqual((self.active/'documents/manifest.json').read_bytes(),self.manifest)
        self.assertFalse((self.active/'documents/compiled').exists())
        self.assertEqual(json.loads((self.active/'publication-state/runtime.json').read_text())['keep'],'ledger evidence')
        self.assertEqual(self.run_reconcile()['phase'],'complete')

    def test_interruption_between_renames_is_recoverable_without_discarding_drafts(self):
        def interrupted(): raise RuntimeError('TEST interruption')
        with self.assertRaisesRegex(RuntimeError,'interruption'): self.run_reconcile(after_archive=interrupted)
        self.assertTrue((self.root/'preserved-cli-test').exists());self.assertFalse(self.active.exists())
        self.assertEqual(self.run_reconcile()['phase'],'complete')

    def test_unreviewed_changes_or_newer_runtime_fail_before_moving_files(self):
        self.manifest=b'{"new-runtime":{}}'
        with self.assertRaisesRegex(ValueError,'Runtime changed'):self.run_reconcile()
        self.assertTrue(self.active.exists());self.assertFalse((self.root/'preserved-cli-test').exists())

    def test_pending_journals_are_never_discarded(self):
        path=self.active/'publication-state/cli-publication.json';path.write_text('{"phase":"activating"}')
        with self.assertRaisesRegex(ValueError,'Unresolved'):self.run_reconcile()
        self.assertEqual(path.read_text(),'{"phase":"activating"}')

    def test_existing_archive_or_edited_prepared_configuration_is_not_overwritten(self):
        (self.root/'preserved-cli-test').mkdir()
        with self.assertRaisesRegex(ValueError,'already exists'):self.run_reconcile()


if __name__ == '__main__':unittest.main()
