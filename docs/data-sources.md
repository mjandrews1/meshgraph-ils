# Data sources and access points

Verified Nov 26-27, 2026. Upstream sources the meshgraph ils loaders
consume or point at: canonical access points, download cadences, and
license constraints. Mirrored from the project design notes so the repo
is self-contained.

## NLM sources

- MeSH RDF portal / identifier service: https://id.nlm.nih.gov/mesh/
  SPARQL editor and endpoint, RESTful lookup (e.g.
  https://id.nlm.nih.gov/mesh/D015242.json), full N-Triples download.
  Descriptor URIs (https://id.nlm.nih.gov/mesh/D#######) are the
  canonical identity keys for descriptor nodes.

- NLM Data Distribution program (preferred bulk-download hub):
  https://www.nlm.nih.gov/databases/download/data_distrib_main.html
  Three product families: MEDLINE/PubMed (annual baseline XML plus daily
  update files with new/revised/deleted citations), MeSH, Catalog Record
  Data.

- PubMed via E-utilities (live-verified Dec 1 2026,
  https://www.ncbi.nlm.nih.gov/books/NBK25499/): esearch retmax ceiling
  is 9,999 and PubMed history retrieval is limited to the FIRST 9,999
  records of a query (retstart > 9998 is a hard server error that comes
  back as HTTP 200 with an <ERROR> body, not a non-200 status).
  Arbitrary-size retrieval needs EDirect-style date-split batching,
  which ils/load/pubmed_loader.py implements (recursive year-range
  [pdat] buckets under the cap). Multi-date records (epub-ahead-of-
  print vs ppub year) match more than one date bucket, so bucket
  counts legitimately sum ABOVE the plain query count (MG: 18,878
  summed vs 18,578 distinct) and the loader dedupes by PMID across
  buckets. ~3 requests/second without an API key; efetch pages carry
  ReferenceList subtrees that inflate them roughly 4x versus the
  fields actually consumed.

- MeSH downloads: https://www.nlm.nih.gov/databases/download/mesh.html
  XML, MARC 21, and RDF formats. MeSH RDF is posted daily (Mon-Fri);
  XML and MARC files are posted annually; the ASCII serialization was
  discontinued in January 2026 (archives through 2025). Production-year
  DTDs are posted on the same page.

- Catalog Record Data (CatLine/SerLine upstream):
  https://www.nlm.nih.gov/databases/download/catalog.html
  Catfile, CatfilePlus, and Serfile in NLMXML, MARCXML, and MARC 21.
  Searchable via LocatorPlus / NLM Catalog. (Correction, live-verified
  Dec 1 2026: id.nlm.gov URIs appear nowhere in current catalog lease
  data, not in 024 and not in 650/651/655 $0; the 2017 technical
  bulletin placed them in $0, never 024, and current files dropped
  them. The lease-products bullet below records what the data
  actually carries.)

- Catalog lease products (live-verified Dec 1 2026:
  https://ftp.nlm.nih.gov/projects/serfilelease/ and
  https://ftp.nlm.nih.gov/projects/catpluslease/): the same catalog
  records as the download page, plus month-dated snapshots
  (serfile.YYYYMMDD.marcxml.xml; the IDXDEL delete notifications ship
  in every product's monthly). serfilebase.2026.marcxml.xml:
  625,567,286 bytes, 150,942 records, zero duplicate 001s; 022$l on
  49.1 percent, no 022 at all on 47.5 percent, 010 LCCN on 34.6
  percent; 780 fields on 42,150 records and 785 on 35,491, so
  succession is large and partly resolvable via $x and (DLC) $w.
  catplusbase1of4.2026.marcxml.xml: 1,591,516,655 bytes, 388,153
  records; leader am 82 percent / as 7 percent / aa 5.8 percent; ISBN
  on 70.3 percent, LCCN on 23.2 percent; 27,544 001s shared with
  serfile (the serials inside catplus ARE the serfile records), and
  LCCN is not a unique work key (worst LCCN repeats across 9
  records). The monthlies are mixed: 72 percent monographs plus
  999$a IDXDEL deletion stubs (753 in Nov 2026, global). The host
  honors only a leading Range (bytes=0-N), so loaders download whole
  files. With no URIs in the data, ils/load/marc_loader.py resolves
  6XX ind2=2 heading text against the loaded MeSH release via an
  in-memory preferred-term reverse map (64/65 exact hits on a live
  lookup sample; the miss was a 655 genre term).

- MEDLINE/PubMed Baseline Repository: https://mbr.nlm.nih.gov/
  Historical yearly baselines plus MeSH heading usage-history files
  (heading frequency by treecode / UMLS semantic group). Candidate priors
  for literature-based-discovery traversal weighting.

- PMC article datasets (AWS Registry of Open Data):
  https://registry.opendata.aws/ncbi-pmc/
  Full text stays out of scope for meshgraph ils; the DOI/PMCID pointer
  plus availability attribute references this dataset if selective
  task-driven retrieval is ever built.

- NLM Dataset Catalog (biomedical datasets across repositories):
  https://datasetcatalog.nlm.nih.gov/
  NLM products and services index:
  https://eresources.nlm.nih.gov/nlm_eresources/

- UMLS Knowledge Sources downloads (RxNorm, SNOMED; licence-bound):
  https://www.nlm.nih.gov/research/umls/licensedcontent/umlsknowledgesources.html

## Non-NLM sources

- medRxiv/bioRxiv preprint metadata API: https://api.biorxiv.org/
  Serves both servers (api.medrxiv.org is an alias). Endpoints:
  pubs/[server]/[interval]/[cursor] and details/[server]/...; help at
  https://api.biorxiv.org/pubs/help . There is no bulk dump; preprint
  ingestion is a date-interval crawl, which the per-source refresh
  policy must account for.

- ClinicalTrials.gov (API v2): https://clinicaltrials.gov/data-api/api
  JSON study records; bulk download guidance:
  https://clinicaltrials.gov/data-api/how-download-study-records .
  The classic site and its XML API are being migrated; check the API
  migration guide before building against legacy endpoints.

- PubChem: downloads overview
  https://pubchem.ncbi.nlm.nih.gov/docs/downloads ;
  bulk FTP https://ftp.ncbi.nlm.nih.gov/pubchem/ ;
  PubChem RDF FTP https://pubchem.ncbi.nlm.nih.gov/docs/rdf-ftp .

- ChEBI: downloads https://www.ebi.ac.uk/chebi/downloads
  OWL, OBO, SDF, flat files, and PostgreSQL dump;
  FTP https://ftp.ebi.ac.uk/pub/databases/chebi/ .

- RxNorm full release:
  https://www.nlm.nih.gov/research/umls/rxnorm/docs/rxnormfiles.html
  Pipe-delimited RRF, no MetamorphoSys; free of charge but requires a
  UTS account (credential handling per the secrets rule: machine-local,
  root-only, never in this repo). The current prescribable-content
  subset needs no login:
  https://www.nlm.nih.gov/research/umls/rxnorm/docs/prescribe.html
  Licence nuance: RxNorm alone is free; the UMLS-gated scenario is the
  combined MeSH+RxNorm+SNOMED crosswalks, and umls_active fails closed.

- Retraction Watch Database, now Crossref-operated:
  CSV in Git, updated every working day:
  https://gitlab.com/crossref/retraction-watch-data
  (retraction_watch.csv); retractions are also flagged in the Crossref
  REST API (update-type=retraction). User guide:
  https://retractionwatch.com/retraction-watch-database-user-guide/ ;
  Crossref service page:
  https://www.crossref.org/documentation/retrieve-metadata/retraction-watch/
  Note (Nov 2026): the "EMRALD" database named in older design notes has
  no findable live access point; treat RWDB via Crossref as the
  retraction source of record and RetractBase
  (https://retractbase.csic.es/) as a browsing/analysis layer.

- Crossref REST API: https://api.crossref.org/ (works, references,
  license, funding, update-type=retraction flags; the same registry
  RWDB rides). Free, no key: public pool 5 requests/s, polite pool
  (mailto parameter) 10 requests/s (limits revised Dec 1 2025). The
  metadata half of the recorded availability-attribute posture (the
  design notes source availability from Crossref/Unpaywall); recheck
  https://www.crossref.org/documentation/retrieve-metadata/rest-api/
  at slice time.

- Unpaywall: https://api.unpaywall.org/v2/<doi>?email=<contact>
  (OA status + best OA location per DOI). Free; a contact email is
  required in each request; a bulk dataset exists for larger use
  (https://unpaywall.org/products/snapshot). The availability half of
  the availability-attribute posture; license and pool etiquette
  re-verified at slice time (the per-source binding rule).

- OpenAlex: https://openalex.org/ , API https://api.openalex.org/
  (works, authors, sources, institutions, citations). All data CC0
  (https://help.openalex.org/api/ ); free, polite pool with mailto.
  Candidate for author disambiguation + citation edges (feeds the
  probabilistic-author-linking durable value directly); overlap with
  OpenCitations on citations - pick ONE citation source at slice time,
  not both.

- OpenCitations COCI (open DOI-to-DOI citations):
  https://opencitations.net/ ; SPARQL endpoint + GitHub data
  (https://github.com/opencitations/coci ). Open citations as
  first-class entities; assess against OpenAlex citations and pick one.

- Wikidata: https://www.wikidata.org/ - all structured data CC0
  (https://www.wikidata.org/wiki/Wikidata:Licensing ), SPARQL at
  https://query.wikidata.org/ . Candidate authority/join layer
  (author, series, award, work identifiers incl. OCLC/VIAF links).

- Open Library (Internet Archive): https://openlibrary.org/ - free
  no-key Books/Covers/Search APIs plus monthly bulk data dumps;
  bibliographic data CC0 (https://openlibrary.org/help/faq/using ).
  Monograph enrichment source, scoped Dec 14 2026 (local staging
  mandatory, per-request lookup rejected; covers = URL pointer +
  courtesy link-back, CC0 does not cover cover art).

- DOAB / OAPEN (open-access monograph discovery):
  https://doabooks.org/ - metadata feeds, OAI-PMH, API for libraries
  (https://doabooks.org/en/librarians/doab-metadata ). Candidate OA
  monograph source, pairs with the Open Library slice; license
  re-verified at slice time.

- VIAF: https://viaf.org/ - data under ODC-BY (attribution required,
  NOT CC0: https://www.oclc.org/developer/api/oclc-apis/viaf.en.html ).
  Candidate authority enrichment; the attribution obligation is the
  reason it ranks below the CC0 candidates. ISNI: https://isni.org/
  (public authority data; terms re-verified at slice time).

- WHO ICTRP: https://trialsearch.who.int/ (registry portal live with
  active member-registry imports). Candidate tertiary trials source;
  CTIS + CT.gov already cover the pilot's majors - assess only if
  registry-network coverage gaps matter later; API status re-verified
  at slice time (the portal has migrated before).

- ORCID: annual Public Data File (XML; licence-gated):
  https://info.orcid.org/documentation/integration-guide/working-with-bulk-data/
  Public API base: https://pub.orcid.org/ . Author-identity feature
  source for preprint linking records; check the bulk-file licence
  before any redistribution.

- ISSN / ISSN-L: portal https://portal.issn.org/ ; ISSN-L matching
  table download:
  https://www.issn.org/services/online-services/access-to-issn-l-table/
  The ISSN-L is the canonical serial-identity join key.

- LCNAF (CatLine author headings): LC Linked Data Service
  https://id.loc.gov/authorities/names.html (machine access via
  id.loc.gov).

- SemMedDB (LBD pilot foundation; semantic predications over MEDLINE,
  including NEG_PREDS/EXCLUDED for polarity):
  https://lhncbc.nlm.nih.gov/temp/SemRep_SemMedDB_SKR/SemMedDB_download.html
  (the canonical ii.nlm.nih.gov page may redirect; record the VER
  version and fetch date at load time).

- Author-ity 2018 (Torvik/Smalheiser PubMed author-disambiguation
  dataset; method reference for cross-domain author matching):
  https://databank.illinois.edu/datasets/IDB-2273402
  Illinois Data Bank, 2021 release.

## License terms

- NLM: https://www.nlm.nih.gov/databases/download.html
  No signed license agreement is needed, but use implies the NLM Terms
  and Conditions: acknowledge NLM as the source in a clear and
  conspicuous manner; do not imply NLM endorsement; when republishing or
  redistributing, maintain the most current version of the data or make
  clear that the copy may not reflect NLM's current data. Binding for any
  published or redistributed meshgraph output.

- UMLS licence sensitivity gates combined MeSH+RxNorm+SNOMED
  crosswalks; the resolver's umls_active gate fails closed without it.

- ORCID public data file and preprint APIs carry their own terms; check
  per-source license/usage terms during implementation (binding design
  requirement, not an afterthought).

## Loader impact (binding design requirements)

- Every MeSH-indexing edge stores the MeSH version it was created under;
  superseded edges are kept, historical releases retained. MeSH RDF
  moves daily while the annual XML/MARC production year is what
  year-end processing keys on; SCR records update daily in every format.
- Descriptor URIs from the MeSH RDF portal are the descriptor identity
  keys. Catalog MARC ships no URIs (corrected Dec 1 2026, see the
  catalog bullets under NLM sources), so MARC-sourced headings resolve
  to DUIs against the loaded MeSH release at load time.
- Per-source refresh policy and as-of timestamps are design requirements
  (MeSH RDF daily, PubMed daily updates, MARC slow, preprints crawled by
  date interval, RWDB CSV every working day).
- Retraction edges import with source provenance (Crossref RWDB), never
  inferred; inferred/published edges stay distinguishable.

## Per-source refresh policy (item 12, live Dec 2 2026)

The operating cadence for the three loaded sources; automation lives in
the ils-infra repo (74-refresh.sh: guest crons plus a wrapper whose
evidence feeds the Prometheus freshness panel). All loads are
churn-gated re-runs: re-applying unchanged data writes nothing, so
refresh runs are safe to repeat and to schedule.

- MeSH (annual). XML/MARC production-year files post once a year; the
  daily RDF moves are not the load surface. The release-in-force gate
  (^load("mesh","release")) makes the swap procedure explicit: run
  mesh_loader against the new annual file in a maintenance window
  BEFORE the next PubMed or MARC refresh, so every catalog mesh edge
  stamped afterward carries the new release; superseded edges and
  historical releases are retained, nothing is rewritten in place.
- PubMed (weekly, Tue 03:10 UTC inside the guest). pubmed_loader
  --term re-runs the Myasthenia Gravis[MeSH Terms] subset over
  E-utilities; year-bucketed retrieval under the 9,999 cap, PMID
  dedupe across buckets, churn-gated apply. Widening --term (the
  pubmednotmedline widening) re-fetches the larger subset the same
  way; ~420 MB once, then churn-gated. Daily upstream update files
  exist but weekly cadence is the pilot subset's chosen policy.
- MARC monthlies (2nd of month, 03:40 UTC inside the guest). wget the
  dated serfile.YYYYMM01 / catplus.YYYYMM01 lease monthlies (-nc,
  idempotent), then marc_loader --source serline on serfile (leader
  ownership skips the catline records), --source catline on catplus,
  then --join-only under the item-11 policy. The recurring 753
  IDXDEL notifications per monthly feed the tombstone ledger: first
  sighting writes ^load("idxdel", c_id), repeats churn nothing,
  notifications naming never-loaded records (catplus chunks 2-4) are
  counted as deferred deletions, and a live record re-asserting a
  tombstoned c_id clears its ledger entry (revival, counted, never
  silent). Entities and edges are never mutated by the ledger.
- Shared-ISSN-L merges. The Serfile base carries serials sharing one
  022$l (base census: 158 keys, 174 records merged onto an existing
  key): one ISSN-L is one serial entity, counted in the load's WARN,
  NEVER split (a split would fork citations across two keys), and
  adjudicated offline by ils/tools/diag_shared_l.py (same-title /
  lineage-linked / anomaly) using the loader's own parse.
- Preprints and RWDB: not yet loaded; their cadences are already
  binding for future slices (preprints crawled by date interval,
  RWDB CSV every working day).
- CT.gov and RxNorm (source-audit ruling, Dec 14 2026): loaders exist
  and are tested, but both are STAGED-FILE loaders by their own
  contracts (the loader never downloads; CT.gov bulk zip and the
  licensed RxNorm full zip + SCR crosswalk are operator-staged) and
  the RxNorm full release is UTS-credential-gated besides. NEITHER
  gets an automated refresh cron: the honest cadence is a MANUAL,
  operator-staged re-load - CT.gov when a new bulk archive is worth
  loading, RxNorm when a new full release is fetched under the UTS
  account. When either is live-loaded, ^load records its release and
  a staleness rule with a generous budget (the ^load-stamp class) can
  ride a later observability apply if the PI wants it watched.
- Crossref and Unpaywall (not yet loaded; source entries added Dec 14
  2026): the availability-attribute feature requires both. PROPOSED
  cadence once loaders exist: monthly DOI-keyed re-run, churn-gated
  (the pubmed_loader contract), in a guest slot clear of the Tuesday
  and Sunday windows - final slot chosen at slice-authoring time.
  Priority: highest-value pending source work (a designed feature is
  currently sourceless).
