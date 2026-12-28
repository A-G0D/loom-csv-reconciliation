import io
import random
import unittest
from unittest.mock import patch

import catalog
import engine
import storage
from profile_csv import profile, sha
from reconcile import csv_bytes, fetch, inspect, pin
from workflow import FORMAT, artifacts, bundle, execute, materialize, record, replay, verify

FACT = b'\xef\xbb\xbfkey,units,note\r\n A ,2,"abc\r\ndef"\r\na,-3,x\r\n,4,z\r\nNA,1,n\r\n001,,y\r\n'
DIM = b'code,zone\na,East\nA,West\n,Blank\nNA,South\n1,North\n'
JOIN = dict(foreign='key', lookup='code', fold=True, unmatched='keep')
Q = dict(group='lookup.zone', op='sum', metric='units', filters=[])


def make(raws, join=JOIN, choices=None):
    refs = [dict(id=i, rev=1, sha256=sha(raw), schema=profile(raw.decode())['schema'])
            for i, raw in enumerate(raws, 1)]
    return dict(refs=refs, join=join, choices=[2] if choices is None else choices)


class Workflow(unittest.TestCase):
    def setUp(self):
        self.db = catalog.connect(':memory:')
        catalog.init(self.db)
        self.addCleanup(self.db.close)
        self.raw = [FACT, DIM]
        for raw, name in zip(self.raw, ('Sales', 'Districts')):
            catalog.add(self.db, raw.decode(), title=name)
        self.spec = make(self.raw)
        self.relation = materialize(self.raw, self.spec)
        self.recipe = dict(format=FORMAT, spec=self.spec, query=Q, budget=8192)

    def test_catalog(self):
        self.assertEqual(fetch(self.db, pin(self.db, 1, 1)), FACT)
        for bad in ('A,a\n1,2', 'a,b\n2', 'a\n"oops', 'n\n\x00', FACT.decode()):
            with self.assertRaises(ValueError):
                catalog.add(self.db, bad, dataset=1, base=1)
        self.assertEqual(self.db.execute('select count(*) from content').fetchone()[0], 2)
        catalog.add(self.db, 'key,units,new\na,oops,b', dataset=1, base=1)
        with self.assertRaises(ValueError):
            catalog.add(self.db, 'key\na', dataset=1, base=1)
        d = catalog.detail(self.db, 1)['diff']
        self.assertEqual(d['removed'], ['note'])
        self.assertEqual(d['added'], ['new'])
        self.assertIn(dict(name='units', field='type', before='integer', after='text'), d['changed'])
        self.assertEqual(catalog.search(self.db, 'new')['total'], 1)
        self.assertEqual(catalog.search(self.db, 'note')['total'], 0)

    def test_audit(self):
        audit = inspect(self.raw, JOIN)[0]
        self.assertEqual((audit['excess'], audit['missing'], audit['blankFacts']), (2, 2, 1))
        self.assertEqual(self.relation['pairs'], [(1,2),(2,2),(3,None),(4,4),(5,None)])
        self.assertEqual(len(self.relation['exceptions']), 3)
        self.assertEqual(self.relation['rows'][0], [' A ', '2', 'abc\r\ndef', 'A', 'West'])
        for choices in ([], [3], [-1], [True]):
            with self.assertRaises(ValueError):
                materialize(self.raw, dict(self.spec, choices=choices))
        held = materialize(self.raw, make(self.raw, dict(JOIN, unmatched='hold'), [0]))
        self.assertEqual(held['pairs'], [(4,4)])
        self.assertEqual(len(held['exceptions']), 8)
        exact = materialize(self.raw, make(self.raw, dict(JOIN, fold=False), []))
        self.assertEqual(exact['pairs'], [(1,None),(2,1),(3,None),(4,4),(5,None)])

    def test_sql_and_errors(self):
        res = execute(self.relation, self.recipe)
        self.assertEqual(res['data'], [[None,4],['South',1],['West',-1]])
        with patch('reference.run', return_value=[]), self.assertRaises(ValueError):
            record(self.db, self.relation, self.recipe)
        self.assertEqual(self.db.execute('select count(*) from run').fetchone()[0], 0)
        for bad in (dict(budget=-1), dict(budget=2**24), dict(query=dict(Q, metric='note')),
                    dict(query=dict(Q, filters=[['note','>','a']]))):
            with self.assertRaises(ValueError):
                execute(self.relation, dict(self.recipe, **bad))

    def test_rebuild(self):
        digest, result = record(self.db, self.relation, self.recipe)
        files = artifacts(self.relation, self.recipe, result)[1]
        catalog.add(self.db, 'a,b\n1,2', dataset=1, base=1)
        self.assertEqual(bundle(files), bundle(replay(self.db, digest)[3]))
        self.assertEqual(verify(io.BytesIO(bundle(files)), self.raw), digest)
        with self.assertRaises(ValueError):
            verify(io.BytesIO(bundle(files)), [FACT+b'\n', DIM])
        for name in ('joined.csv', 'results.csv', 'parents.csv', 'exceptions.csv', 'reference.json'):
            with self.assertRaises(ValueError):
                verify(io.BytesIO(bundle({**files, name:b'forged'})), self.raw)
        self.db.execute("UPDATE content SET raw=x'30'")
        with self.assertRaises(ValueError):
            replay(self.db, digest)

    def test_group_membership(self):
        q = dict(Q, filters=[['units', '>', '1']])
        recipe = dict(self.recipe, query=q)
        result = execute(self.relation, recipe)
        self.assertEqual(result['data'], [[None,4],['West',2]])
        self.assertEqual(result['selected'], {1:2, 3:1})
        payload = artifacts(self.relation, recipe, result)[1]
        self.assertEqual(payload['parents.csv'], csv_bytes([
            ['facts_row','lookup_row','result_row'],[1,2,2],[2,2,None],
            [3,None,1],[4,4,None],[5,None,None]]))

    def test_safe_int(self):
        raw = [b'key,units\nx,1000000000000\n'+b'x,1000000000000\n'*9999, b'code,zone\nx,A\n']
        spec = make(raw, choices=[])
        relation = materialize(raw, spec)
        self.assertEqual(execute(relation, dict(self.recipe, spec=spec))['data'], [['A',10**16]])

    def test_random_cross_block(self):
        rng = random.Random(84012)
        rows = [[rng.choice(['x','Y','z','']), rng.choice(['',str(rng.randrange(-123,271))]), str(i)]
                for i in range(8247)]
        raw = [csv_bytes([['key','units','seq'], *rows]), b'code,zone\nX,Red\ny,Blue\n']
        spec = make(raw, choices=[])
        relation = materialize(raw, spec)
        for n in range(48):
            op = ['count','sum','min','max'][n%4]
            group = rng.choice([None,'lookup.zone','units','seq','key'])
            f = rng.choice([[],[['units','null','']],[['key','!=','x']],[['seq','>=','4096']],
                            [['seq','<','0']],[['lookup.zone','present','']]])
            metric = None if op=='count' else rng.choice(['seq','units'])
            q = dict(op=op, group=group, metric=metric, filters=f)
            budget = rng.choice([0,8192,131072])
            result = execute(relation, dict(self.recipe, spec=spec, query=q, budget=budget), repeats=1)
            self.assertLessEqual(result['timing']['indexObjects'], result['storage']['reserved'])
            self.assertLessEqual(result['storage']['reserved'], budget)
            t = storage.compile_table(relation['types'], relation['rows'], q, budget)
            self.assertEqual(engine.query(t, q, 'scan')['data'], result['reference'])


if __name__ == '__main__':
    unittest.main()
