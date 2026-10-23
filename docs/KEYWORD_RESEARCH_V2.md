# Advanced Keyword Research v2 (M10.1)

M10.1 adds a separate, offline-only evidence contract and deterministic
compatibility adapter. It does not add an API route, change M5/M6/M7 response
models, write reports, call a provider, or change existing keyword behavior.
M5's existing lexical clusters, page mappings, intent heuristics, and report
contracts remain version 1 behavior; semantic clustering and opportunity
planning are not part of M10.1.

## Contracts

The package is `sga.keyword_research_v2`. Its public entry points are:

- `KeywordResearchV2Request` and `KeywordResearchV2Response`
- `MarketScope` and `AggregateMarketComparison`
- `ExistingAuditReference` and `RegisteredEvidenceReference`
- `adapt_keyword_research_v2`

The contract version is `2.0`; the intent vocabulary is independently
versioned as `keyword-intent-2026-10-22`. Requests require an explicit canonical
property, up to 10 authorized same-property HTTPS pages, timestamped audit
identity, explicit market/language scope, and validated source references.
The supported country set is deliberately limited to `IN`, `AE`, `SA`, `BH`,
`KW`, `OM`, and `QA`; this is not a complete ISO country registry. Region codes
are accepted only for the explicit India, UAE, and Saudi Arabia allowlists in
the schema; other country-region combinations fail closed. Language tags use
canonical BCP 47 base subtags (language, optional extlang/script/region/
variant); extensions and private-use tags are not currently supported.

Example offline adaptation:

```python
result = adapt_keyword_research_v2(
    request,
    m5=validated_m5_response,
    m6=validated_m6_response,
    m7=validated_m7_response,
    m7_request=validated_m7_request,
)
```

`m7_request` is required with an M7 response because M7 does not expose an
audit ID and its request is needed to establish competitor ownership, selected
first-party pages, and cited source scope. If the M7 request embeds M5 or M6
results, those must match the separately supplied validated responses.
M5/M6/M7 response instances are revalidated before adaptation, including to
catch invalid `model_copy(update=...)` states.

The caller's `trusted_source_references` registry must identify the exact
source record, parent audit where available, ownership, and canonical page or
competitor URL. Missing source registration means abstention; a request cannot
turn an unregistered citation into positive evidence. M6 findings are carried
only when every cited source is registered and proves the same authorized
page. Repeated M6 references with conflicting page/timestamp associations are
not merged. M7 competitor records require an exact trusted competitor-page
registration and remain competitor-owned. M7 comparison and recommendation
text is validated for source references but not copied into v2 records; this
prevents tampered interpretation text from becoming a keyword or performance
claim. M7's first-party citations are validated against its supplied request
but are not attached as field provenance to a competitor-owned record.
Supplied source intent labels, including M7's, are retained separately with
an explicit normalization status.

`KeywordResearchV2Response.model_validate()` and `model_validate_json()`
perform structural validation only; the response does not contain an
independently authenticated copy of its source registry. For authoritative
validation of a serialized response, call
`validate_keyword_research_v2_response()` with the separately retained
`KeywordResearchV2Request` and the validated M5/M6/M7 source models used to
produce it. This re-runs deterministic adaptation and compares the complete
result, including every nested field-provenance reference, value, ownership,
and scope. It does not treat registry data embedded in the response as proof.
The adapter applies this trusted-registry validation before returning an
emitted response. Authenticity of the separately supplied request, registry,
and source models remains the caller's responsibility; this contract does not
provide cryptographic signatures or authenticate a source provider.

M5 candidate page associations and existing primary/secondary mapping
observations are retained as v1-sourced mapping candidates. M10.1 neither
recalculates those roles nor treats a relevance score as a ranking. A mapping
may target any explicitly authorized page on the same property; that
recommendation is not misrepresented as the candidate's source-evidence page.

## Scope and abstention

Legacy M5/M6/M7 contracts do not provide validated market and language
segmentation. A v2 request's market selection is authorization, not evidence:
legacy observations remain unsegmented, `market_id` and `language_code` stay
unset, and completeness is partial when scoped evidence is requested. No
observations are merged across countries or languages. Aggregate market
comparison is recorded as an explicit declaration only; M10.1 calculates no
aggregate metrics.

