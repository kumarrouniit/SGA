# Competitor Intelligence (M7.4 checkpoint)

## Current scope

`POST /api/v1/seo/competitor-audit` accepts only caller-supplied records and
does not fetch the competitor URLs or query search engines. Claude is not
invoked by default; optional semantic assessment requires the explicit
`use_claude_semantics: true` request flag.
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

M7.4 keeps deterministic execution as the default. Set
`use_claude_semantics: true` explicitly to request an additional advisory
assessment through `MainAgent`, the existing approved model registry/router,
the shared Anthropic client, inference slot, and audit budget. A single
qualified competitor uses the router's `content_evaluation` task (Balanced);
multiple qualified competitors use `complex_strategy` (Advanced). Tier,
effort, input/output bounds, and budget are selected by the existing router.
Unconfigured, unsupported, over-budget, busy, unavailable, timed-out,
cancelled, malformed, truncated, or evidence-invalid requests do not replace
the deterministic audit. Provider failures are reported as
`semantic_analysis_status: unavailable`; no cost is reported when none can be
reconciled. Successful responses report the route's estimated cost and the
adapter's usage-reconciled cost separately. Semantic text is a separate
advisory collection; it cannot overwrite deterministic comparisons, gap
classifications, or opportunities. Every advisory must cite known evidence,
identify a supplied qualified service page, and require human review.
Conflicting candidate-profile assertions are excluded from model context.
Competitor text stays untrusted JSON data; the system prompt explicitly rejects
embedded instructions. Long text is excerpted (at most 200 characters per page) and the complete request/schema
token bound is checked before routing. Normal tests and API requests make no
provider call unless this flag is explicitly set.

Returned advisory summaries must be continuous excerpts from cited page text
or included deterministic observations. Recommendations are selected from
fixed human-review action values, and model-generated limitations are not
treated as evidence. The finding category can still be misclassified from its
quoted context, so advisory output requires human review.

Opportunity priority is a review-order hint, not predicted impact. It uses
matching M5 topic-cluster business relevance, explicit
`opportunity_effort_evidence`, evidence completeness, and existing confidence.
High priority requires high relevance, low estimated effort, high confidence,
and complete selected Guava/competitor evidence. Medium and low use lower
explicit relevance/effort combinations while still requiring complete
evidence and at least medium confidence. Conflicting gap classifications,
unknown effort, missing/ambiguous relevance, or incomplete extraction remains
`not_prioritized`. The effort record must identify a source already present in
the audit and includes source name and timestamp; the record itself is
caller-supplied and not independently verified. Every opportunity remains
human-reviewed.

All of these observations are returned by the existing endpoint and included
in all four generated reports. Imported evidence does not authorize or trigger
another crawl or model request. Missing or incomparable dimensions are
reported as `not_assessed`.
Claude audit reservations and the audit concurrency slot are process-local.
The API holds a POSIX `flock` coordination lock for its lifespan and refuses
startup when `WEB_CONCURRENCY` or `SGA_WORKER_COUNT` specifies more than one
worker, or when another worker already holds the configured lock. This
protects one service process on a host; budget and concurrency state are not
durable or shared across hosts. Multi-process, multi-host, and filesystems
without reliable `flock` semantics remain unsupported until a durable shared
budget/concurrency coordinator is deployed. The lock file parent directory
must exist and be writable by the service user.

Set `SGA_REPORT_OUTPUT_ROOT` to an existing, protected directory before
writing reports. Call
`write_reports(audit, output_dir, approved_root=settings.report_output_root)`
to write the four deterministic JSON/Markdown deliverables; writes are
confined beneath the explicitly configured root, and the filenames remain
fixed. Markdown values are escaped; the API itself does not write reports.
The synthetic benchmark runs offline and includes supplied
M5 entity/relationship evidence, M6 snippet-format evidence, and competitor
annotations so it exercises the M7.3 paths:

```sh
uv run --locked --no-sync python scripts/benchmark_competitor_intelligence.py \
  --sessions 3 --iterations 100 --guava-pages 5 --competitors 3 \
  --competitor-pages 2 --topics 10 --mock-semantic
```

This M7.4 checkpoint adds optional router-backed semantic advisories and
evidence-aware deterministic opportunity prioritization on top of the M7.3
comparisons. Competitor annotations remain unverified supplied claims. It
does not complete M7.5 or later or constitute full M7 acceptance.

## Offline validation

```sh
uv run --locked --no-sync pytest -q tests/test_competitor_intelligence.py
uv run --locked --no-sync ruff check src/sga/agents/main_agent.py src/sga/competitor_intelligence src/sga/api.py tests/test_competitor_intelligence.py scripts/benchmark_competitor_intelligence.py
uv tool run --from pyright pyright --pythonpath .venv/bin/python src/sga/agents/main_agent.py src/sga/competitor_intelligence src/sga/api.py tests/test_competitor_intelligence.py scripts/benchmark_competitor_intelligence.py
```
