Feature: Phase 2 acceptance criteria
  The design's vertical-slice properties, one scenario each. Step
  implementations live in steps/test_acceptance_steps.py and skip (not
  fail) while their routes are still Phase-2 work: the feature file is the
  executable contract that goes green as each slice lands.

  Scenario: Rebuild reproduces projections bit-for-bit
    Given the mesh projections were rebuilt from globals
    When the rebuild runs again from the same globals
    Then the space contents are identical before and after

  Scenario: ISSN-L join never splits a serial across title changes
    Given a serial changed title while its ISSN-L stayed stable
    When the serial is fetched by ISSN-L
    Then one serial is returned with both titles in succession order

  Scenario: Conflicted ISSN-L surfaces every claimant, never hides one
    Given a serial key carries explicit conflict evidence
    When the conflicted serial is fetched by its key
    Then every distinct-title claimant of the key is listed in the answer

  Scenario: As-of MeSH version query is historically correct
    Given a citation was indexed under MeSH release 2026
    When the facet is queried as-of release 2026
    Then the 2026 edge is returned
    And superseded edges are kept, not deleted

  Scenario: Indexing populations never silently mix
    Given indexed and never-indexed citations both match a facet
    When the facet is queried without an explicit status flag
    Then only the indexed population is returned
    And every result carries its indexing status

  Scenario: Qualifier facet narrows to the works carrying the refinement
    Given a work carries a qualifier refinement under MeSH release 2026
    When the facet is queried with that qualifier filter
    Then only works carrying the refinement at that version are returned

  Scenario: Qualifier facet rejects malformed qualifiers
    Given a work carries a qualifier refinement under MeSH release 2026
    When the facet is queried with a malformed qualifier
    Then the request is rejected as a bad qualifier

  Scenario: Tree browse answers the descriptor hierarchy as-of a version
    Given a loaded descriptor carries a tree number under the release in force
    When the tree is browsed at that tree number
    Then the descriptor is in the subtree answer at that version

  Scenario: Contested raw form lists both claimants on the redirect path
    Given a raw ISSN form carries explicit form-conflict evidence
    When the serial is fetched by that raw form
    Then every claimant of the form is listed in the answer
    And the served serial is among the listed claimants

  # Engine layer (Gherkin promotion, Dec 1 2026): the same properties
  # verified directly against the live globals through the conftest
  # engine fixtures (ydb/tnt/mumps). These go green as their slices land
  # (rebuild identity, serial succession + citation join, version-stamped
  # mesh edges, and the indexing-status partition are all live after the
  # MARC loader slice); the scenarios above stay patron-route-bound and
  # go green at the serving slice.

  Scenario: Engine: rebuild reproduces projections bit-for-bit
    Given the mesh projection space is populated and matches the globals
    When the rebuild pass runs again over the live globals
    Then the projection space is unchanged by the second rebuild

  Scenario: Engine: ISSN-L join never splits a serial across title changes
    Given a loaded serial has a resolved succession edge to a successor
    And the serial's raw ISSN variants redirect to its own key
    When a joined PubMed citation is resolved through the redirect map
    Then every ISSN evidence form of the citation resolves to the one serial key
    And every joined citation names a loaded serial
    And every joined citation's serial is re-derivable from the persistent globals
    And the successor title is loaded in succession order

  Scenario: Engine: as-of MeSH version query is historically correct
    Given a citation was indexed under the release in force
    When its mesh edge is read as-of that release
    Then the edge is returned with the indexing status it was written with
    And edges from every indexing source coexist under the same version

  Scenario: Engine: indexing populations never silently mix
    Given indexed and never-indexed citation populations both exist in the corpus
    When works are partitioned by mesh-edge presence and indexing status
    Then every edge-bearing citation's status value rides its edges
    And never-indexed citations carry no mesh edges
