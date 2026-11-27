# NLM bulk data access points

Verified Nov 27, 2026. Upstream NLM sources the meshgraph ils loaders
consume or point at. Mirrored from the project design notes so the repo
is self-contained.

## Access points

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

- MeSH downloads: https://www.nlm.nih.gov/databases/download/mesh.html
  XML, MARC 21, and RDF formats. MeSH RDF is posted daily (Mon-Fri);
  XML and MARC files are posted annually; the ASCII serialization was
  discontinued in January 2026 (archives through 2025). Production-year
  DTDs are posted on the same page.

- Catalog Record Data (CatLine/SerLine upstream):
  https://www.nlm.nih.gov/databases/download/catalog.html
  Catfile, CatfilePlus, and Serfile in NLMXML, MARCXML, and MARC 21.
  Searchable via LocatorPlus / NLM Catalog. Since the 2021 MARC
  republishing, the MeSH RDF URI rides in the 024 field of MeSH MARC
  records, so MARC-sourced records can key on descriptor URIs directly.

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

## License terms

https://www.nlm.nih.gov/databases/download.html
No signed license agreement is needed, but use implies the NLM Terms and
Conditions: acknowledge NLM as the source in a clear and conspicuous
manner; do not imply NLM endorsement; when republishing or
redistributing, maintain the most current version of the data or make
clear that the copy may not reflect NLM's current data. Binding for any
published or redistributed meshgraph output.

## Loader impact (binding design requirements)

- Every MeSH-indexing edge stores the MeSH version it was created under;
  superseded edges are kept, historical releases retained. MeSH RDF
  moves daily while the annual XML/MARC production year is what year-end
  processing keys on; SCR records update daily in every format.
- Descriptor URIs from the MeSH RDF portal are the descriptor identity
  keys; the MARC 024 embedding gives MARC-sourced records the same key.
- Per-source refresh policy and as-of timestamps are design requirements,
  not afterthoughts (MeSH RDF daily, PubMed daily updates, MARC slow).
- UMLS licence sensitivity gates combined MeSH+RxNorm+SNOMED
  crosswalks; the resolver's umls_active gate fails closed without it.