Stale evidence is marked insufficient or omitted from current findings.
Future-dated and timezone-naive source timestamps are rejected. The adapter
does not infer a market, language, canonical page, or parent audit. It
preserves original intent labels and emits `unknown` with insufficient
evidence for unrecognized labels.

| Existing label | v2 label | Rule |
|---|---|---|
| informational | informational | Preserved |
| navigational | navigational | Preserved |
| commercial | commercial | Preserved when present in a supplied vocabulary |
| commercial_investigation | commercial_investigation | Preserved; distinct from commercial |
| transactional | transactional | Preserved |
| mixed | mixed | Preserved; never promoted |
| unknown | unknown | Preserved; never promoted |
| unrecognized | unknown | Original label is retained and confidence is insufficient |

The legacy M5 vocabulary currently has no `commercial` label. The v2
vocabulary supports it for compatible supplied inputs without changing M5.

M10.1 explicitly lists search volume, ranking position, keyword difficulty,
CPC, traffic, clicks, and conversions as unavailable. Numeric metrics or
unsupported extra fields are rejected by the strict models. No search,
ranking, traffic, or conversion claims are generated.

## Provider extension boundary

There are no GSC/SERP provider clients, credentials, authentication flows,
network calls, paid requests, or automatic query expansion in this milestone.
The schema can identify future provider observation types, but the adapter
does not ingest them.

Before a future GSC integration, require an explicitly authorized property,
read-only scope, human opt-in, narrow query/page/date filters, secure
credential handling outside reports/logs, rate and budget limits, market
coverage and timestamp provenance, and tests proving zero calls by default.
Before SERP ingestion, require an authorized provider and permitted use,
explicit country/language/device/location parameters, captured observation
time, provider attribution, request/cost ceilings, and strict market isolation.
Neither integration may silently broaden markets or invent unreturned metrics.

## Compatibility and tests

M10.1 is a callable compatibility layer only. It does not register a FastAPI
route or alter Main Agent/SEO Agent routing. Existing M5 JSON and the four M5
report filenames remain unchanged. Default audits and tests remain offline.

## M10.2 intent, relationships, clusters, and page mapping

The separate `sga.keyword_research_v2.intelligence` layer emits contract
version `2.1` without changing the M10.1 response model. Call
`analyze_keyword_research_v21()` with the original v2 request and validated
M5/M6/M7 inputs. The function adapts and context-validates the M10.1 evidence
before analysis. Validate a serialized result with
`validate_keyword_research_v21_response()` and those same independently
retained inputs; ordinary response deserialization remains structural only.

Intent assessments preserve the supplied M5 labels and their source evidence.
`commercial` is in the v2 vocabulary but M5 v1 does not currently emit it.
Mixed, unknown, conflicting, and unsegmented inputs remain uncertain.
Commercial-investigation is never converted into transactional intent.
There is no intent inference from page wording and no model/provider call, so
these assessments are not verified SERP intent. The model advisory field is
reserved and remains unset.

Relationship labels are conservative: exact Unicode/case-normalized text,
lexical token-order variants, explicitly evidenced aliases, shared-page topic
co-observation, lexical broader/narrower candidates, potentially related,
unrelated, and unknown. Only an alias cue in verified first-party source text
can establish a verified-alias relationship, and the text on both sides of the
alias cue must exactly match the candidate phrases. Shared words and token
overlap are explicitly lexical clues, not semantic understanding. Related
topics and broader/narrower candidates are not equivalent for clustering.
Evidence used for a page mapping must be registered to that exact page. Pair
comparison is capped at 20,000; verified alias evidence scanning is capped at
500 first-party source records; clusters contain at most 50 members; and each
relationship or page-mapping evidence field cites at most 100 deterministic
references, with truncation disclosed. Candidate and page-mapping limits
remain 500 and 5,000. Results are deterministically ordered; skipped
comparisons are reported. Work is count-bounded, but there is no hard
wall-clock or byte-level memory deadline.

