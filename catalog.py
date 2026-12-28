"""SQLite store. Each public write owns a single transaction."""

import json
import sqlite3

from profile_csv import (
    Invalid,
    changes,
    concept,
    label,
    profile,
    require,
    search_terms,
    words,
)

DDL = """
CREATE TABLE IF NOT EXISTS dataset(
    id INTEGER PRIMARY KEY, title TEXT UNIQUE COLLATE NOCASE, description TEXT, source TEXT,
    rev INTEGER DEFAULT 0, rows INTEGER, width INTEGER);
CREATE TABLE IF NOT EXISTS version(
    dataset INTEGER REFERENCES dataset, rev INTEGER, body TEXT,
    PRIMARY KEY(dataset,rev));
CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(title, fields, notes, concepts);
CREATE TABLE IF NOT EXISTS content(
    digest TEXT PRIMARY KEY, raw BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS run(
    digest TEXT PRIMARY KEY, recipe TEXT NOT NULL);
"""


def number(n, maximum=2**63 - 1, minimum=1):
    require(type(n) is int and minimum <= n <= maximum, "Invalid number.")
    return n


def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def init(db):
    db.executescript(DDL)


def _new(db, title, description, source):
    try:
        return db.execute(
            "INSERT INTO dataset(title,description,source) VALUES (?,?,?)",
            (label(title), label(description, 320, True), label(source, 80)),
        ).lastrowid
    except sqlite3.IntegrityError as err:
        raise Invalid(
            "That title already exists. Use Add version or choose another title."
        ) from err


def _index(db, key, versions, start=0):
    for rev, v in enumerate(versions, start + 1):
        db.execute("INSERT INTO version VALUES (?,?,?)", (key, rev, json.dumps(v)))
    cols = v["columns"]
    db.execute(
        "UPDATE dataset SET rev=?, rows=?, width=? WHERE id=?",
        (rev, v["rows"], len(cols), key),
    )
    title, desc, source = db.execute(
        "SELECT title,description,source FROM dataset WHERE id=?", (key,)
    ).fetchone()
    fields = " ".join(c["name"] for c in cols)
    parts = [" ".join(words(t)) for t in (title, fields, desc + " " + source)]
    concepts = " ".join(sorted({concept(w) for part in parts for w in part.split()}))
    db.execute("DELETE FROM search WHERE rowid=?", (key,))
    db.execute(
        "INSERT INTO search(rowid,title,fields,notes,concepts) VALUES (?,?,?,?,?)",
        (key, *parts, concepts),
    )


def summary(db, key):
    row = db.execute("SELECT * FROM dataset WHERE id=?", (number(key),)).fetchone()
    require(row, "Dataset not found.")
    return dict(row)


def add(db, csv, title="", description="", source="Local CSV", dataset=None, base=None):
    v = profile(csv)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if dataset is None:
            key, rev = _new(db, title, description, source), 0
        else:
            key = number(dataset)
            rev = summary(db, key)["rev"]
            require(
                rev == number(base), "A newer version exists. Reload before adding."
            )
            require(
                version(db, key, rev)["sha256"] != v["sha256"],
                "Identical to the latest version.",
            )
        db.execute("INSERT OR IGNORE INTO content VALUES (?,?)", (v["sha256"], csv.encode()))
        _index(db, key, [v], rev)
    return {"id": key, "rev": rev + 1}


def search(db, q="", offset=0, limit=50):
    q = label(q, 160, True)
    params = []
    order = "id DESC"
    sql = " FROM dataset"
    if q:
        sql += " JOIN search ON search.rowid=dataset.id WHERE search MATCH ?"
        params.append(search_terms(q))
        order = "bm25(search,6,3,1,0.7),id DESC"
    total = db.execute("SELECT count(*)" + sql, params).fetchone()[0]
    rows = db.execute(
        "SELECT dataset.*" + sql + " ORDER BY " + order + " LIMIT ? OFFSET ?",
        (*params, number(limit, 100), number(offset, minimum=0)),
    )
    return dict(total=total, items=list(map(dict, rows)))


def version(db, key, rev):
    row = db.execute(
        "SELECT body FROM version WHERE dataset=? AND rev=?", (number(key), number(rev))
    ).fetchone()
    require(row, "Version not found.")
    return json.loads(row[0])


def detail(db, key, rev=None):
    d = summary(db, key)
    d["selected"] = d["rev"] if rev is None else number(rev)
    d["profile"] = version(db, key, d["selected"])
    if d["selected"] > 1:
        d["diff"] = diff(db, key, d["selected"]-1, d["selected"])
    return d


def diff(db, key, older, newer):
    return changes(version(db, key, older), version(db, key, newer))
