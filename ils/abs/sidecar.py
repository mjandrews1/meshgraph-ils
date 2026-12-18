"""meshgraph ILS abstracts sidecar (the abstracts slice, Dec 18 2026).

The approved capacity model, live: abstracts live in ONE place - the
^entity("abstract", <work_id>) globals - and are served ON DEMAND by
this loopback-only reader; they are NEVER projected (abs_ptr in the
citation tuple is the POINTER: the work id when an abstract node
exists). Nothing here invents, caches, or transforms: ONE global read
per request, the text verbatim. No cache: the read is microseconds and
a cache would be a second source of truth - the one forbidden thing.

Route contract (LOOPBACK ONLY - the OPAC proxies /opac/abstract/<wid>;
the patron browser never talks to this service):
  GET /abs/<work_id> -> 200 {"work_id": w, "abstract": "<text or empty>"}
    absent work or abstract = 200 with "" - an EMPTY answer, never an
    error (the descriptor-lookup convention; work ids are heterogeneous
    by design - PMID_*, catline-*, fixture ids - so NO shape gate: any
    key either finds truth or answers empty).
  anything else -> 404 {"error": "not found"}

Lazy engine import (the serve.py discipline): the module imports on
machines without the binding; engine-free tests stub the reader seam
via make_handler(reader). The env bootstraps via engine_access BEFORE
the first engine call, failing fast at start, never mid-serve.

Env: ABS_BIND (default 127.0.0.1 - NEVER bind this wider; the edge
proxies through ils-opac, and the guest ufw never opens 8081),
ABS_PORT (8081). systemd: ils/abs/ils-abs.service (app-layer family).
"""
import json
import os
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))

BIND = os.environ.get("ABS_BIND", "127.0.0.1")
PORT = int(os.environ.get("ABS_PORT", "8081"))
ENTITY_GLOBAL = "^entity"
ABS_FAMILY = "abstract"


def make_handler(reader):
    """The HTTP handler around a reader(work_id) -> str seam (engine
    free: tests pass a plain function; main passes the ydb reader)."""
    class Handler(BaseHTTPRequestHandler):
        server_version = "ils-abs/1"
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True

        def do_GET(self):
            segs = [unquote(s) for s in
                    urlsplit(self.path).path.split("/") if s]
            if len(segs) == 2 and segs[0] == "abs":
                wid = segs[1]
                status, obj = 200, {"work_id": wid,
                                   "abstract": reader(wid)}
            else:
                status, obj = 404, {"error": "not found"}
            body = json.dumps(obj).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):  # quiet loopback; journald
            pass                        # carries the service unit
    return Handler


def main():
    from ils.load.engine_access import ensure_ydb_env, yget
    ydb = ensure_ydb_env()  # fail fast before serving

    def reader(wid):
        v = yget(ydb, ENTITY_GLOBAL, (ABS_FAMILY, wid))
        return v if v is not None else ""

    signal.signal(signal.SIGTERM, lambda s, f: None)
    signal.signal(signal.SIGINT, lambda s, f: None)
    httpd = ThreadingHTTPServer((BIND, PORT), make_handler(reader))
    print("ils-abs start: %s:%d (loopback on-demand abstracts reader)"
          % (BIND, PORT), flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
