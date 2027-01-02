"""ils/opac/ui.py - the human face (item 26, cycle 1, slices 1-3).

One projection, two renderers: the JSON API stays byte-stable (the fuzz
corpus and every consumer depend on it); this module renders the SAME
in-process route functions (serve.browse/tree/facet/citation/abstract/
serial/about) as HTML under the /ui namespace plus / for home. No
content negotiation. No HTTP hop.

Discipline notes:
- EVERY interpolated value is HTML-escaped; no exceptions.
- HTMX is enhancement, not requirement: forms and links are plain GETs;
  when the asset exists we add hx-* attributes so the results update
  without reload (the /ui/facet/<dui>/results partial serves them).
- Accessibility contract (WCAG 2.2): facet count changes announced via
  an ARIA live region (4.1.3); all navigation keyboard-reachable.
- The citation chips render "Dn <em dash> term" per the Dec 20 spec
  (the em dash is structure, not data).
- Absent answers are honest empties on the data face; on the human face
  an absent record renders a 404 page with the reason, never an invented
  record.
"""

import json
import os
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlencode

try:
    from ils.opac import serve as _srv
except ImportError:  # direct-module launch (the service form)
    import serve as _srv


_STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "static")


def _esc(v):
    return escape(str(v if v is not None else ""), quote=True)


def _one(qs, name):
    """Mirror of serve._one: first value or empty string."""
    if not qs or name not in qs or not qs[name]:
        return ""
    return qs[name][0]


def _htmx_attrs(target="#results"):
    """hx-* only when the asset is staged; plain GETs work without."""
    if os.path.isfile(os.path.join(_STATIC_DIR, "htmx.min.js")):
        return (' hx-get="%(u)s" hx-target="%(t)s" hx-swap="outerHTML"'
                % {"u": target, "t": target})
    return ""


def _static(name):
    """Whitelisted static files: basename only, extension-gated."""
    base = os.path.basename(name)
    if os.sep in name or "/" in name or base != name:
        return 404, b"not found\n", "text/plain; charset=utf-8"
    ctype = {".css": "text/css; charset=utf-8",
             ".js": "application/javascript"}.get(
                 os.path.splitext(base)[1].lower())
    if ctype is None:
        return 404, b"not found\n", "text/plain; charset=utf-8"
    path = os.path.join(_STATIC_DIR, base)
    if not os.path.isfile(path):
        return 404, b"not found\n", "text/plain; charset=utf-8"
    with open(path, "rb") as fh:
        return 200, fh.read(), ctype


def _page(title, body, active=""):
    htmx = ""
    if os.path.isfile(os.path.join(_STATIC_DIR, "htmx.min.js")):
        htmx = '<script src="/ui/static/htmx.min.js" defer></script>'
    nav = "".join(
        '<a href="%s"%s>%s</a>' % (
            href, ' class="active"' if key == active else "", label)
        for key, href, label in (("", "/", "Home"),
                                 ("about", "/ui/about", "About")))
    return ("<!DOCTYPE html>\n"
            '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width,'
            ' initial-scale=1">\n'
            "<title>%s</title>\n"
            '<link rel="stylesheet" href="/ui/static/style.css">\n'
            "%s\n</head>\n<body>\n"
            '<header><div class="brand">MeshGraph ILS</div>'
            "<nav>%s</nav></header>\n"
            "<main>%s</main>\n"
            "<footer>MeshGraph ILS &middot; a MeSH-grounded knowledge graph "
            "serving PubMed, CatLine/SerLine MARC records, preprints, "
            "trials, chemicals and drug products</footer>\n"
            "</body>\n</html>\n"
            % (_esc(title), htmx, nav, body))


def _status_label(status):
    """Lay-readable label for a work's indexing status (Mark's spec,
    Dec 31: 'catalog_indexed'/'coci_stub' mean nothing to a patron).
    The RAW code rides in the badge's title tooltip - the honest
    disclosure for anyone who needs the store's own vocabulary."""
    return {
        "medline_indexed": "PubMed article",
        "catalog_indexed": "Library catalog record",
        "preprint_indexed": "Preprint",
        "coci_stub": "Brief citation - full record pending",
        "icite_stub": "Brief citation - full record pending",
        "never_indexed": "Not yet indexed",
    }.get(status, status)


def _card(work):
    """One work as a structured card (the honest badge included)."""
    wid = work.get("work_id", "")
    st = work.get("status", "")
    return (
        '<article class="work">\n'
        '<h3><a href="/ui/citation/%s">%s</a></h3>\n'
        '<p class="meta">%s<span class="badge" title="status: %s">%s'
        "</span></p>\n"
        "</article>\n"
        % (_esc(wid), _esc(work.get("title", "")),
           _esc(" / ".join(x for x in (work.get("first_author", ""),
                                       work.get("year", "")) if x)),
           _esc(st), _esc(_status_label(st))))


def _err_page(status, message):
    body = ("<h1>%d</h1>\n<p>%s</p>\n"
            '<p><a href="/">Home</a></p>\n' % (status, _esc(message)))
    return status, _page("%d" % status, body)


