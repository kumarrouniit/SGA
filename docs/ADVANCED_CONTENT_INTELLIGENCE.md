# Advanced Content Intelligence (M6)

M6 adds an evidence-first, read-only content analysis endpoint. Deterministic
analysis works offline and does not need an Anthropic credential. Optional
Claude analysis is advisory only and uses the existing `MainAgent`, deterministic
`ModelRouter`, shared `ClaudeJsonClient`, inference semaphore, budget
coordinator, provider schema conversion, and strict Pydantic validation.
M6 does not instantiate a separate SDK client.

## Request and evidence requirements

`POST /api/v1/seo/advanced-content-audit` accepts exactly one primary source:

- `crawl_evidence`: previously collected, validated `CrawlResponse` evidence;
- `crawl_request`: explicitly authorized use of the existing M2 crawler.

The crawl request path uses the same crawler enablement, local-caller,
Guava Trees host allowlist, DNS/SSRF protections, redirect controls, response
limits, and read-only GET behavior as the existing crawl-backed audit routes.
Saved evidence is analyzed without network access.

Optional validated context includes matching M2 `CrawlResponse`, M3
`TechnicalAuditResponse`, M4A `OnPageAuditResponse`, M4B `LinkAuditResponse`,
and M5 `KeywordAuditResponse`, plus human-supplied page purpose and intent,
rendered-viewport observations, snippet-format observations, bounded analytics,
first-party subject-matter evidence, and trust evidence with source, timestamp,
and approval state. Optional page-level items must reference a page in the
primary crawl. Audit URL, page identity, and relevant timestamps are checked
before evidence is combined. M4C backlink records are not accepted as evidence
of on-page content. All collections and text fields have schema bounds; the
API body is limited to 10 MB.
URL credentials in the supplied crawl evidence are rejected before evidence
integration or optional Claude analysis.

Example using a previously saved crawl response:

```sh
curl -sS http://127.0.0.1:8000/api/v1/seo/advanced-content-audit \
  -H 'Content-Type: application/json' \
  --data-binary @advanced-content-request.json
```

The request file should contain the full serialized `crawl_evidence` object
and can include explicitly supplied optional context:

```json
{
  "crawl_evidence": {
    "...": "a complete validated CrawlResponse from the existing M2 API"
  },
  "page_purposes": [],
  "viewport_evidence": [],
  "engagement_evidence": [],
  "subject_matter_evidence": [],
  "use_claude_semantics": false
}
```

The ellipsis above is explanatory, not a valid payload. The primary source
must be the complete serialized crawl object. Alternatively, a `crawl_request`
may be sent only when the existing crawler has been enabled and the existing
local-caller authorization requirements are met.

## Deterministic checks and decisions

Profiles measure supplied main-body word count, sentence count, average
sentence length, heading/H1/H2 counts, paragraph count, repeated fingerprint
groups, explicitly scoped required-topic coverage, and conservative
page-type/intent candidates. An English Flesch reading-ease estimate and a
count of sentences over 30 tokenized words are editorial cues only; syllable
counting is approximate, the score is not a quality rating, and neither
replaces human assessment. Navigation and footer content are not independently
parsed or removed: the engine analyzes only the crawler-selected `main_text`
and reports its `main_content_source`. Missing or unconfirmed extraction
provenance is reported as unavailable/partial rather than an empty page.

Findings can recommend `KEEP`, `EXPAND`, `SHORTEN`, `UPDATE`, `RESTRUCTURE`,
`CONSOLIDATE`, or `NEEDS_HUMAN_REVIEW`. `KEEP` as a completeness judgment
requires an explicitly supplied target scope with all required topics covered;
without that evidence the engine abstains to human review. No universal
word-count threshold is applied. Cross-page consolidation requires exact
supplied paragraph-fingerprint overlap and is always a human-review candidate.
M5 page/topic overlap is surfaced as a candidate, not as proof for
consolidation. The engine does not recommend URL deletion, invent redirects,
or make URL decisions.

