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
recalculates those roles nor treats a relevance score as a ranking.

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

Run the focused v2 tests:

```sh
uv run --locked --no-sync pytest -q tests/test_keyword_research_v2.py
```

The v2 tests cover deterministic output, input immutability, explicit scope,
intent preservation, stale and malformed evidence, M5/M6/M7 ownership,
tampered references, limits, and legacy report-name compatibility. M10.2
clustering, new provider ingestion, a v2 API endpoint, and writer plans remain
out of scope.