def _err_body(status, message):
    """Fragment error (for partials): honest text, no page shell."""
    return ('<section id="results" aria-live="polite">\n'
            "<h2>Error %d</h2>\n<p>%s</p>\n</section>\n"
            % (status, _esc(message)))


# ---------------------------------------------------------------- home


def home():
    body = (
        "<h1>MeshGraph ILS</h1>\n"
        "<p class=\"lede\">A MeSH-grounded knowledge graph: PubMed, "
        "CatLine/SerLine MARC records, medRxiv/bioRxiv preprints, "
        "ClinicalTrials.gov trials, RxNorm chemicals and drug products, "
        "served from one curated graph.</p>\n"
        "<section>\n<h2>Search</h2>\n"
        '<form method="get" action="/ui/search" class="searchbox">\n'
        '<label for="q">Search titles &amp; abstracts</label>\n'
        '<input type="search" id="q" name="q" '
        'placeholder="e.g. gout kidney">\n'
        '<button type="submit">Search</button>\n</form>\n'
        "<p>Free-text search defaults to titles and abstracts; "
        "alternate, uniform and series titles join when their "
        "loader slice lands. The MeSH tree and facets remain the "
        "precision instruments for navigation.</p>\n"
        '<p><a href="/ui/about">About</a> - sources and currency</p>\n'
        "</section>\n")
    return 200, _page("MeshGraph ILS", body)


# ---------------------------------------------------------------- about


def about_page():
    status, obj = _srv.about()
    if status != 200:
        return _err_page(status, "about unavailable")
    rows = []
    for s in obj.get("sources", []):
        ls = s.get("last_success")
        when = (datetime.fromtimestamp(ls, tz=timezone.utc)
                .strftime("%Y-%m-%d %H:%M UTC") if ls else
                "no successful refresh recorded yet")
        rows.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>"
                    % (_esc(s.get("source", "")),
                       _esc(s.get("cadence", "")), _esc(when)))
    body = (
        "<h1>About</h1>\n"
        '<blockquote class="ack">%s</blockquote>\n'
        '<p class="notice">%s</p>\n'
        "<section>\n<h2>Sources and refresh currency</h2>\n"
        '<table class="about">\n<tr><th>Source</th><th>Cadence</th>'
        "<th>Last successful refresh</th></tr>\n%s\n</table>\n"
        "</section>\n"
        % (_esc(obj.get("acknowledgment", "")),
           _esc(obj.get("notice", "")), "".join(rows)))
    return 200, _page("About", body, active="about")


# ---------------------------------------------------------------- mesh


def mesh_page(dui, qs_version=""):
    bstat, browsed = _srv.browse(_srv.DB, dui, qs_version)
    if bstat != 200 or not browsed.get("results"):
        return _err_page(404, "descriptor not found: %s" % dui)
    head = browsed["results"][0]
    version = browsed.get("version", "")
    trees = "".join('<li><a href="/ui/tree/%s">%s</a></li>\n'
                    % (_esc(t), _esc(t))
                    for t in head.get("tree", [])) or "<li>(none)</li>\n"
    fstat, faceted = _srv.facet(_srv.DB, dui, "", "", "")
    if fstat == 200:
        works = faceted.get("results", [])
        cards = "".join(_card(w) for w in works) or (
            "<p>No indexed works in the current window.</p>\n")
        facet_line = ('<p class="more"><a href="/ui/facet/%s">'
                      "Faceted view &rarr;</a> "
                      '<span class="count">%d in the display window</span></p>'
                      % (_esc(dui), len(works)))
    else:
        cards = "<p>Works preview unavailable (projection).</p>\n"
        facet_line = ('<p class="more"><a href="/ui/facet/%s">'
                      "Faceted view &rarr;</a></p>" % _esc(dui))
    body = (
        '<p class="crumb"><a href="/">Home</a> / descriptor</p>\n'
        "<h1>%s</h1>\n"
        '<p class="meta">DUI %s &middot; MeSH %s</p>\n'
        "<section>\n<h2>Tree numbers</h2>\n<ul class=\"trees\">\n%s</ul>\n"
        "</section>\n"
        "<section>\n<h2>Recent works</h2>\n%s\n%s\n</section>\n"
        % (_esc(head.get("term", "")), _esc(dui), _esc(version),
           trees, cards, facet_line))
    return 200, _page(head.get("term", dui), body)


# ---------------------------------------------------------------- tree


def tree_page(tnum, qs_version=""):
    tstat, obj = _srv.tree(_srv.DB, tnum, qs_version)
    if tstat == 400:
        return _err_page(400, "bad tree number: %s" % tnum)
    if tstat != 200:
        return _err_page(tstat, "tree unavailable")
    rows = obj.get("results", [])
    parent = tnum.rsplit(".", 1)[0] if "." in tnum else ""
    up = ('<p class="crumb"><a href="/">Home</a> / '
          '<a href="/ui/tree/%s">parent %s</a></p>\n'
          % (_esc(parent), _esc(parent))) if parent else (
        '<p class="crumb"><a href="/">Home</a> / tree</p>\n')
    if rows:
        listing = "".join(
            "<tr><td><a href=\"/ui/tree/%s\">%s</a></td>"
            "<td><a href=\"/ui/mesh/%s\">%s</a></td></tr>\n"
            % (_esc(r["tree_no"]), _esc(r["tree_no"]),
               _esc(r["dui"]), _esc(r["term"]))
            for r in rows)
    else:
        listing = ("<tr><td>%s</td><td>no descriptors in this subtree "
                   "(an honest empty, never an error)</td></tr>\n"
                   % _esc(tnum))
    body = (
        "%s"
        "<h1>%s</h1>\n"
        '<p class="meta">subtree of %s &middot; MeSH %s</p>\n'
        "<table class=\"listing\">\n<tr><th>Tree number</th>"
        "<th>Descriptor</th></tr>\n%s</table>\n"
        % (up, _esc(obj.get("root", tnum)), _esc(tnum),
           _esc(obj.get("version", "")), listing))
    return 200, _page("Tree %s" % tnum, body)


