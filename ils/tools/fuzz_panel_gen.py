"""ils/tools/fuzz_panel_gen.py - the frozen fuzz panel generator
(item 27 pulled into cycle 2; the search instrument authored BEFORE
the route it measures - the discipline's panel-first ruling).

THE PANEL CONTRACT (Dec 28): a deterministic, seeded query set -
(1) PAIRED realistic queries sampled from the poured companion's own
titles (each paired with its origin work, so campaigns measure recall
as well as latency); (2) the fixed pathological set (high-df words,
FTS5 syntax fragments, overlong strings, unicode, empties - designed
to bite the query gate); (3) the burst-series spec (rates/durations;
the campaign runner executes it later). The panel file is FROZEN once
generated: sha'd, recorded, byte-identical forever after.

STAGED in ils-infra-repo/opac-ui-cycle2/; moves to meshgraph-ils
ils/tools/ at the repo touch.

Env: ILS_FTS_DB (the companion, read-only), ILS_FTS_PANEL (default
/var/lib/ils/fts/panel.json).

Run (guest):  .venv/bin/python ils/tools/fuzz_panel_gen.py
"""

import hashlib
import json
import os
import random
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from urllib.parse import quote

FTS_DB = os.environ.get("ILS_FTS_DB",
                        "/var/lib/ils/fts/companion.sqlite")
PANEL_PATH = os.environ.get("ILS_FTS_PANEL",
                            "/var/lib/ils/fts/panel.json")
SEED = 20261228
PAIRED_N = 2000
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*")
MIN_WORD = 4      # significant-word floor
MAX_TERMS = 3     # terms per paired query

# The fixed pathological set (hand-ruled Dec 28; frozen with the
# panel - every campaign runs these exact bytes against the gate).
PATHOLOGICAL = [
    {"class": "high-df-common", "q": "the"},
    {"class": "high-df-common", "q": "of and the"},
    {"class": "high-df-biomed", "q": "patients"},
    {"class": "high-df-biomed", "q": "study patients treatment results"},
    {"class": "syntax", "q": "NEAR(gout kidney, 5)"},
    {"class": "syntax", "q": "title:gout"},
    {"class": "syntax", "q": '"unbalanced quote'},
    {"class": "syntax", "q": "gout AND"},
    {"class": "syntax", "q": "AND"},
    {"class": "syntax", "q": "gout*"},
    {"class": "syntax", "q": "^gout"},
    {"class": "syntax", "q": "{title} : (gout"},
    {"class": "syntax", "q": "gout OR"},
    {"class": "syntax", "q": ":"},
    {"class": "overlong", "q": "gout " * 60},
    {"class": "overlong", "q": "x" * 300},
    {"class": "unicode", "q": "gesunder kidney"},
    {"class": "unicode", "q": "gout\u00a0nbsp"},
    {"class": "unicode", "q": "kidney \u817f\u6c14 gout"},
    {"class": "empty", "q": ""},
    {"class": "whitespace", "q": "   "},
]

# The burst-series spec (the campaign runner owns execution; the
# panel carries the frozen spec).
BURST = [
    {"q": "gout", "qps": 10, "secs": 30},
    {"q": "patients treatment", "qps": 10, "secs": 30},
    {"q": "NEAR(kidney gout, 10)", "qps": 10, "secs": 30},
]


def query_from_title(title):
    """Deterministic query extraction: up to MAX_TERMS significant
    words (len >= MIN_WORD) in first-occurrence order, FTS5 implicit
    AND. The origin title contains every term (the pair's recall
    contract). Returns "" when the title yields no significant word
    (the caller skips it)."""
    words = [w for w in WORD_RE.findall(title or "")
             if len(w) >= MIN_WORD]
    return " ".join(words[:MAX_TERMS])


def sample_paired(db_path, paired_n, seed=SEED):
    """Deterministic reservoir sample over the streamed companion
    (stable rowid order): every valid query becomes a pair. Same
    seed + same companion -> byte-identical pairs."""
    rnd = random.Random(seed)
    reservoir = []
    seen = 0
    db = sqlite3.connect(
        "file:%s?mode=ro" % quote(db_path), uri=True)
    try:
        for work_id, title in db.execute(
                "SELECT work_id, title FROM works"):
            q = query_from_title(title)
            if not q:
                continue
            seen += 1
            pair = {"q": q, "origin_work_id": work_id,
                    "origin_title": title}
            if len(reservoir) < paired_n:
                reservoir.append(pair)
            else:
                j = rnd.randrange(seen)
                if j < paired_n:
                    reservoir[j] = pair
    finally:
        db.close()
    return reservoir, seen


def generate(db_path, out_path, paired_n=PAIRED_N, seed=SEED):
    paired, seen = sample_paired(db_path, paired_n, seed)
    panel = {
        "seed": seed,
        "generated_utc": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "companion": os.path.basename(db_path),
        "companion_sha256": _sha256_file(db_path),
        "paired_n_requested": paired_n,
        "candidates_seen": seen,
        "paired": paired,
        "pathological": PATHOLOGICAL,
        "burst": BURST,
    }
    body = json.dumps(panel, indent=1, sort_keys=True,
                     ensure_ascii=False).encode("utf-8")
    d = os.path.dirname(out_path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(body)
    sha = hashlib.sha256(body).hexdigest()
    print("fts-panel: OK paired=%d of %d candidates pathological=%d"
          " burst=%d bytes=%d sha256=%s path=%s"
          % (len(paired), seen, len(PATHOLOGICAL), len(BURST),
             len(body), sha, out_path))
    return {"paired": len(paired), "sha256": sha,
            "bytes": len(body)}


def _sha256_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def main():
    if not os.path.isfile(FTS_DB):
        print("fts-panel: FAIL companion not found: %s" % FTS_DB,
              file=sys.stderr)
        return 1
    t0 = time.time()
    generate(FTS_DB, PANEL_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
