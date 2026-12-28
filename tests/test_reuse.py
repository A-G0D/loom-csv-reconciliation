import io
import json
import unittest
from unittest.mock import patch

import catalog
import profile_csv
from reconcile import canonical
from service import Workbench
from tests.test_loom import DIM, FACT, JOIN, Q, make
import workflow


class ProfileReuse(unittest.TestCase):
    def setUp(self):
        profile_csv._profiles.clear()
        self.addCleanup(profile_csv._profiles.clear)

    def test_keys_snapshot_and_eviction(self):
        with patch.object(profile_csv, '_scan', wraps=profile_csv._scan) as scan:
            first = profile_csv.profile(FACT.decode())
            first['columns'][0]['name'] = 'changed'
            self.assertEqual(profile_csv.profile(FACT.decode())['columns'][0]['name'], 'key')
            self.assertEqual(scan.call_count, 1)
            profile_csv.profile(FACT.decode('utf-8-sig'))
            profile_csv.profile(FACT.decode().replace('\r\n', '\n'))
            self.assertEqual(scan.call_count, 3)
            self.assertEqual(len(profile_csv._profiles), 2)
            self.assertNotIn(profile_csv.sha(FACT), profile_csv._profiles)
            for _ in range(2):
                with self.assertRaises(ValueError):
                    profile_csv.profile('name,name\ninvalid,row')
            self.assertEqual(scan.call_count, 5)

    def test_single_scan_per_pin_and_damage_detection(self):
        db = catalog.connect(':memory:')
        self.addCleanup(db.close)
        app = Workbench(db)
        with patch.object(profile_csv, '_scan', wraps=profile_csv._scan) as scan:
            refs = []
            for name, raw in zip(('f','d'), [FACT, DIM]):
                version = app.api('/import', dict(title=name, csv=raw.decode()))
                refs.append(app.api('/version', version)['ref'])
            spec = dict(refs=refs, join=JOIN, choices=[2])
            app.api('/audit', dict(refs=refs, join=JOIN))
            app.api('/join', dict(spec=spec))
            res = app.api('/query', dict(spec=spec, query=Q, budget=8192))
            timing = res['result']['timing']
            self.assertGreater(timing['baseObjects'], res['result']['storage']['payload'])
            self.assertLessEqual(timing['indexObjects'], 8192)
            app.api('/export', dict(digest=res['digest']))
            self.assertEqual(scan.call_count, 2)
            db.execute('UPDATE content SET raw=? WHERE digest=?', (FACT+b'\n', refs[0]['sha256']))
            with self.assertRaisesRegex(ValueError, 'damaged'):
                app.api('/export', dict(digest=res['digest']))

    def test_prior_receipt(self):
        # Digest from the previous release's Chromium upload/verify test.
        raws = [FACT, DIM]
        spec = make(raws)
        for i, ref in enumerate(spec['refs'], 3):
            ref['id'] = i
        recipe = dict(format=workflow.FORMAT, spec=spec, query=Q, budget=0)
        prev = '25695b8d19507b52886bfcdc58566b755f02ab2e89fcfe0dccfe04e99b8e145b'
        rel = workflow.materialize(raws, spec)
        res = workflow.execute(rel, recipe)
        files = workflow.reproduce(rel, recipe, res, prev)
        self.assertEqual(workflow.verify(io.BytesIO(workflow.bundle(files)), raws), prev)
        manifest = json.loads(files['manifest.json'])
        manifest['code']['engine.py'] = '0'*64
        files['manifest.json'] = canonical(manifest)
        with self.assertRaises(ValueError):
            workflow.verify(io.BytesIO(workflow.bundle(files)), raws)


if __name__ == '__main__':
    unittest.main()