# ---------------------------------------------------------------- facet


def _facet_body(dui, status, qual):
    """The results section; used by both the full page and the partial."""
    fstat, obj = _srv.facet(_srv.DB, dui, "", status, qual)
    if fstat == 400:
        return 400, _err_body(400, "bad qualifier: %s" % qual)
    if fstat != 200:
        return fstat, _err_body(fstat, "facet unavailable")
    works = obj.get("results", [])
    cards = "".join(_card(w) for w in works) or (
        "<p>No works match this filter in the current window "
        "(an honest empty).</p>\n")
    return 200, (
        '<section id="results" aria-live="polite">\n'
        '<p class="count" id="facet-count">%d works in the display window '
        "&middot; filter: %s &middot; refinement: %s</p>\n"
        "%s\n</section>\n"
        % (len(works),
           _esc(obj.get("status_filter", "")),
           _esc(obj.get("qual_filter", "") or "(none)"), cards))


def facet_results_partial(dui, status, qual):
    st, section = _facet_body(dui, status, qual)
    return st, section


def facet_page(dui, status, qual):
    q = _esc(qual)
    controls = (
        '<nav class="controls" aria-label="facet filters">\n'
        '<a href="/ui/facet/%s"%s>default indexing</a>\n'
        '<a href="/ui/facet/%s?status=all"%s>all statuses</a>\n'
        '<form method="get" action="/ui/facet/%s"%s>\n'
        '<label for="qual">Qualifier (MeSH QUI, e.g. Q000193):</label>\n'
        '<input type="text" id="qual" name="qual" value="%s">\n'
        '<button type="submit">Narrow</button>\n</form>\n'
        "</nav>\n"
        % (_esc(dui), _htmx_attrs(),
           _esc(dui), _htmx_attrs(), _esc(dui), _htmx_attrs(), q))
    st, section = _facet_body(dui, status, qual)
    body = (
        '<p class="crumb"><a href="/">Home</a> / '
        '<a href="/ui/mesh/%s">descriptor %s</a> / facet</p>\n'
        "<h1>Facet: %s</h1>\n%s\n%s\n"
        % (_esc(dui), _esc(dui), _esc(dui), controls, section))
    return st, _page("Facet %s" % dui, body)


# ---------------------------------------------------------------- citation


