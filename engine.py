"""Block pruning, vector aggregation and exact bit-plane reduction."""
import operator
from time import perf_counter

import numpy as np

from storage import BLOCK, INTEGER, MAX_INT, pack, unpack

COMPARE = {'=': operator.eq, '!=': operator.ne, '<': operator.lt,
           '<=': operator.le, '>': operator.gt, '>=': operator.ge}
MAX_GROUPS = 10000


def validate(table, q):
    if not isinstance(q, dict) or set(q) - {'group', 'metric', 'op', 'filters'}:
        raise ValueError('Invalid query keys')
    group, metric, op = q.get('group'), q.get('metric'), q.get('op')
    if group is not None and (not isinstance(group, str) or group not in table.types):
        raise ValueError('Unknown group')
    if op not in ('count', 'sum', 'min', 'max'):
        raise ValueError('Unknown aggregate')
    if op != 'count' and (not isinstance(metric, str) or table.types.get(metric) != 'integer'):
        raise ValueError('Select an integer measure')
    if op == 'count' and metric is not None:
        raise ValueError('Count takes no measure')
    filters = q.get('filters', [])
    if not isinstance(filters, list) or len(filters) > 6:
        raise ValueError('Use up to six filters')
    result = []
    for f in filters:
        if not isinstance(f, list) or len(f) != 3 or not all(isinstance(s, str) for s in f):
            raise ValueError('Expected [column, operator, value] strings')
        name, test, v = f
        if name not in table.types or test not in (*COMPARE, 'null', 'present'):
            raise ValueError('Invalid filter')
        if test in COMPARE:
            if not v or len(v) > 4096:
                raise ValueError('Supply a filter value or use is null')
            if table.types[name] == 'integer':
                if not INTEGER.fullmatch(v) or abs(int(v)) > MAX_INT:
                    raise ValueError('Use a whole number within ±10^12')
                v = int(v)
            elif test not in ('=', '!='):
                raise ValueError('Text supports equality and null tests')
        result.append((name, test, v))
    return group, metric, op, result


def impossible(c, test, v):
    if test == 'null':
        return c.valid.bit_count() == c.size
    if not c.valid or test == 'present':
        return not c.valid
    if c.codec == 'dictionary':
        return v not in c.labels if test == '=' else len(c.labels) == 1 and v in c.labels
    if test == '=':
        return v < c.low or v > c.high
    return not (COMPARE[test](c.low, v) or COMPARE[test](c.high, v))


def predicate(c, test, v, indexed, decode):
    if test == 'null':
        return ((1 << c.size) - 1) ^ c.valid
    if test == 'present':
        return c.valid
    if indexed and c.masks is not None:
        if test == '=':
            return c.masks.get(v, 0)
        if test == '!=':
            return c.valid ^ c.masks.get(v, 0)
        return sum(bits for key, bits in c.masks.items() if COMPARE[test](key, v))
    if c.codec == 'dictionary':
        v = c.labels.get(v, -1)
    return pack(COMPARE[test](decode(c), v)) & c.valid


def bit_reduce(group, metric, rows):
    """Fuse block-local group and selection masks. Sum only non-null entries."""
    buckets = group.masks.items() if group else ()
    for key, mask in [*buckets, (None, ~group.valid if group else rows)]:
        selected = mask & rows
        if not selected:
            continue
        if metric is None:
            yield key, selected.bit_count()
            continue
        selected &= metric.valid
        if not selected:
            yield key, None
            continue
        # x = block_min + sum_i 2^i * bit_i(x - block_min)
        value = metric.low * selected.bit_count()
        for i, plane in enumerate(metric.planes):
            value += (selected & plane).bit_count() << i
        yield key, value


def code_sum(group, metric, rows, n, decode):
    """Gather the selection and accumulate by compact dictionary code without sorting."""
    idx = np.flatnonzero(unpack(rows, n))
    keys = decode(group)[idx]
    labels = group.keys()
    if group.valid.bit_count() != n:
        keys[~unpack(group.valid, n)[idx]] = len(labels)
        labels += (None,)
    seen = np.bincount(keys)
    values = decode(metric)[idx]
    if metric.valid.bit_count() != n:
        keep = unpack(metric.valid, n)[idx]
        keys, values = keys[keep], values[keep]
        present = np.bincount(keys, minlength=len(seen))
    else:
        present = seen
    sums = np.zeros(len(seen), dtype='i8')
    np.add.at(sums, keys, values)
    for k in np.flatnonzero(seen):
        yield labels[k], int(sums[k]) if present[k] else None


