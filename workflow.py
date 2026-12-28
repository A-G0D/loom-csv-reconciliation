"""One immutable input pair, one audited relation, one reproducible query."""
import csv
import io
import json
from contextlib import closing
from pathlib import Path
from statistics import median
from time import perf_counter_ns
import sys
import zipfile

import catalog
import engine
import reference
import storage
from profile_csv import require, sha
from reconcile import canonical, csv_bytes, fetch, reconcile

ROOT = Path(__file__).resolve().parent
FORMAT = 'loom/1'


def sample():
    with (ROOT/'data/bikes.csv').open(newline='', encoding='utf8') as f:
        rows = list(csv.DictReader(f))
    facts = [['date', 'hour', 'weather', 'rides', 'casual', 'registered']]
    days = {}
    for r in rows:
        facts.append([r[k] for k in facts[0]])
        days[r['date']] = [r[k] for k in ('date', 'year', 'month', 'weekday', 'day type')]
    return [csv_bytes(facts), csv_bytes([['date', 'year', 'month', 'weekday', 'day type'], *days.values()])]


def seed(db):
    if not db.execute('SELECT 1 FROM dataset').fetchone():
        for title, raw in zip(('Hourly rentals', 'Calendar'), sample()):
            catalog.add(db, raw.decode(), title=title, source='UCI · Washington DC')


def verify_sources(raws, refs):
    require(len(refs) == len(raws) == 2, 'Select two versions.')
    for raw, ref in zip(raws, refs):
        require(sha(raw) == ref['sha256'], 'Input fingerprint mismatch.')


def materialize(raws, spec):
    require(set(spec) == {'refs', 'join', 'choices'}, 'Invalid spec.')
    verify_sources(raws, spec['refs'])
    relation = reconcile(raws, spec['join'], spec['choices'])
    for p, ref in zip(relation['profiles'], spec['refs']):
        require(p['schema'] == ref['schema'], 'Schema fingerprint mismatch.')
    return relation


def validate(types, query):
    engine.validate(storage.Table(types, [], 0), query)
    require(len(query.get('filters', [])) <= 1, 'Use one predicate.')


def sqlite_copy(relation):
    return reference.connect(io.StringIO(relation['csv'].decode(), newline=''), relation['types'])


def measure(fn):
    start = perf_counter_ns()
    value = fn()
    return value, (perf_counter_ns() - start)/1e6


def membership(db, types, q, groups, expected):
    """Map each selected joined row to its one-based aggregate result row."""
    names = {name: f'c{i}' for i, name in enumerate(types)}
    field = names[q['group']] if q.get('group') else 'NULL'
    sql = f'SELECT rowid, {field} FROM t'
    args = []
    for column, test, value in q.get('filters', []):
        expr = {'null': 'IS NULL', 'present': 'IS NOT NULL'}.get(test)
        if expr is None:
            # All identifiers and operators have passed engine.validate.
            expr = test + ' ?'
            args.append(value)
        sql += f' WHERE {names[column]} {expr}'
    indexes = {k: i for i, (k, _) in enumerate(groups, 1)}
    selected = dict(db.execute(sql + ' ORDER BY rowid', args))
    require(len(selected) == expected and set(selected.values()) <= indexes.keys(),
            'Selected rows failed SQL verification.')
    return {row: indexes[group] for row, group in selected.items()}


def base_bytes(table):
    """Unique reachable projection bytes excluding optional masks and planes.

    NumPy arrays created by compact() own their buffers. sys.getsizeof includes
    those bytes. Shared strings and small integers count once within this view.
    This is an estimate of reachable memory, not additional process allocation.
    """
    seen = set()

    def visit(obj):
        if id(obj) in seen:
            return 0
        seen.add(id(obj))
        size = sys.getsizeof(obj)
        if isinstance(obj, dict):
            size += sum(visit(k) + visit(v) for k, v in obj.items())
        elif isinstance(obj, list):
            size += sum(visit(v) for v in obj)
        elif isinstance(obj, (storage.Table, storage.Column)):
            size += sum(visit(getattr(obj, attr)) for attr in obj.__slots__
                        if attr not in ('masks', 'planes'))
        return size
    return visit(table)


def execute(relation, recipe, repeats=5):
    require(set(recipe) == {'format', 'spec', 'query', 'budget'} and recipe['format'] == FORMAT,
            'Unknown recipe format.')
    q, types = recipe['query'], relation['types']
    validate(types, q)
    table, build = measure(lambda: storage.compile_table(types, relation['rows'], q, recipe['budget']))
    actual = engine.query(table, q)
    plan = actual['plan']
    plan.pop('ms')
    db, load = measure(lambda: sqlite_copy(relation))
    with closing(db):
        baseline = reference.run(db, types, q)
        require(actual['data'] == baseline, 'SQLite aggregate mismatch. Export blocked.')
        cpu, sql = [], []
        for i in range(repeats):
            def compressed():
                value, ms = measure(lambda: engine.query(table, q))
                require(value['data'] == baseline, 'Unstable compressed result.')
                cpu.append(ms)

            def native():
                value, ms = measure(lambda: reference.run(db, types, q))
                require(value == baseline, 'Unstable reference.')
                sql.append(ms)

            for run in ((compressed, native) if i % 2 else (native, compressed)):
                run()
        selected = membership(db, types, q, baseline, plan['matched'])
    stats = table.describe()
    footprint = sum(storage.index_footprint(c) for b in table.blocks for c in b.values())
    timings = dict(build=build, load=load, compressed=median(cpu), sqlite=median(sql),
                   repeats=repeats, indexObjects=footprint, baseObjects=base_bytes(table))
    return dict(plan=plan, data=actual['data'], reference=baseline, storage=stats, timing=timings, selected=selected)


