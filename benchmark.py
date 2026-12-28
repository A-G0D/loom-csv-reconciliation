"""Predeclared Seoul test, with a direct row oracle and three measured paths."""
from collections import defaultdict
import csv
import json
import platform
import resource
import sqlite3
from statistics import median

import numpy as np

import catalog
import engine
import reference
import storage
from profile_csv import sha
from reconcile import csv_bytes, pin
from workflow import ROOT, materialize, measure, sqlite_copy


def prepare():
    path = ROOT/'data/seoul.csv'
    with path.open(encoding='utf8', newline='') as f:
        original = list(csv.DictReader(f))
    assert len(original) == 8760
    facts = [['date','hour','rentals']]
    seasons = {}
    for r in original:
        facts.append([r['date'], r['hour'], r['rentals']])
        assert seasons.setdefault(r['date'], r['season']) == r['season']
    raws = [csv_bytes(facts), csv_bytes([['date','season'], *seasons.items()])]
    db = catalog.connect(':memory:')
    catalog.init(db)
    for title, raw in zip(('Rentals', 'Seasons'), raws):
        catalog.add(db, raw.decode(), title=title)
    refs = [pin(db, i, 1) for i in (1,2)]
    db.close()
    join = dict(foreign='date',lookup='date',fold=False,unmatched='keep')
    relation = materialize(raws, dict(refs=refs, join=join, choices=[]))
    expected_rows = [[r[k] for k in ['date','hour','rentals','date','season']] for r in original]
    assert relation['rows'] == expected_rows
    return original, relation, sha(path.read_bytes())


def oracle(rows, metric, threshold):
    sums = defaultdict(int)
    matched = 0
    for row in rows:
        if int(row['hour']) < threshold:
            sums[row['season']] += int(row[metric])
            matched += 1
    return [list(pair) for pair in sorted(sums.items())], matched


def benchmark():
    (original, relation, digest), prepare_ms = measure(prepare)
    db, sqlite_ms = measure(lambda: sqlite_copy(relation))
    cases = []
    for metric in ('rentals','hour'):
        for threshold in (0,1,6,12,24):
            expected, matched = oracle(original,metric,threshold)
            q = dict(op='sum', group='lookup.season', metric=metric,
                     filters=[['hour','<',str(threshold)]])
            for budget in (0,8192,131072):
                table, build = measure(lambda: storage.compile_table(
                    relation['types'], relation['rows'], q, budget))
                observed = sum(storage.index_footprint(c) for b in table.blocks for c in b.values())
                assert observed <= table.reserved <= budget
                report = engine.query(table,q)
                assert report['plan']['matched'] == matched
                runs = dict(auto=lambda:engine.query(table,q)['data'],
                            scan=lambda:engine.query(table,q,'scan')['data'],
                            sqlite=lambda:reference.run(db,relation['types'],q))
                samples = {k:[] for k in runs}
                order = list(runs)
                for i in range(24):
                    for k in order:
                        data, ms = measure(runs[k])
                        assert data == expected
                        if i >= 3:
                            samples[k].append(ms)
                    order = order[1:]+order[:1]
                cases.append(dict(metric=metric,below=threshold,budget=budget,matched=matched,
                                  oracle=expected,actual=report['data'],sqlite=runs['sqlite'](),
                                  trace=report['plan']['trace'],decoded=report['plan']['decoded'],
                                  reserved=table.reserved,objects=observed,payload=table.describe()['payload'],
                                  build_ms=build,median_ms={k:median(v) for k,v in samples.items()},
                                  samples_ms=samples))
    db.close()
    return dict(data_sha256=digest, audit=relation['audit'],prepare_ms=prepare_ms,
                sqlite_load_ms=sqlite_ms,python=platform.python_version(),arch=platform.machine(),
                os=platform.system(),numpy=np.__version__,sqlite=sqlite3.sqlite_version,
                peak_rss_kib_linux=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,cases=cases)


if __name__ == '__main__':
    print(json.dumps(benchmark(),indent=2))
