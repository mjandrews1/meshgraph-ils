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

  Scenario: As-of MeSH version query is historically correct
    Given a citation was indexed under MeSH release 2026
    When the facet is queried as-of release 2026
    Then the 2026 edge is returned
    And superseded edges are kept, not deleted

  Scenario: Indexing populations never silently mix
    Given indexed and never-indexed citations both match a facet
    When the facet is queried without an explicit status flag
    Then only the medline_indexed population is returned