def citation_page(work_id, meshsort=""):
    cstat, obj = _srv.citation(_srv.DB, work_id, meshsort)
    if cstat == 400:
        return _err_page(400, "bad meshsort: %s" % meshsort)
    if cstat != 200 or not obj.get("results"):
        return _err_page(404, "no record for %s "
                         "(an absent identifier is an empty answer)"
                         % work_id)
    r = obj["results"][0]
    # POSTINGS (Mark's spec, Jan 1 2027): each heading chip carries
    # its postings count to the RIGHT, linked to the facet page (the
    # count is the store's own population for that descriptor at
    # that version - all statuses, distinct works).
    def _chip(d):
        postings = _srv.descriptor_postings(
            _srv.DB, d["dui"], d.get("version", ""))
        term = (d["term"] if d["term"] is not None else
                "(dangling descriptor, term unresolved)")
        # one heading per line, ALPHABETICAL BY THE HEADING TEXT
        # (Mark's spec, Jan 1 2027): the term leads the line so the
        # list reads alphabetically; the Dn rides in the link's
        # tooltip (disclosure without a leading number scrambling
        # the visual order); the count reads as a sentence.
        return ('<li class="chip">'
                '<a href="/ui/mesh/%s" title="Dn %d">%s</a> &middot; '
                '<a class="postings" href="/ui/facet/%s">'
                "%d records with this heading</a>"
                "</li>\n"
                % (_esc(d["dui"]), d.get("dn", 0), _esc(term),
                   _esc(d["dui"]), postings))

    chips = "".join(_chip(d) for d in r.get("descriptors", []))
    links = []
    if r.get("doi"):
        links.append('<a href="https://doi.org/%s">doi:%s</a>'
                     % (_esc(r["doi"]), _esc(r["doi"])))
    if r.get("pmcid"):
        links.append('<a href="https://pmc.ncbi.nlm.nih.gov/articles/%s/">'
                     "pmc:%s</a>" % (_esc(r["pmcid"]), _esc(r["pmcid"])))
    if r.get("abs_ptr"):
        links.append('<a href="/ui/abstract/%s">abstract</a>'
                     % _esc(r["work_id"]))
    links_html = " &middot; ".join(links)

    def _cite_list(rows, total):
        items = "".join(_card(w) for w in rows)
        extra = (' <span class="count">showing %d of %d</span>'
                 % (len(rows), total)) if total > len(rows) else ""
        return items, extra

    cites, cextra = _cite_list(r.get("citations", []),
                               r.get("citations_total", 0))
    cited, xextra = _cite_list(r.get("cited_by", []),
                               r.get("cited_by_total", 0))
    # EMPTY-FIELD SUPPRESSION (Mark's spec, Jan 1 2027): the reading
    # view shows only what the record carries - empty fields and
    # empty sections simply do not render (no "(none)", no "no
    # outbound links"). The honesty moved DOWN one level: the raw
    # view still shows every field verbatim, empty or not; the data
    # face never changed.
    byline_html = ('<p class="byline">%s</p>\n'
                   % _esc(r.get("byline", ""))
                   ) if r.get("byline") else ""
    meta_bits = []
    if r.get("year"):
        meta_bits.append(_esc(r.get("year", "")))
    st = r.get("indexing_status", "")
    meta_bits.append('<span class="badge" title="status: %s">%s</span>'
                     % (_esc(st), _esc(_status_label(st))))
    if r.get("first_author"):
        meta_bits.append(_esc(r.get("first_author", "")))
    # THE AUTHORS SECTION (the Author Index Program, Gate 0 rulings,
    # Jan 1 2027): alphabetical by the casefolded DISPLAY form (the
    # spec: the patron sees the name as the source presents it);
    # below the byline; "N records with this author" as PLAIN TEXT
    # in Phase A (the author page that carries the name-vs-person
    # disclosure is Phase B); suppressed entirely on the honest
    # empty (works with no author rows render no section).
    authors_section = ""
    authors = r.get("authors") or []
    if authors:
        lines = "".join(
            '<li class="chip">%s &middot; '
            '<span class="postings">%d records with this author'
            "</span></li>\n"
            % (_esc(a["name"]),
               _srv.author_postings(_srv.DB, a["normkey"]))
            for a in sorted(authors,
                            key=lambda a: a["name"].casefold()))
        authors_section = ('<section>\n<h2>Authors</h2>\n'
                           '<ul class="chips">\n%s</ul>\n</section>\n'
                           % lines)
    mesh_section = ("" if not r.get("descriptors") else
                    "<section>\n<h2>MeSH headings</h2>\n"
                    '<ul class="chips">\n%s</ul>\n</section>\n' % chips)
    links_section = ("" if not links else
                     "<section>\n<h2>Outbound links</h2>\n"
                     "<p>%s</p>\n</section>\n" % links_html)
    cites_section = ("" if not r.get("citations_total") else
                     "<section>\n<h2>This work cites%s</h2>\n%s\n"
                     "</section>\n" % (cextra, cites))
    cited_section = ("" if not r.get("cited_by_total") else
                    "<section>\n<h2>Cited by%s</h2>\n%s\n"
                    "</section>\n" % (xextra, cited))
    body = (
        '<p class="crumb"><a href="/">Home</a> / record / '
        '<a href="/ui/raw/%s">%s</a></p>\n'
        "<h1>%s</h1>\n"
        "%s"
        '<p class="meta">%s</p>\n'
        "%s%s%s%s%s"
        % (_esc(r.get("work_id", "")),
           _esc(r.get("work_id", "")),
           _esc(r.get("title", "")), byline_html,
           " &middot; ".join(meta_bits),
           authors_section, mesh_section, links_section,
           cites_section, cited_section))
    return 200, _page(r.get("title", work_id), body)


# ---------------------------------------------------------------- raw


def raw_page(work_id):
    """GET /ui/raw/<work_id> (Mark's spec, Jan 1 2027): the COMPLETE
    record exactly as the projection holds it - the same object the
    machine face serves, rendered verbatim in one escaped monospace
    block. Nothing formatted, nothing summarized, nothing dropped:
    the raw view is the audit view; the record page is the reading
    view; both answer the same one projection (no second source of
    truth to drift)."""
    cstat, obj = _srv.citation(_srv.DB, work_id, "")
    if cstat != 200:
        return _err_page(cstat, "record unavailable")
    if not obj.get("results"):
        return _err_page(404, "no record for %s "
                         "(an absent identifier is an empty answer)"
                         % work_id)
    body = (
        '<p class="crumb"><a href="/">Home</a> / '
        '<a href="/ui/citation/%s">record %s</a> / raw</p>\n'
        "<h1>Raw record</h1>\n"
        '<p class="meta">The complete projected record for %s:</p>\n'
        '<pre class="raw">%s</pre>\n'
        % (_esc(work_id), _esc(work_id), _esc(work_id),
           _esc(json.dumps(obj, indent=2))))
    return 200, _page("Raw record %s" % work_id, body)


# ---------------------------------------------------------------- abstract


