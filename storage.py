"""In-memory, immutable-after-build column blocks. Empty fields are SQL NULL."""
from dataclasses import dataclass
import re
import sys

import numpy as np

BLOCK = 4096
INDEX_LIMIT = 8 * 1024 * 1024
MAX_INT = 10**12  # bounds differences and all partial sums within int64
INTEGER = re.compile(r'(?:0|-?[1-9][0-9]{0,12})\Z')


def pack(bits):
    return int.from_bytes(np.packbits(bits, bitorder='little').tobytes(), 'little')


def unpack(bits, n):
    data = np.frombuffer(bits.to_bytes((n + 7) // 8, 'little'), dtype='u1')
    return np.unpackbits(data, bitorder='little', count=n).view(np.bool_)


def compact(a, signed=False):
    for size in (1, 2, 4, 8):
        dtype = np.dtype(('i' if signed else 'u') + str(size))
        info = np.iinfo(dtype)
        if info.min <= a.min() and a.max() <= info.max:
            return a.astype(dtype)
    raise ValueError('Value outside storage range')


@dataclass(slots=True)
class Column:
    codec: str
    data: np.ndarray
    base: int
    labels: dict
    valid: int
    low: int | None
    high: int | None
    masks: dict | None
    planes: tuple | None

    @property
    def size(self):
        return len(self.data)

    @property
    def payload(self):
        # Logical wire sizes, excluding Python containers and zone metadata.
        return (self.data.nbytes + (self.size + 7) // 8
                + sum(4 + len(s.encode()) for s in self.labels)
                + (8 if self.codec != 'dictionary' else 0))

    @property
    def index_bytes(self):
        return ((len(self.masks or {}) + len(self.planes or ())) * ((self.size + 7) // 8)
                + 8 * len(self.masks or {}))

    def decode(self):
        if self.codec == 'dictionary':
            return self.data  # codes, not strings
        if self.codec == 'delta':
            return np.cumsum(self.data, dtype=np.int64) + self.base
        return self.data.astype(np.int64) + self.base

    def keys(self):
        return tuple(self.labels) if self.codec == 'dictionary' else None


def charge(n, masks=None, planes=None):
    """Conservative CPython reservation, independent of mask density and hash order.

    1024 bytes for the <=12-entry map, 256 for the <=10-element tuple.
    Each bit set reserves 64 bytes plus 4 per 30 bits. Numeric key objects
    reserve 64 bytes each. Text keys are shared with the column dictionary.
    """
    bitmap = 64 + 4 * ((n + 29) // 30)
    return ((1024 + masks * (64 + bitmap) if masks is not None else 0)
            + (256 + planes * bitmap if planes is not None else 0))


def reservation(c):
    return charge(c.size, None if c.masks is None else len(c.masks),
                  None if c.planes is None else len(c.planes))


def index_footprint(c):
    size = 0
    if c.masks is not None:
        size += sys.getsizeof(c.masks) + sum(sys.getsizeof(b) for b in c.masks.values())
        if c.codec != 'dictionary':
            size += sum(sys.getsizeof(k) for k in c.masks)
    if c.planes is not None:
        size += sys.getsizeof(c.planes) + sum(sys.getsizeof(b) for b in c.planes)
    return size


def encode(values, kind, remaining, masks_needed, planes_needed):
    valid_array = np.fromiter((v != '' for v in values), dtype=bool)
    valid = pack(valid_array)
    labels = {}
    low = high = None
    base = 0
    planes = masks = None
    if kind == 'text':
        labels = dict.fromkeys(v for v in values if v)
        labels = {v: i for i, v in enumerate(labels)}
        raw = np.fromiter((labels.get(v, 0) for v in values), dtype='i8')
        codec, data = 'dictionary', compact(raw)
        keys = labels
    else:
        if any(v and not INTEGER.fullmatch(v) for v in values):
            raise ValueError('expected a canonical whole number')
        raw = np.fromiter((int(v or 0) for v in values), dtype='i8')
        if valid:
            low, high = int(raw[valid_array].min()), int(raw[valid_array].max())
            if low < -MAX_INT or high > MAX_INT:
                raise ValueError('integer exceeds ±10^12')
            raw[~valid_array] = low
        base = low or 0
        offset = raw - base
        codec, data = 'offset', compact(offset)
        deltas = compact(np.diff(raw, prepend=raw[0]), signed=True)
        if deltas.nbytes < data.nbytes:
            codec, data, base = 'delta', deltas, int(raw[0])
        if planes_needed and valid and high - low < 1024:
            width = (high - low).bit_length()
            needed = charge(len(raw), planes=width)
            if needed <= remaining:
                planes = tuple(pack((offset >> i) & 1) for i in range(width))
                remaining -= needed
        keys = {}
        if masks_needed:
            for v in raw[valid_array]:
                keys[int(v)] = int(v)
                if len(keys) > 12:
                    break
    if masks_needed and len(keys) <= 12 and charge(len(raw), masks=len(keys)) <= remaining:
        masks = {key: pack(raw == code) & valid for key, code in keys.items()}
    return Column(codec, data, base, labels, valid, low, high, masks, planes)


@dataclass(slots=True)
class Table:
    types: dict
    blocks: list
    rows: int
    index_limit: int = INDEX_LIMIT
    reserved: int = 0

    def describe(self):
        columns = []
        for name, kind in self.types.items():
            chunks = [block[name] for block in self.blocks]
            columns.append(dict(name=name, kind=kind,
                                nulls=self.rows - sum(c.valid.bit_count() for c in chunks),
                                codecs=sorted(set(c.codec for c in chunks)),
                                bytes=sum(c.payload for c in chunks),
                                index=sum(c.index_bytes for c in chunks)))
        return dict(rows=self.rows, blocks=len(self.blocks), columns=columns,
                    indexLimit=self.index_limit, reserved=self.reserved,
                    payload=sum(c['bytes'] for c in columns),
                    index=sum(c['index'] for c in columns))


def compile_table(types, rows, query, limit):
    """Project from audited row positions. Reserve only useful masks and planes."""
    if type(limit) is not int or not 0 <= limit <= INDEX_LIMIT:
        raise ValueError('Index budget must be 0–8 MiB in bytes')
    names = list(types)
    group, metric = query.get('group'), query.get('metric')
    filters = {f[0] for f in query.get('filters', []) if f[1] not in ('null', 'present')}
    # Count(*) still needs a column for block lengths.
    projected = list(dict.fromkeys(n for n in
        [group, metric, *(f[0] for f in query.get('filters', []))] if n)) or names[:1]
    positions = [(name, names.index(name)) for name in projected]
    table = Table(types, [], len(rows), limit)
    for start in range(0, len(rows), BLOCK):
        chunk = rows[start:start+BLOCK]
        block = {}
        for name, idx in positions:
            remaining = limit - table.reserved
            masks = name in filters or (name == group and query['op'] in ('count', 'sum'))
            planes = name == metric and query['op'] == 'sum'
            col = encode([r[idx] for r in chunk], types[name], remaining,
                         masks and remaining >= 1024, planes and remaining >= 256)
            cost = reservation(col)
            if index_footprint(col) > cost or cost > remaining:
                raise ValueError('Unsupported index object size')
            table.reserved += cost
            block[name] = col
        table.blocks.append(block)
    table.types = {name: types[name] for name in projected}
    return table
