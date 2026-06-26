"""Entity resolution: collapse source-specific rows into canonical entities.

Raw ingestion (scrapers) keeps everything source-shaped and over-includes. This
package runs *after* ingestion to populate the canonical `companies`,
`locations`, and `projects` tables and link source rows (`permits`,
`power_plants`) to them.

Phase 0 strategy is deterministic, parcel-keyed grouping for county permits.
Fuzzy cross-source matching (permit campus <-> EIA plant <-> interconnection
queue) and LLM-assisted disambiguation are later phases that build on this.
"""