def abstract_page(work_id):
    astat, obj = _srv.abstract(work_id)
    if astat == 503:
        return _err_page(503, "abstracts unavailable (the abstracts "
                         "sidecar is down; the record itself is intact)")
    if astat != 200:
        return _err_page(astat, "abstract unavailable")
    text = obj.get("abstract", "")
    if text:
        paras = "".join("<p>%s</p>\n" % _esc(p)
                        for p in text.split("\n") if p.strip())
        rendered = ('<div class="abstract">\n%s</div>\n' % paras)
    else:
        rendered = ("<p>This work carries no abstract "
                    "(an honest empty, never a placeholder).</p>\n")
    body = (
        '<p class="crumb"><a href="/">Home</a> / '
        '<a href="/ui/citation/%s">record</a> '
        '<a href="/ui/raw/%s">%s</a> / abstract</p>\n'
        "<h1>Abstract</h1>\n%s\n"
        % (_esc(work_id), _esc(work_id), _esc(work_id), rendered))
    return 200, _page("Abstract %s" % work_id, body)


# ---------------------------------------------------------------- serial


def serial_page(form):
    sstat, obj = _srv.serial(_srv.DB, form)
    if sstat == 404:
        return _err_page(404, "serial not found: %s" % form)
    if sstat != 200:
        return _err_page(sstat, "serial unavailable")
    sucs = obj.get("succession", [])
    if sucs:
        srows = "".join(
            "<tr><td>%s</td><td>%s</td><td><a href=\"/ui/serial/%s\">%s"
            "</a></td><td>%s</td></tr>\n"
            % (_esc(s.get("seq", "")), _esc(s.get("tag", "")),
               _esc(s.get("to", "")), _esc(s.get("to", "")),
               _esc(s.get("title", "")))
            for s in sucs)
        stable = ("<table class=\"listing\">\n<tr><th>Seq</th><th>Tag</th>"
                  "<th>To</th><th>Title</th></tr>\n%s</table>\n" % srows)
    else:
        stable = "<p>No recorded successions.</p>\n"

    def _conflict(rows, label):
        if not rows:
            return ""
        items = "".join("<li>%s &mdash; %s</li>\n"
                        % (_esc(c.get("cid", "")), _esc(c.get("title", "")))
                        for c in rows)
        return ("<section>\n<h2>%s</h2>\n<ul class=\"conflicts\">\n%s"
                "</ul>\n<p class=\"count\">conflicting claims are listed, "
                "never silently hidden</p>\n</section>\n" % (label, items))

    body = (
        '<p class="crumb"><a href="/">Home</a> / serial</p>\n'
        "<h1>%s</h1>\n"
        '<p class="meta">key %s</p>\n'
        "<section>\n<h2>Succession</h2>\n%s\n</section>\n"
        "%s%s"
        % (_esc(obj.get("title", "")), _esc(obj.get("key", "")),
           stable,
           _conflict(obj.get("conflict"), "ISSN key conflicts"),
           _conflict(obj.get("form_conflict"), "Form conflicts")))
    return 200, _page(obj.get("title", form), body)


# ---------------------------------------------------------------- search


def search_page(q, fields, limit, offset):
    """The search results page (item 26, cycle 2). The gate's honest
    400s render as error pages; the count lives in the ARIA live
    region (the facet page's accessibility contract); pagination
    preserves the query. The machine face serves the same data at
    /opac/search."""
    q = q or ""
    fields = fields or "title,abstract"
    sstat, obj = _srv.search(q, fields, limit, offset)
    if sstat == 400:
        detail = obj.get("detail") or obj.get("error", "bad request")
        return _err_page(400, "bad search: %s" % detail)
    if sstat != 200:
        return _err_page(sstat, "search unavailable (the companion is"
                         " down or not yet poured)")
    works = obj.get("results", [])
    total = obj.get("total", 0)
    off = obj.get("offset", 0)
    lim = obj.get("limit", 20)

    if works:
        # The hit list (Mark's spec, Dec 31): entries numbered 1..N
        # ACROSS THE WHOLE RETRIEVED SET (N = total; the window's
        # numbering continues with the offset), each entry carrying
        # work_id, title, status, year, first_author - every value
        # the route returns, nothing added, nothing dropped.
        entries = "".join(
            '<li class="entry">'
            '<span class="rank">%d</span> '
            '<a class="title" href="/ui/citation/%s">%s</a> '
            '<span class="meta">%s / %s '
            '<span class="badge">%s</span></span>'
            "</li>\n"
            % (off + i, _esc(w.get("work_id", "")),
               _esc(w.get("title", "")),
               _esc(w.get("first_author", "")),
               _esc(w.get("year", "")),
               _esc(_status_label(w.get("status", "")),
                    ))
            for i, w in enumerate(works, 1))
        cards = ('<ol class="hitlist">\n%s</ol>\n' % entries)
    else:
        cards = ('<p>No works match "<strong>%s</strong>" '
                 "(an honest empty).</p>\n" % _esc(q))

    def _url(**over):
        p = {"q": q, "fields": fields, "limit": str(lim),
             "offset": str(off)}
        p.update(over)
        return "/ui/search?" + urlencode(p)

    prev = ('<a href="%s">&larr; previous</a>\n' % _url(offset=str(
        max(0, off - lim)))) if off > 0 else ""
    nxt = ('<a href="%s">next &rarr;</a>\n' % _url(
        offset=str(off + lim))) if off + lim < total else ""
    page_links = ('<p class="controls">%s%s <span class="count">'
                  "showing %d-%d of %d</span></p>\n"
                  % (prev, nxt, off + 1, off + len(works), total)
                  if works else "")
    # Mark's spec (Dec 31): the graph option is suppressed BOTH on
    # an honest empty AND on a relationally-empty result set - the
    # window has no inter-work citations and no shared bare
    # descriptors, so the drawing would be edgeless columns; nothing
    # to see, no link offered (the same window, checked by the same
    # edge classes the graph route draws).
    has_relations = False
    if works:
        has_relations = _srv.window_has_relations(
            _srv.DB, [w.get("work_id", "") for w in works])
    graph_link = ('<p class="more"><a href="/ui/graph?%s">'
                  "Graph view &rarr;</a> "
                  '<span class="count">the same window, drawn as a '
                  "graph of related works</span></p>\n"
                  % urlencode({"q": q, "fields": fields,
                               "limit": str(lim),
                               "offset": str(off)})) if has_relations else ""
    # no results = no window to draw; and the JSON links are GONE
    # from the patron face entirely (Mark's spec, Dec 31: the machine
    # routes stay live, unadvertised - staff and tests know them)
    body = (
        '<p class="crumb"><a href="/">Home</a> / search</p>\n'
        "<h1>Search</h1>\n"
        '<form method="get" action="/ui/search" class="searchbox">\n'
        '<label for="q">Search</label>\n'
        '<input type="search" id="q" name="q" value="%s">\n'
        '<button type="submit">Search</button>\n</form>\n'
        '<section id="results" aria-live="polite">\n'
        '<p class="count">%d works in the display window '
        "&middot; Implicit Boolean AND search of terms in the "
        "title and abstract fields</p>\n"
        "%s\n</section>\n%s\n%s\n"
        % (_esc(q), len(works),
           cards, page_links, graph_link))
    return 200, _page("Search", body)


