"""ils/tools/fts_pour.py - the search companion builder (item 26,
cycle 2, slice 1).

Pours the citation projection (Tarantool) into the FTS5 SQLite search
companion. THE SEAM AMENDMENT'S OWN BUILDER: the companion is
"projections + the read-only search companion" - this tool READS the
projection and WRITES the companion; the OPAC only ever READS the
companion. Rebuild-first: a new pour REPLACES the file (disposable,
never merged - the projections doctrine).

STAGED in ils-infra-repo/opac-ui-cycle2/; moves to meshgraph-ils
ils/tools/ at the next repo touch.

Env: TNT_HOST/TNT_PORT/TNT_USER/TNT_PASS (guest loopback posture,
same defaults as serve.py), ILS_FTS_DB (default
/var/lib/ils/fts/companion.sqlite).

Run (guest):  .venv/bin/python ils/tools/fts_pour.py
Exit 0 only on a complete pour; the manifest goes to stdout.
"""

import hashlib
import os
import sqlite3
import sys
import time

TNT_HOST = os.environ.get("TNT_HOST", "127.0.0.1")
TNT_PORT = int(os.environ.get("TNT_PORT", "3301"))
TNT_USER = os.environ.get("TNT_USER") or None
TNT_PASS = os.environ.get("TNT_PASS") or None
FTS_DB = os.environ.get("ILS_FTS_DB",
                        "/var/lib/ils/fts/companion.sqlite")
CITATION_SPACE = "citation"
PAGE = 1000

# The schema ruled Dec 28: all title classes + abstract present from
# day one; cycle 2 fills title only. Item 25's window+stub pour and
# the abstracts/alt-title loader slices fill the rest INTO THIS SHAPE
# (supersede, never rework).
SCHEMA = """
CREATE VIRTUAL TABLE works USING fts5(
    title,
    title_alt,
    title_uniform,
    title_series,
    abstract,
    work_id UNINDEXED,
    status  UNINDEXED,
    year    UNINDEXED,
    first_author UNINDEXED
)
"""


def connect_tnt():
    """The serve.py TarantoolDB posture, tool-sized."""
    import tarantool  # lazy: tests stub this seam
    conn = tarantool.connect(TNT_HOST, TNT_PORT,
                             user=TNT_USER, password=TNT_PASS)
    conn.ping()
    return conn


def iter_citation(conn, consts=("GE", "GT")):
    """Page the whole citation space in PK order (the tree-walk
    pattern: GE first page, GT thereafter). consts carries the
    connection's iterator constants (resolved by the CALLER, where
    the client is importable - the module itself must import without
    it, the serve.py NOTE contract). Yields raw tuples - the caller
    owns shape validation, fail loud on surprises."""
    key = [""]
    first = True
    while True:
        it = consts[0] if first else consts[1]
        rows = list(conn.select(CITATION_SPACE, key,
                                index=0, iterator=it, limit=PAGE))
        if not rows:
            return
        for r in rows:
            yield r
        key = list(rows[-1][:1])
        first = False


def pour(conn, db_path, consts=("GE", "GT")):
    """One transaction, one commit; the file is replaced whole."""
    t0 = time.time()
    d = os.path.dirname(db_path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = db_path + ".pour"
    if os.path.exists(tmp):
        os.remove(tmp)
    db = sqlite3.connect(tmp)
    db.execute(SCHEMA)
    n = 0
    skipped = []
    batch = []

    def flush():
        if batch:
            db.executemany(
                "INSERT INTO works (title, title_alt, title_uniform,"
                " title_series, abstract, work_id, status, year,"
                " first_author) VALUES (?,?,?,?,?,?,?,?,?)", batch)
            batch.clear()

    for r in iter_citation(conn, consts):
        if len(r) < 9:
            raise ValueError("citation row too short: %r" % (r[:1],))
        work_id, title = r[0], r[1]
        if not str(title).strip():
            # LIVE CORRECTION (Dec 28 2026): the projection DOES carry
            # titleless rows (first met live: PMID_12489561 - the
            # original "not a skip class" abort was theory, and the
            # live pour falsified it in one run). A work with no
            # title has no terms for TITLE search; the honest handling
            # is the pubmed loader's own titleless precedent - count,
            # sample, report in the manifest - never a silent skip and
            # never a pour abort. Whitespace-only titles are the same
            # class (stricter than the loader's gate, on purpose).
            skipped.append(str(work_id))
            continue
        batch.append((str(title), "", "", "", "",
                      str(work_id), str(r[3]), str(r[2]), str(r[5])))
        n += 1
        if len(batch) >= 5000:
            flush()
    flush()
    db.commit()
    db.execute("PRAGMA optimize")
    db.close()
    if n == 0:
        os.remove(tmp)
        raise RuntimeError("empty citation projection; no companion built")
    os.replace(tmp, db_path)  # atomic: the old companion serves to the end
    with open(db_path, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    dt = time.time() - t0
    size = os.path.getsize(db_path)
    print("fts-pour: OK rows=%d skipped_titleless=%d skipped_first=%s"
          " bytes=%d sha256=%s secs=%.1f path=%s"
          % (n, len(skipped), skipped[:10], size, sha, dt, db_path))
    return {"rows": n, "skipped_titleless": len(skipped),
            "skipped_sample": skipped[:10]}


def main():
    try:
        conn = connect_tnt()
        from tarantool.const import ITERATOR_GE, ITERATOR_GT
        consts = (ITERATOR_GE, ITERATOR_GT)
    except Exception as exc:
        print("fts-pour: FAIL tarantool unreachable: %s" % exc,
              file=sys.stderr)
        return 1
    try:
        pour(conn, FTS_DB, consts)
    except Exception as exc:
        print("fts-pour: FAIL %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