def artifacts(relation, recipe, result):
    q = recipe['query']
    parents = [['facts_row', 'lookup_row', 'result_row']]
    parents.extend([a, b, result['selected'].get(i)]
                   for i, (a, b) in enumerate(relation['pairs'], 1))
    payload = {
        'joined.csv': relation['csv'],
        'parents.csv': csv_bytes(parents),
        'exceptions.csv': csv_bytes([['source', 'row', 'reason'], *relation['exceptions']]),
        'results.csv': csv_bytes([[q.get('group') or 'group', q['op']], *result['data']]),
        'reference.json': canonical(result['reference']),
        'NOTICE.md': (ROOT/'data/README.md').read_bytes(),
    }
    components = ('catalog', 'profile_csv', 'reconcile', 'storage', 'engine', 'reference', 'workflow')
    code = {name+'.py': sha((ROOT/(name+'.py')).read_bytes()) for name in components}
    manifest = dict(code=code, recipe=recipe, audit=relation['audit'], inputs=relation['profiles'],
                    types=relation['types'], storage=result['storage'], plan=result['plan'],
                    hashes={k: sha(v) for k, v in payload.items()})
    payload['manifest.json'] = canonical(manifest)
    return sha(payload['manifest.json']), payload


def bundle(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for name, raw in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


def record(db, relation, recipe):
    result = execute(relation, recipe)
    digest, _ = artifacts(relation, recipe, result)
    with db:
        db.execute('INSERT OR IGNORE INTO run VALUES (?,?)', (digest, canonical(recipe).decode()))
    return digest, result


# The original release binds seven source hashes into each run ID. An existing
# receipt is checked against this exact prior identity as well as current code.
# No caller-supplied code map is trusted. New records always use current hashes.
PRIOR_CODE = {
    'catalog.py': '2785dfb63ea2ea22142fbbe5e6f77e5940de3d5744ab15b6dc8f5dec8e8d720e',
    'profile_csv.py': '4632cb6ceb73c5e53fc919e614d3e8b065b6eab539dc901eff673923f8aa9a3f',
    'reconcile.py': 'c909aaa5dbf7786458b76852fe10816aa22e08036ee87153416f8e421dba229e',
    'storage.py': '928b4d25f3722ffa7b5a2603a7cb6c9ee508e8de14ab9e9be85a72f008a0bd19',
    'engine.py': 'e7bcac95a2b7e876d1d0de64e0684e0126db19bde55a591e7fe3c217189ebea5',
    'reference.py': 'c1a8ed06ca2ba8cfd18ec64d0b4688442e7bc12a37ac8a8f741a90456c4defc3',
    'workflow.py': '206fb94aea6f2c5b98871a978cbddefa3131cffacdbea8453a9ff6c08e191552',
}


def reproduce(relation, recipe, result, expected):
    current, files = artifacts(relation, recipe, result)
    if current != expected:
        manifest = json.loads(files['manifest.json'])
        manifest['code'] = PRIOR_CODE
        prior = canonical(manifest)
        require(sha(prior) == expected, 'Run failed to reproduce.')
        files['manifest.json'] = prior
    return files


def replay(db, digest):
    row = db.execute('SELECT recipe FROM run WHERE digest=?', (digest,)).fetchone()
    require(row, 'Unknown run.')
    recipe = json.loads(row[0])
    spec = recipe['spec']
    relation = materialize([fetch(db, r) for r in spec['refs']], spec)
    result = execute(relation, recipe)
    files = reproduce(relation, recipe, result, digest)
    return recipe, relation, result, files


def verify(path, originals):
    with zipfile.ZipFile(path) as z:
        require(len(z.infolist()) == 7 and sum(x.file_size for x in z.infolist()) <= 100*1024**2,
                'Invalid archive size.')
        raw = z.read('manifest.json')
        digest = sha(raw)
        recipe = json.loads(raw)['recipe']
        relation = materialize(originals, recipe['spec'])
        result = execute(relation, recipe)
        files = reproduce(relation, recipe, result, digest)
        require(sorted(z.namelist()) == sorted(files) and all(z.read(k) == v for k, v in files.items()),
                'Archive differs from replay.')
        return digest


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Rebuild and compare a Loom run')
    parser.add_argument('archive', type=Path)
    parser.add_argument('facts', type=Path)
    parser.add_argument('lookup', type=Path)
    args = parser.parse_args()
    print(verify(args.archive, [args.facts.read_bytes(), args.lookup.read_bytes()]))