Checks use available paragraph fingerprints, M5 topics/entities/relationships
and page mappings, heading structure, approved target intent, explicitly
supplied rendered-viewport observations, and attributable human-supplied
subject-matter/trust evidence. Snippet-format assessments distinguish supplied
observations for definitions, direct answers, Q&A, steps, lists, and comparison
tables; a question-shaped M5 term may support an answer-format review, but the
system never promises a featured snippet or ranking. A raw HTML page cannot
establish what is visible above the fold. Marketing and explicitly dated text
matches are review cues, not proof a claim is false or outdated. Unsupported
factual claims are flagged for verification rather than declared false
without sources. E-E-A-T dimensions are qualitative evidence inventories;
there is no score or ranking prediction. Interview questions and research
briefs are draft-only; human approval is required before public use, and
partial SME evidence does not suppress requests for other missing facts.

Pogo-sticking/return-to-search behavior is always `not_assessed`. Supplied
engagement metrics are reproduced with their source, units, and timestamp, but
are not treated as direct return-to-search observations. Google Search Console
data alone is not direct pogo-sticking evidence. Missing viewport or engagement
evidence is explicitly marked unavailable instead of guessed.

## Optional Claude semantics

Set `use_claude_semantics` only when an advisory is wanted and sufficiently
grounded. The agent creates a bounded package (up to ten pages, with truncated
main text and bounded headings), including aligned supplied M3/M4A/M4B/M5
evidence and optional purpose, viewport, and trust observations. It treats all
page/research content as untrusted, and routes using the existing allowlisted
router: one- or two-page content evaluation uses the Balanced task route;
three or more pages use the Complex Strategy route. This is not an extra
model-selection call. Every returned advisory must refer to supplied page URLs
and evidence-reference IDs, is draft-only, and requires human review.

If no credential is configured, the budget is exhausted, the shared inference
slot is busy, the provider times out/is unavailable, or the structured output
is invalid, the API retains deterministic findings and reports semantic
analysis as unavailable. It does not generate fabricated semantic findings.
Configured request/audit ceilings, concurrency reservations, retries,
timeouts, model capability validation, and post-response Pydantic validation
remain the responsibility of the existing Claude provider layer.

## Reports

Call `write_report_files(validated_audit, output_dir)` from
`sga.advanced_content.reports` to write:

- `advanced_content_audit.json`
- `ADVANCED_CONTENT_REPORT.md`
- `CONTENT_IMPLEMENTATION_PLAN.md`
- `EXPERT_INTERVIEW_BRIEF.md`

These are local audit artifacts only; report generation does not update a
website, CMS, repository, or deployment. Empty checks remain empty/unavailable;
the report generator does not synthesize evidence.

## Benchmark and tests

The repeatable benchmark builds synthetic `PageEvidence` and invokes only the
deterministic engine:

```sh
uv run --locked --no-sync python scripts/benchmark_advanced_content.py
uv run --locked --no-sync python scripts/benchmark_advanced_content.py --iterations 100 --pages 5
uv run --locked --no-sync python scripts/benchmark_advanced_content.py --iterations 100 --pages 10
```

It prints median and p95 wall time and peak traced Python allocations. Results
are synthetic offline measurements, not live-site performance. The current
crawl and benchmark schemas cap a run at 10 pages, so a 25-page benchmark is
not supported without changing those existing limits.

Run the offline regression suite and lint:

```sh
env -u SGA_RUN_CLAUDE_HAIKU_LIVE -u SGA_RUN_CLAUDE_INTEGRATION \
  uv run --locked --no-sync pytest -q
uv run --locked --no-sync ruff check .
```

The test network guard remains deny-by-default. No M6 test enables live
Anthropic access unless separately added to the exact-test allowlist and
explicitly authorized.

## Limitations

- Main content quality depends on the supplied crawler extraction and its
  provenance. This package does not render pages or infer hidden content.
- Intent/page-type indicators are candidates, not authoritative classifications.
- Phrase and topic matching can miss paraphrases and does not establish topical
  relevance, factuality, search demand, or competitive performance.
- Analytics and viewport inputs are supplied by the caller and are not
  independently verified.
- Human owners must validate claims, facts, business purpose, and all proposed
  changes before implementation.
- The engine makes no ranking, conversion, traffic, indexation, or user
  return-to-search claims and performs no automatic content action.
