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
identifies a publisher/reference site without matching service terms. Supplied
service, audience, and market terms must appear in their cited page text;
contradictory claims force abstention. The records remain caller-supplied and
are not independently verified.

Only pages explicitly marked as `service` participate in the initial gap
comparison. The comparison checks exact normalized target-service phrases in
the selected Guava Trees and supplied competitor text. `OBSERVED_GAP` is
limited to complete crawl coverage with all successful crawl pages selected
and complete extraction; otherwise the finding is a `CANDIDATE_GAP`. A phrase
not found in competitor text becomes `NOT_ASSESSED`, not evidence of absence.
These statuses do not establish ranking impact, site-wide absence, or the need
for a new page. Every gap requires human review.

Optional M4A, M4B, M5, and M6 response evidence can be supplied. Their primary
requested URL, observation time, and page references are checked against the
same M2 crawl. M5 topic/entity records can contribute exact phrase checks;
M4A/M4B/M6 references are cited in observations. Imported evidence does not
authorize or trigger another crawl or model request. Word counts are
descriptive only and do not indicate quality. Missing or incomparable
dimensions are reported as `not_assessed`.

`write_reports(audit, output_dir)` writes the four deterministic
JSON/Markdown deliverables. Markdown values are escaped; the API itself does
not write reports. The synthetic benchmark runs offline:

```sh
uv run --locked --no-sync python scripts/benchmark_competitor_intelligence.py \
  --sessions 3 --iterations 100 --guava-pages 5 --competitors 3 \
  --competitor-pages 2 --topics 10
```

This checkpoint does not yet implement provider-backed semantic comparison,
complete content quality/E-E-A-T and snippet analysis, Claude routing, or the
complete M7 acceptance suite. It is not M7 acceptance.

## Offline validation

```sh
uv run --locked --no-sync pytest -q tests/test_competitor_intelligence.py
uv run --locked --no-sync ruff check src/sga/competitor_intelligence src/sga/api.py tests/test_competitor_intelligence.py scripts/benchmark_competitor_intelligence.py
```