# ---------------------------------------------------------------- graph


def _graph_svg(obj):
    """Deterministic server-rendered SVG of the result graph (item 26b).

    NO client JavaScript, NO framework (the item-26 stack ruling's
    doctrine bar: vanilla must first be measured insufficient). The
    layout is DESCRIPTOR COLUMNS: each cluster (primary descriptor)
    is one labeled column, works stacked in search-rank order within
    it - deterministic by construction (same result set, same
    picture), and the cluster labels come from the thesaurus itself
    (the survey's reading: MeSH descriptors ARE the label set, no
    TF*IDF needed). Every interpolated value is escaped; node
    <title> tooltips carry "work_id - title". Accessibility: the
    SVG carries role="img" plus an aria-label summary; the full node
    list lives in the page as real links (the graph is never the
    only route to a work).
    """
    nodes = obj.get("nodes", [])
    edges = obj.get("edges", [])
    clusters = obj.get("clusters", [])
    if not nodes:
        return ""
    pos = {}
    cols = []
    for cl in clusters:
        members = [w for w in cl.get("works", []) if w in
                   {n["work_id"] for n in nodes}]
        if not members:
            continue
        cols.append((cl, members))
        for j, wid in enumerate(members):
            pos[wid] = (len(cols) - 1, j)
    colw, rowh, radius, padx = 240, 46, 11, 40
    maxrows = max((len(m) for _, m in cols), default=0)
    width = max(720, len(cols) * colw + padx * 2)
    height = max(280, maxrows * rowh + 100)

    def _xy(wid):
        c, r = pos[wid]
        return padx + c * colw + colw // 2, 58 + r * rowh

    parts = ['<svg xmlns="http://www.w3.org/2000/svg" '
             'viewBox="0 0 %d %d" role="img" '
             'aria-label="Result graph: %d works, %d edges, '
             '%d clusters">'
             % (width, height, len(nodes), len(edges), len(cols))]
    for i, (cl, _members) in enumerate(cols):
        label = (cl.get("term") if cl.get("term") else
                 (cl.get("dui") or "(no MeSH headings)"))
        parts.append('<text class="gcl" x="%d" y="30" '
                     'text-anchor="middle">%s</text>'
                     % (padx + i * colw + colw // 2, _esc(label)))
    for e in edges:
        a, b = e.get("src"), e.get("dst")
        if a not in pos or b not in pos:
            continue
        x1, y1 = _xy(a)
        x2, y2 = _xy(b)
        tip = ("%s %s %s" % (a, "cites" if e["class"] == "cites"
                            else "shares descriptors with", b))
        parts.append('<line class="gedge %s" x1="%.1f" y1="%.1f" '
                     'x2="%.1f" y2="%.1f"><title>%s</title></line>'
                     % (e["class"], x1, y1, x2, y2, _esc(tip)))
    for n in nodes:
        wid = n["work_id"]
        if wid not in pos:
            continue
        x, y = _xy(wid)
        tip = "%s - %s" % (wid, n.get("title", ""))
        label = "%s %s" % (n.get("first_author") or wid,
                           n.get("year") or "")
        # SELECTABLE NODES (Mark's spec, Dec 31): each drawn work is
        # a real SVG anchor to its citation record - plain <a>, no
        # client JavaScript, keyboard-reachable, the drawing is never
        # the only route to a work (the list below still carries the
        # same links).
        parts.append('<a class="gnode-link" href="/ui/citation/%s">'
                     % _esc(wid))
        parts.append('<g class="gnode"><circle cx="%.1f" cy="%.1f" '
                     'r="%d"><title>%s</title></circle>'
                     '<text class="gnode-label" x="%.1f" y="%.1f" '
                     'text-anchor="middle"><title>%s</title>%s</text>'
                     "</g>\n"
                     % (x, y, radius, _esc(tip), x, y + radius + 16,
                        _esc(tip), _esc(label)))
        parts.append("</a>\n")
    parts.append("</svg>\n")
    return "".join(parts)


def graph_page(q, fields, limit, offset):
    """The result-graph page (item 26b): the SAME result window as the
    search page, drawn as a graph. The search gate's honest 400s render
    as error pages; an empty window renders an honest-empty page (never
    an invented drawing); the legend keeps the published-vs-inferred
    line visible (the binding requirement, on the human face too)."""
    q = q or ""
    fields = fields or "title,abstract"
    gstat, obj = _srv.graph(_srv.DB, q, fields, limit, offset)
    if gstat == 400:
        detail = obj.get("detail") or obj.get("error", "bad request")
        return _err_page(400, "bad graph: %s" % detail)
    if gstat != 200:
        return _err_page(gstat, "graph unavailable (the search "
                         "companion is down or not yet poured)")
    nodes = obj.get("nodes", [])
    edges = obj.get("edges", [])
    counts = obj.get("edge_counts", {})
    svg = _graph_svg(obj)
    if nodes:
        items = "".join(
            '<li><a href="/ui/citation/%s">%s</a> '
            '<span class="count">%s &middot; degree %d</span></li>\n'
            % (_esc(n["work_id"]), _esc(n.get("title", "")),
               _esc(n.get("status", "")), n.get("degree", 0))
            for n in nodes)
        drawing = ('<figure class="graph">\n%s\n<figcaption>'
                   '<span class="gkey">cites</span> published '
                   "citation edges (cite_edge) &middot; "
                   '<span class="gkey gshared">shared descriptors</span> '
                   "inferred co-indexing (bare MeSH headings) &middot; "
                   "column labels are each work's primary MeSH "
                   "descriptor</figcaption>\n</figure>\n"
                   '<section id="results" aria-live="polite">\n'
                   "<h2>Works in the drawing</h2>\n"
                   '<p class="count">%d works drawn of %d in the '
                   "window &middot; %d edges (%d cites, %d shared-"
                   "descriptor) of %d in the window</p>\n"
                   '<ol class="gnodes">\n%s</ol>\n</section>\n'
                   % (svg, len(nodes), obj.get("total", 0),
                      len(edges),
                      counts.get("cites_rendered", 0),
                      counts.get("shared_mesh_rendered", 0),
                      counts.get("cites", 0) +
                      counts.get("shared_mesh", 0), items))
    else:
        drawing = ('<section id="results" aria-live="polite">\n'
                   "<p>No works in the window "
                   "(an honest empty, never an invented drawing).</p>"
                   "\n</section>\n")
    body = (
        '<p class="crumb"><a href="/">Home</a> / '
        '<a href="/ui/search?%s">search</a> / graph</p>\n'
        "<h1>Result graph</h1>\n"
        '<form method="get" action="/ui/graph" class="searchbox">\n'
        '<label for="gq">Search</label>\n'
        '<input type="search" id="gq" name="q" value="%s">\n'
        '<button type="submit">Draw</button>\n</form>\n'
        "%s\n"
        % (_esc(urlencode({"q": q})), _esc(q), drawing))
    return 200, _page("Result graph", body)


def author_page(normkey):
    """The AUTHOR page (Phase B, B3; the human face of
    serve.author): the name string, the controlled status, the
    disclosure box, and the works window - the reverse of the
    record page's Authors section."""
    astat, obj = _srv.author(_srv.DB, normkey)
    if astat != 200:
        return _err_page(404, "no works carry this name string "
                         "(an absent name is an empty answer)")
    esc = escape(normkey)
    body = ['<h1>%s</h1>' % esc]
    if obj["auth_id"]:
        h = obj.get("heading") or {}
        body.append(
            '<p class="auth-status">Controlled heading: '
            '<strong>%s</strong> (%s, source %s)</p>'
            % (escape(h.get("display", obj["auth_id"])),
               escape(h.get("type", "personal")),
               escape(h.get("source", ""))))
    else:
        body.append('<p class="auth-status auth-uncontrolled">'
                    'Uncontrolled: no authority record carries this '
                    'exact name string (never faked).</p>')
    body.append(
        '<div class="disclosure"><strong>About names and '
        'persons.</strong> %s %s</div>'
        % (escape(obj["disclosure"]["name"]),
           escape(obj["disclosure"]["person"])))
    body.append("<h2>Works (%d)</h2>" % obj["works_total"])
    if obj["works_total"] > obj["works_window"]:
        body.append('<p class="window-note">Showing the first %d '
                    '(the full set is a postings fact).</p>'
                    % obj["works_window"])
    body.append("<ul>")
    for w in obj["works"]:
        body.append(
            '<li><a href="/ui/citation/%s">%s</a> - %s%s</li>'
            % (escape(w["work_id"]), escape(w["work_id"]),
               escape(w["title"] or "untitled"),
               (" (%s)" % escape(w["year"])) if w["year"] else ""))
    body.append("</ul>")
    return 200, _page("Author: %s" % normkey, "".join(body))


def admin_authors_page(name):
    """The ADMIN review page (Phase B, B3; the B0 ruling's browser
    surface - DOCTRINE-SAFE v1): a lookup-driven review of one
    name string with the EXACT CLI judgment lines generated for
    copy-paste. Readers never new truth: serve cannot write
    globals; the judgment itself runs through author_merge (the
    one write path, operator + rationale mandatory). A future
    direct-write admin surface is a separate engine-side service,
    queued - not this page growing a write path."""
    import author_normkey
    body = ['<h1>Author review</h1>',
            '<form method="get" action="/ui/admin/authors">'
            '<input type="text" name="name" placeholder='
            '"Name string, as the source presents it"'
            ' value="%s" size="48"> <button>Look up</button></form>'
            % escape(name or "")]
    if not name:
        body.append('<p class="window-note">Enter a name string to '
                    'review its status and generate judgment '
                    'lines.</p>')
        return 200, _page("Author review", "".join(body))
    normkey = author_normkey.normalize(name)
    esc = escape(normkey)
    body.append("<h2>%s</h2>" % esc)
    astat, obj = _srv.author(_srv.DB, normkey)
    if astat != 200:
        body.append('<p class="auth-uncontrolled">No works carry '
                    'this string in the catalog.</p>')
        return 200, _page("Author review", "".join(body))
    body.append("<p>Works carrying the string: %d. Status: %s"
                "</p>" % (obj["works_total"],
                          "controlled (%s)" % escape(obj["auth_id"])
                          if obj["auth_id"] else
                          "UNCONTROLLED"))
    disp = escape((obj.get("heading") or {}).get(
        "display", name))
    cli = [
        "sudo lxc exec ils -- /opt/meshgraph-ils/.venv/bin/python "
        "/opt/meshgraph-ils/ils/load/author_merge.py create "
        "\"%s\" --type personal --source naco --operator mark "
        "--rationale \"...\"" % disp,
    ]
    if obj["auth_id"]:
        cli.append(
            "sudo lxc exec ils -- /opt/meshgraph-ils/.venv/bin/python "
            "/opt/meshgraph-ils/ils/load/author_merge.py link "
            "\"%s\" \"%s\" --operator mark --rationale \"...\""
            % (disp, escape(obj["auth_id"])))
    body.append("<h3>Judgment lines (fill the rationale; no "
                "rationale, no write)</h3><pre>")
    for c in cli:
        body.append(escape(c) + "\n")
    body.append("</pre>")
    return 200, _page("Author review", "".join(body))


# ---------------------------------------------------------------- router


def route_ui(segs, qs, auth_header):
    """Mirror of serve.route's dispatch for the human face.

    Returns (status, html_str) for pages, or (status, bytes, ctype) for
    static files (the serve.py patch distinguishes by tuple length).
    auth_header is accepted for signature symmetry; the patron face
    gates nothing (staff spaces stay on the JSON face).
    """
    if not segs or segs == [""]:
        return home()
    if segs[0] == "ui":
        if len(segs) >= 3 and segs[1] == "static":
            return _static("/".join(segs[2:]))
        if len(segs) == 2 and segs[1] == "about":
            return about_page()
        if len(segs) == 3 and segs[1] == "mesh":
            return mesh_page(segs[2], _one(qs, "version"))
        if len(segs) == 3 and segs[1] == "tree":
            return tree_page(segs[2], _one(qs, "version"))
        if len(segs) == 3 and segs[1] == "facet":
            return facet_page(segs[2], _one(qs, "status"),
                              _one(qs, "qual"))
        if (len(segs) == 4 and segs[1] == "facet"
                and segs[3] == "results"):
            return facet_results_partial(segs[2], _one(qs, "status"),
                                         _one(qs, "qual"))
        if len(segs) == 3 and segs[1] == "citation":
            return citation_page(segs[2], _one(qs, "meshsort"))
        if len(segs) == 3 and segs[1] == "author":
            return author_page(segs[2])
        if (len(segs) == 3 and segs[1] == "admin"
                and segs[2] == "authors"):
            return admin_authors_page(_one(qs, "name"))
        if len(segs) == 3 and segs[1] == "raw":
            return raw_page(segs[2])
        if len(segs) == 3 and segs[1] == "abstract":
            return abstract_page(segs[2])
        if len(segs) == 3 and segs[1] == "serial":
            return serial_page(segs[2])
        if len(segs) == 2 and segs[1] == "search":
            return search_page(_one(qs, "q"), _one(qs, "fields"),
                               _one(qs, "limit"), _one(qs, "offset"))
        if len(segs) == 2 and segs[1] == "graph":
            return graph_page(_one(qs, "q"), _one(qs, "fields"),
                              _one(qs, "limit"), _one(qs, "offset"))
    return _err_page(404, "not found")
