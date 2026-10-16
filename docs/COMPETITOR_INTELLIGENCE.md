# Competitor Intelligence (M7.3 checkpoint)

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

Only pages explicitly marked as `service` participate in page comparisons.
The engine records comparable page purpose, heading structure, intent, supplied
technical topics, examples, calls to action, text extent, content freshness,
and completeness only when the corresponding evidence exists. Exact normalized
target-service phrases are compared against selected Guava Trees and supplied
competitor text. `OBSERVED_GAP` is limited to complete crawl coverage with all
successful crawl pages selected and complete extraction; otherwise the
finding is a `CANDIDATE_GAP`. A phrase not found in competitor text becomes
`NOT_ASSESSED`, not evidence of absence. These observations do not establish
ranking impact, site-wide absence, or the need for a new page. Every gap
requires human review, and content length is descriptive rather than a proxy
for quality.

Optional M4A, M4B, M5, and M6 response evidence can be supplied. Their primary
requested URL, observation time, page references, and M6 topic-profile
consistency are checked against the same M2 crawl. M5 topic/entity records can
contribute exact phrase checks; M4A/M4B/M6 references are cited in
observations. M6-derived readability, repetition, generic-language, claim
review, and topic-coverage cues are descriptive and do not produce a quality
score or establish that a claim is false. Missing comparable M6 profiles are
reported as `not_assessed`.

Caller-supplied trust assertions (firsthand experience, expertise, attribution,
company transparency, source credibility, claim support, credentials, or case
studies) are never independently verified. They require independent review;
their absence from a supplied page does not establish their absence across a
competitor's site. No E-E-A-T score is produced. Target-query intent records
are compared with explicit M4A target-intent evidence (or high-confidence M6
intent evidence) and supplied competitor page intent. Mismatches are
investigation candidates only; the comparison does not infer SERP ownership,
click behavior, or conversions. Mixed or unknown intent remains limited to
the supplied classifications.

M7.3 adds bounded semantic observations only where caller-provided competitor
annotations map to M5 taxonomy entities whose labels or aliases were observed
in the supplied Guava Trees crawl. M5 page-topic mappings and topic clusters
are cited as scope/context, not treated as demand or ranking evidence. M5
`co_observed_on_page` relationships can support candidate observations only;
co-observation does not establish synonymy, hierarchy, causation, or a general
semantic relation. Unsupported taxonomy terms are rejected, and missing M5
evidence produces no inferred semantic relationship.

Semantic gaps are `OBSERVED_GAP` only when a corresponding M5 record explicitly
reports insufficient coverage, the Guava crawl is marked complete, every
successful crawl page is selected, all selected page content is available,
the M5 gap's page scope is within the selected pages, and competitor extraction
is complete. Otherwise supported mappings can be candidates or `NOT_ASSESSED`.
All findings are confined to those supplied page scopes. Opportunities are
human-review research candidates, not automatic publication instructions.
Relationship observations are bounded to ten per supplied competitor page;
the request accepts at most 200 competitor entity annotations and 200 snippet
annotations across the audit.

M6 snippet-format evidence is compared with supplied competitor format
annotations only when an M5 or explicit target query matches and usable M6
evidence exists. The comparison concerns content formats (definition,
direct-answer, Q&A, numbered steps, list, or comparison table); it does not
claim Google featured-snippet ownership, eligibility, or acquisition.
Differing formats can produce a low-confidence, human-reviewed content
structure candidate. When caller-supplied competitor records include
firsthand-experience, expertise, case-study, or credential evidence and M6 has
a corresponding Guava assessment, a separate low-confidence candidate may
suggest internal subject-matter research or approved first-party evidence
collection. Those records are not verified and are not claims of competitor
superiority. Supplied competitor examples can create an insufficient-evidence
research candidate only when comparable Guava page content is available.
Comparable use-case inventories are not derived from free text; relative
use-case coverage remains unassessed without structured matching evidence.

All of these observations are returned by the existing endpoint and included
in all four generated reports. Imported evidence does not authorize or trigger
another crawl or model request. Missing or incomparable dimensions are
reported as `not_assessed`.

`write_reports(audit, output_dir)` writes the four deterministic
JSON/Markdown deliverables. Markdown values are escaped; the API itself does
not write reports. The synthetic benchmark runs offline and includes supplied
M5 entity/relationship evidence, M6 snippet-format evidence, and competitor
annotations so it exercises the M7.3 paths:

```sh
uv run --locked --no-sync python scripts/benchmark_competitor_intelligence.py \
  --sessions 3 --iterations 100 --guava-pages 5 --competitors 3 \
  --competitor-pages 2 --topics 10
```

This M7.3 checkpoint adds deterministic M5-taxonomy-grounded entity and topic
comparisons and M6-backed content-format comparisons. Competitor annotations
remain unverified supplied claims. It does not complete M7.4 or later or
constitute full M7 acceptance.

## Offline validation

```sh
uv run --locked --no-sync pytest -q tests/test_competitor_intelligence.py
uv run --locked --no-sync ruff check src/sga/competitor_intelligence src/sga/api.py tests/test_competitor_intelligence.py scripts/benchmark_competitor_intelligence.py
uv tool run --from pyright pyright --pythonpath .venv/bin/python src/sga/competitor_intelligence src/sga/advanced_content/engine.py tests/test_competitor_intelligence.py
```