Clusters use complete-link admission: every pair of members must have
evidence-backed exact-duplicate or verified-alias equivalence, compatible
intent, and compatible explicit scope. A transitive bridge cannot merge
otherwise unsupported pairs. Candidates can remain unclustered. Because M5
legacy records are normally market/language-unsegmented, explicit target
markets alone do not authorize cross-market cluster membership.

Page mappings preserve existing M5 role, status, relevance score, and intent
compatibility instead of replacing them, including mappings to another
authorized target page distinct from the keyword's observed source page. They
expose only canonical, authorized pages; first-party M6 page evidence and
observed anchor evidence are referenced separately and never borrowed from
another page. Missing page-purpose or anchor evidence stays unavailable.
Market/language compatibility is unknown when legacy provenance cannot
establish it. Recommendations require human review and make no ranking,
cannibalization, or geographic-targeting claim.

The fixed offline labeled-pair fixture is exposed by
`labeled_evaluation_metrics()`. It measures deterministic safe-cluster
admissions, including scope and intent conflicts, not general semantic
equivalence or live-search accuracy; see the M10.2 acceptance report for its
results and scope.

Run the focused v2 tests:

```sh
uv run --locked --no-sync pytest -q tests/test_keyword_research_v2.py
uv run --locked --no-sync pytest -q tests/test_keyword_research_v21.py
```

The v2 tests cover deterministic output, input immutability, explicit scope,
intent preservation, stale and malformed evidence, M5/M6/M7 ownership,
tampered references, limits, and legacy report-name compatibility. M10.2
tests cover intent conflicts, semantic relationship classes, complete-link
bridge prevention, market/language isolation, page-scoped evidence, bounded
evidence references, deterministic output, tampering, and the fixed labeled
pair evaluation. New provider ingestion, a v2 API endpoint, and writer plans
remain out of scope.

### M10.2.1 bounded execution and v2.2 resource reporting

The optimized alias path normalizes trusted, eligible first-party evidence once
and builds a deterministic normalized-term-pair index. It does not relax alias
matching: both sides of an explicit cue must still exactly match the two
candidate term forms, and only verified first-party records contribute.
Eligible records are considered in evidence-ID order. At most 50,000
alias-bearing text values are inspected and at most 500 eligible alias evidence
records are indexed. If a scan or evidence cap is reached, only findings
supported by the inspected records are emitted; the assessment reports
truncation and does not promote an unevaluated pair to a verified alias.

The existing `analyze_keyword_research_v21()` and its v2.1 response contract
remain available. Use the compatible resource-reporting extension
`analyze_keyword_research_v22()` to receive an explicit `resource_assessment`.
Validate serialized v2.2 results with
`validate_keyword_research_v22_response()` and the separately retained trusted
request and source models. The v2.2 extension reports:

- possible, completed, and unevaluated relationship comparisons (20,000
  comparisons maximum);
- eligible source records inspected/uninspected, accepted/omitted alias
  records, examined/omitted alias text, and alias lookup/reference work;
- cluster candidate admissions and member checks (125,000 admission and
  1,000,000 member checks maximum), including candidates not admitted after a
  work cap and explicitly flagged memberships omitted by the 50-member
  cluster-size limit;
- possible, completed, and omitted mapping opportunities (5,000 maximum) and
  mapping evidence-reference checks;
- evidence-reference entries processed, output-item count, and overall
  completeness (`complete`, `evidence_limited`, `truncated`, or
  `evidence_limited_and_truncated`).

The underlying input schemas additionally bound candidates to 500, source
evidence records to 5,000, candidate references to 100, and field-provenance
references to 100 per source record. Relationship evidence references remain
limited to 100 per relationship and mapping evidence to 100 per field. Limits
are deterministic and do not claim a universal wall-clock or process-memory
guarantee. Invalid provenance is rejected before analysis; unavailable source
evidence is reported separately; work excluded by limits is reported as
truncated; unexpected execution errors propagate rather than returning a
complete-looking result.