def vector_reduce(group, metric, op, rows, n, decode):
    """Sum small dictionaries directly, otherwise reduce sorted spans."""
    if op == 'sum' and group and group.codec == 'dictionary' and len(group.labels) <= 12:
        yield from code_sum(group, metric, rows, n, decode)
        return
    selected = unpack(rows, n)
    if group:
        keys = decode(group).astype('i8')
        keys[~unpack(group.valid, n)] = -MAX_INT - 1
        keys = keys[selected]
        order = keys.argsort(kind='stable')
        keys = keys[order]
        starts = np.r_[0, np.flatnonzero(keys[1:] != keys[:-1]) + 1]
        labels = group.keys()
        groups = [None if k == -MAX_INT - 1 else labels[k] if labels else int(k)
                  for k in keys[starts]]
    else:
        starts, groups = np.array([0]), [None]
    if op == 'count':
        yield from zip(groups, map(int, np.diff(np.r_[starts, rows.bit_count()])))
        return
    values = decode(metric)[selected]
    valid = unpack(metric.valid, n)[selected]
    if group:
        values, valid = values[order], valid[order]
    values[~valid] = {'min': MAX_INT + 1, 'max': -MAX_INT - 1, 'sum': 0}[op]
    reduce = {'sum': np.add, 'min': np.minimum, 'max': np.maximum}[op]
    aggregates = reduce.reduceat(values, starts)
    present = np.logical_or.reduceat(valid, starts)
    for k, v, ok in zip(groups, aggregates, present):
        yield k, int(v) if ok else None


def reduction_costs(g, m, matches, n):
    """Frozen rounded nanosecond model. Only calibrated for full dictionary blocks."""
    null_key = g.valid.bit_count() != n
    nullable = null_key or m.valid.bit_count() != n
    work = min(matches, len(g.masks) + int(null_key)) * (2 + len(m.planes))
    return max(0, 310 * work - 1250), 17000 + 10 * matches + 22000 * int(nullable)


def query(table, q, mode='auto'):
    start = perf_counter()
    group, metric, op, filters = validate(table, q)
    if mode not in ('auto', 'bitmap', 'direct', 'vector', 'scan'):
        raise ValueError('Unknown plan')
    results = {} if group else {None: 0 if op == 'count' else None}
    trace, choices = [], []
    matched = decoded = 0
    merge = {'min': min, 'max': max}.get(op, operator.add)
    for block in table.blocks:
        n = next(iter(block.values())).size
        if mode != 'scan' and any(impossible(block[f], test, v) for f, test, v in filters):
            trace.append('skip')
            continue
        cache = {}

        def decode(c):
            nonlocal decoded
            if id(c) not in cache:
                cache[id(c)] = c.decode()
                decoded += c.data.nbytes
            return cache[id(c)]

        rows = (1 << n) - 1
        for f, test, v in filters:
            rows &= predicate(block[f], test, v, mode in ('auto', 'bitmap', 'direct'), decode)
            if not rows:
                break
        if not rows:
            trace.append('empty')
            continue
        hits = rows.bit_count()
        matched += hits
        g, m = block.get(group), block.get(metric)
        use_bits = (mode in ('auto', 'bitmap') and (not g or g.masks is not None)
                    and (not m or op == 'sum' and m.planes is not None))
        if use_bits and mode == 'auto' and n == BLOCK and g and m and g.codec == 'dictionary':
            bitmap_ns, vector_ns = reduction_costs(g, m, hits, n)
            use_bits = bitmap_ns <= vector_ns
            choices.append(dict(block=len(trace), hits=hits, bitmapNs=bitmap_ns, vectorNs=vector_ns))
        if use_bits:
            trace.append('bits')
            pairs = bit_reduce(g, m, rows)
        else:
            trace.append('vector')
            pairs = vector_reduce(g, m, op, rows, n, decode)
        for key, value in pairs:
            prev = results.get(key)
            results[key] = value if prev is None else prev if value is None else merge(prev, value)
        if len(results) > MAX_GROUPS:
            raise ValueError('Over 10,000 groups. Narrow the filters or change the grouping.')
    keys = sorted(results, key=lambda k: (k is not None, k))
    data = [[k, results[k]] for k in keys]
    plan = dict(trace=trace, choices=choices, matched=matched, decoded=decoded,
                columns=list(dict.fromkeys(c for c in [*(f[0] for f in filters), group, metric] if c)),
                ms=round((perf_counter() - start) * 1000, 3))
    return dict(data=data, plan=plan)
