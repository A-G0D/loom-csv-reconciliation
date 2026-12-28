"""Weft's many-to-one review and coverage model, adapted to versioned CSVs."""
from collections import defaultdict
import csv
import io
import json
from contextlib import closing
import sqlite3

import catalog
from profile_csv import profile, require, sha


csv.field_size_limit(4096)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def csv_bytes(rows):
    out = io.StringIO(newline='')
    csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator='\n').writerows(rows)
    return out.getvalue().encode()


def parse(raw):
    reader = csv.reader(io.StringIO(raw.decode('utf-8-sig'), newline=''), strict=True)
    next(reader)
    return [row for row in reader if row]


def pin(db, ident, rev):
    v = catalog.version(db, ident, rev)
    return dict(id=ident, rev=rev, sha256=v['sha256'], schema=v['schema'])


def fetch(db, ref):
    require(ref == pin(db, ref['id'], ref['rev']), 'Version changed. Select the inputs again.')
    raw = db.execute('SELECT raw FROM content WHERE digest=?', (ref['sha256'],)).fetchone()
    require(raw and sha(raw[0]) == ref['sha256'], 'Source bytes missing or damaged.')
    return raw[0]


def key(value, fold):
    if not value.strip():
        return None
    return value.strip().casefold() if fold else value


def inspect(raws, config):
    require(set(config) == {'foreign', 'lookup', 'fold', 'unmatched'}, 'Invalid join fields.')
    require(type(config['fold']) is bool and config['unmatched'] in ('keep', 'hold'),
            'Invalid key or unmatched policy.')
    profiles = [profile(raw.decode()) for raw in raws]
    names = [[c['name'] for c in p['columns']] for p in profiles]
    headers = names[0] + ['lookup.' + h for h in names[1]]
    require(len(set(h.casefold() for h in headers)) == len(headers), 'Rename conflicting lookup.* fields.')
    facts, lookup = map(parse, raws)
    keys = []
    for header, table, field in zip(names, (facts, lookup), ('foreign', 'lookup')):
        require(config[field] in header, 'Choose a valid key.')
        idx = header.index(config[field])
        keys.append([key(row[idx], config['fold']) for row in table])
    groups = defaultdict(list)
    for i, k in enumerate(keys[1], 1):
        if k is not None:
            groups[k].append(i)
    duplicates = {k: rows for k, rows in groups.items() if len(rows) > 1}
    issues = [dict(key=k, rows=rows, values=[lookup[i-1] for i in rows])
              for k, rows in duplicates.items()]
    report = dict(issues=issues, lookupHeaders=names[1], blankLookup=keys[1].count(None),
                  blankFacts=keys[0].count(None), missing=sum(k not in groups for k in keys[0]),
                  ambiguous=sum(k in duplicates for k in keys[0]),
                  excess=sum(len(groups.get(k, ()))-1 for k in keys[0] if k in duplicates),
                  factRows=len(facts), lookupRows=len(lookup))
    return report, profiles, headers, facts, lookup, keys, groups


def check_pairs(keys, picked, keep, actual):
    """Independently check cardinality, position and order in a SQL join."""
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript('CREATE TABLE f(k TEXT); CREATE TABLE d(k TEXT UNIQUE, pos INTEGER);')
        db.executemany('INSERT INTO f VALUES (?)', ((k,) for k in keys[0]))
        db.executemany('INSERT INTO d VALUES (?,?)',
                       ((keys[1][pos-1], pos) for pos in picked))
        sql = 'SELECT f.rowid, d.pos FROM f LEFT JOIN d ON f.k=d.k WHERE ? OR d.pos IS NOT NULL ORDER BY f.rowid'
        require(list(db.execute(sql, (keep,))) == actual, 'SQL join mismatch.')


def reconcile(raws, config, choices):
    audit, profiles, headers, facts, lookup, keys, groups = inspect(raws, config)
    issues = audit.pop('issues')
    require(isinstance(choices, list) and len(issues) == len(choices), 'Resolve every duplicate key.')
    winners = {k: rows[0] for k, rows in groups.items() if len(rows) == 1}
    for issue, pos in zip(issues, choices):
        require(type(pos) is int and (pos == 0 or pos in issue['rows']), 'Invalid lookup row.')
        if pos:
            winners[issue['key']] = pos
    pairs, exceptions, used = [], [], set()
    keep = config['unmatched'] == 'keep'
    for i, k in enumerate(keys[0], 1):
        pos = winners.get(k)
        if pos:
            used.add(pos)
        elif not keep:
            exceptions.append(['facts', i, 'no selected match'])
            continue
        pairs.append((i, pos))
    for i, k in enumerate(keys[1], 1):
        if i not in used:
            reason = 'blank key' if k is None else 'unused' if winners.get(k) == i else 'not selected'
            exceptions.append(['lookup', i, reason])
    check_pairs(keys, winners.values(), keep, pairs)
    require(len(pairs) + len(used) + len(exceptions) == len(facts) + len(lookup),
            'Row accounting failed.')
    require(pairs, 'No rows remain. Keep unmatched rows or change the keys.')
    require(len(pairs)*len(headers) <= 1000000, 'Joined data exceeds one million cells.')
    padding = [''] * len(lookup[0])
    rows, size = [], 0
    for i, pos in pairs:
        row = facts[i-1] + (lookup[pos-1] if pos else padding)
        size += sum(map(len, row))
        require(size <= 12000000, 'Joined text exceeds 12 million characters.')
        rows.append(row)
    # Types are pinned to both complete inputs, even if a lookup row is unused.
    types = {name: 'integer' if c['type'] == 'integer' else 'text'
             for name, c in zip(headers, profiles[0]['columns'] + profiles[1]['columns'])}
    matched = sum(pos is not None for _, pos in pairs)
    audit.update(matched=matched, unmatched=len(facts)-matched, rows=len(rows),
                 exceptions=len(exceptions), duplicates=len(issues), usedLookup=len(used))
    return dict(types=types, rows=rows, audit=audit, pairs=pairs, exceptions=exceptions,
                csv=csv_bytes([headers, *rows]), profiles=profiles)
