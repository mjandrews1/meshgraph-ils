"""Engine-free abstracts-sidecar route tests (the reader seam: the
module imports without the binding; the handler takes a function)."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from ils.abs.sidecar import make_handler

pytestmark = pytest.mark.phase1


@pytest.fixture()
def abs_url():
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_handler(lambda w: ("text for " + w) if w == "w1" else ""))
    url = "http://127.0.0.1:%d" % srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield url
    srv.shutdown()


def _get(url):
    with urllib.request.urlopen(url) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def test_absent_abstract_is_empty_never_error(abs_url):
    status, body = _get(abs_url + "/abs/nosuchwork")
    assert status == 200
    assert body == {"work_id": "nosuchwork", "abstract": ""}


def test_present_abstract_served_verbatim(abs_url):
    status, body = _get(abs_url + "/abs/w1")
    assert status == 200
    assert body == {"work_id": "w1", "abstract": "text for w1"}


def test_other_paths_404(abs_url):
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(abs_url + "/nope/w1")
    assert e.value.code == 404
