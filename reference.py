"""Independent SQLite implementation for controlled benchmark and test schemas."""
import csv
import sqlite3


def connect(stream, types, indexes=()):
    db = sqlite3.connect(':memory:')
    reader = csv.reader(stream)
    if next(reader) != list(types):
        raise ValueError('Unexpected header')
    # Use ordinal identifiers to support case-sensitive labels and reserved words.
    fields = {name: f'c{i}' for i, name in enumerate(types)}
    ddl = ', '.join(f'{fields[k]} {v}' for k, v in types.items())
    db.execute(f'CREATE TABLE t ({ddl}) STRICT')
    marks = ','.join('?' for _ in fields)
    db.executemany(f'INSERT INTO t VALUES ({marks})',
                   ([v if v else None for v in row] for row in reader))
    for i, index in enumerate(indexes):
        columns = ', '.join(fields[k] for k in index)
        db.execute(f'CREATE INDEX ix{i} ON t ({columns})')
    db.execute('ANALYZE')
    db.commit()
    return db


def run(db, types, q):
    fields = {name: f'c{i}' for i, name in enumerate(types)}
    key = fields[q['group']] if q.get('group') else 'NULL'
    op = q['op']
    measure = '*' if op == 'count' else fields[q['metric']]
    tests, args = [], []
    for col, test, value in q.get('filters', []):
        expression = {'null': 'IS NULL', 'present': 'IS NOT NULL'}.get(test)
        if expression is None:
            expression = test + ' ?'
            args.append(value)
        tests.append(f'{fields[col]} {expression}')
    sql = f'SELECT {key}, {op}({measure}) FROM t'
    if tests:
        sql += ' WHERE ' + ' AND '.join(tests)
    if key != 'NULL':
        sql += ' GROUP BY 1 ORDER BY 1'
    return [list(row) for row in db.execute(sql, args)]
