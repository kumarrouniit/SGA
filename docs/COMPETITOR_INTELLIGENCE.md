# Competitor Intelligence (M7 checkpoint)

## Current scope

`POST /api/v1/seo/competitor-audit` accepts only caller-supplied records and
does not fetch the competitor URLs, query search engines, or invoke Claude.
Guava Trees evidence must contain HTTPS URLs on the existing M2 host allowlist.
Competitor evidence must use normalized HTTPS host URLs and identify the
candidate's own host. The API has the existing 10 MB request-body limit and
serializes competitor audits with a per-process concurrency slot.

Each candidate provides a business profile with service, audience, and market
terms plus evidence IDs referencing supplied competitor page records.
Qualification is deterministic: a direct competitor requires overlap across
all three dimensions; incomplete profiles abstain; partial overlap is adjacent;
and no overlap is unrelated unless the supplied business type explicitly
identifies a publisher/reference site without matching service terms. All
profile facts remain unverified caller assertions.

Only pages explicitly marked as `service` participate in the initial gap
comparison. The comparison checks exact normalized target-service phrases in
the selected Guava Trees and supplied competitor text. `OBSERVED_GAP` is
limited to inputs that claim complete crawl coverage and complete extraction;
otherwise an absent phrase is a `CANDIDATE_GAP`. These statuses do not establish
ranking impact, site-wide absence, or the need for a new page. Every gap
requires human review.

The response explicitly states that competitor sources are unverified and
that no external services were contacted. This checkpoint does not yet
implement the remaining M7 requirements: broader semantic/service comparison,
M5/M6 evidence integration, Claude routing, report generation, prioritization,
or the complete 12-skill acceptance suite. It is not M7 acceptance.

## Offline validation

```sh
uv run --locked --no-sync pytest -q tests/test_competitor_intelligence.py
uv run --locked --no-sync ruff check src/sga/competitor_intelligence src/sga/api.py tests/test_competitor_intelligence.py
```
