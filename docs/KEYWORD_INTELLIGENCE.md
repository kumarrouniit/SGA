# Keyword, Semantic Entity, and Topic Intelligence (M5)

M5 analyzes validated crawler and analyst/provider evidence offline. It does not
search the web, collect live SERPs, modify pages, or publish recommendations.

M10.1 adds a separate, callable v2 evidence contract without changing these
M5 endpoint, analysis, or report behaviors. See
[Advanced Keyword Research v2](./KEYWORD_RESEARCH_V2.md) for its scope,
provenance rules, and offline adapter contract.

## API

`POST /api/v1/seo/keyword-audit` accepts a strict JSON request with exactly one
of `crawl_evidence` or `crawl_request`. An optional authorized crawl uses the
existing M2 crawler enablement, approved HTTPS host, local-caller, DNS, robots,
redirect, timeout, page, and response-size protections. Offline evidence must
reference only approved Guava Trees URLs. Request bodies are limited to 10 MB
and JSON nesting to 32 levels; the request and derived candidate collections
are bounded. One keyword audit runs per process at a time. A busy request
receives HTTP 503; invalid evidence receives HTTP 422; oversized request bodies
receive HTTP 413.

Optional imported inputs include:

- `keyword_evidence`: analyst-supplied terms or provider/search-query evidence,
  with provenance, timestamps, verification status, and optional page URLs.
- `target_topics`: explicit target topics, related topics, stated business
  relevance, rationale, and optional intended intent.
- `page_topic_mappings`: M4C page-topic mappings, restricted to crawled pages.
- `page_purposes`: explicit page-purpose/intent evidence.
- `search_query_page_evidence`: provider-attributed query-to-page associations.
  It contains no invented positions, impressions, clicks, or volume.
- `entity_taxonomy`: explicit terms and aliases to classify only when observed
  in crawled page content.
- `use_model_intent_advisory`: opt-in Claude advisory for up to eight
  otherwise unknown keyword intents. Model labels never replace deterministic
  evidence or the candidate's canonical intent.

Example offline request excerpt:

```json
{
  "audited_at": "2026-10-14T12:00:00Z",
  "crawl_evidence": {
    "requested_url": "https://guavatrees.com/",
    "pages": [{
      "final_url": "https://guavatrees.com/services/tree-care",
      "requested_url": "https://guavatrees.com/services/tree-care",
      "http_status": 200,
      "page_title": "Tree Care Services",
      "meta_robots": [],
      "headings": ["Tree Care"],
      "internal_links": [],
      "outbound_links": [],
      "images": [],
      "main_text": "Our tree care service explains tree pruning.",
      "word_count": 7,
      "main_content_available": true,
      "heading_structure_available": true,
      "link_evidence_available": true,
      "fetched_at": "2026-10-14T11:00:00Z",
      "content_fingerprint": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    }],
    "failures": [],
    "request_count": 1,
    "elapsed_ms": 5,
    "completed_at": "2026-10-14T11:00:00Z"
  },
  "keyword_evidence": [{
    "keyword": "tree pruning",
    "evidence_kind": "search_query_evidence",
    "source_name": "search-console-export",
    "observed_at": "2026-10-13T12:00:00Z",
    "evidence_status": "provider_reported",
    "page_urls": ["https://guavatrees.com/services/tree-care"]
  }],
  "target_topics": [{
    "topic": "tree care",
    "related_topics": ["tree pruning"],
    "intended_intent": "informational",
    "business_relevance": "medium",
    "rationale": "Explicit analyst-supplied target topic."
  }],
  "entity_taxonomy": [
    {"label": "tree care", "category": "service"}
  ]
}
```

The actual request must include all required `PageEvidence` fields as defined
by M2. Imported page/query records are validated against the supplied crawl's
approved page set. API requests never accept local file paths.

Example validated response excerpt for the synthetic request above:

```json
{
  "audit_id": "KEYWORD-AUDIT-e724ce893ebb7262",
  "pages_analyzed": 1,
  "keyword": {
    "keyword_id": "KEYWORD-5dca955e614db3a5",
    "keyword": "tree pruning",
    "evidence_kinds": [
      "analyst_supplied",
      "provider_reported_search_query"
    ],
    "intent": "informational",
    "intent_evidence_sufficiency": "high"
  },
  "candidate_mapping": {
    "page_url": "https://guavatrees.com/services/tree-care",
    "mapping_status": "candidate",
    "relevance_evidence": [
      "main_content",
      "supplied_keyword_page_association"
    ],
    "relevance_score": 0.25,
    "intent_compatibility": "not_assessed",
    "limitation": "This is an evidence-based page relevance candidate, not a Google ranking or query-to-page ranking claim."
  },
  "semantic_entity": {
    "label": "tree care",
    "category": "service",
    "extraction_status": "observed_taxonomy_term",
    "company_claim_status": "not_inferred"
  }
}
```

Generated Markdown starts with:

```markdown
# Keyword Intelligence Opportunities

- Audit ID: `KEYWORD-AUDIT-e724ce893ebb7262`
- Pages analyzed: 1
- Candidate phrases: 7
- Topic clusters: 6

> Evidence-first analysis of supplied crawl and keyword records. No live SERP,
> search volume, CPC, ranking, traffic, or keyword-difficulty data is invented.
```

## Deterministic rules

- Phrase candidates come only from verified successful crawl page titles,
  headings, available main content, internal link anchors, explicit analyst
  records, explicit target topics, M4C mappings, and separately attributed
  search-query evidence. Duplicate normalized terms merge provenance rather
  than produce duplicate candidates.
- Intent labels are `informational`, `navigational`,
  `commercial_investigation`, `transactional`, `mixed`, and `unknown`.
  Deterministic labels use explicit target intent or bounded phrase cues.
  Ambiguous terms remain `unknown` unless the opt-in Claude advisory returns;
  advisory output never overrides the evidence-derived label.
- Clusters require at least two informative shared tokens, Jaccard similarity
  of at least 0.50, and matching deterministic intent. Single-word overlap and
  differing intent are insufficient.
- Page mapping evidence weights title, H1, headings, available main content,
  verified inbound M4B anchor labels, explicit page purpose, M4C mappings, and
  provider query-to-page associations. A mapping is a content relevance
  candidate, never an assertion of a Google ranking relationship.
- Entities are reported only when terms from an explicit analyst taxonomy are
  observed in verified crawl text/headings/anchors. Relationships report
  co-occurrence on a page only. Services, certifications, partnerships,
  technologies, and customer claims are not inferred from company identity.
- Topic gaps distinguish observed insufficient coverage, explicit candidate
  subtopics, potential missing supporting pages, further research, and
  not-assessed cases. Every gap states its evidence basis, suggested action,
  limitations, acceptance test, and approval requirement.
- Cannibalization output is an investigation candidate only, requiring a
  shared mapped topic or query and substantial page-content token overlap plus
  compatible inferred intent. Without supplied query/page records,
  search-performance cannibalization is marked unverified. Even with query/page
  records, no ranking conflict is asserted.
- Search volume, CPC, keyword difficulty, rankings, demand, traffic, and
  competitor ranking gaps are unavailable unless independently supplied in a
  future explicitly validated evidence format. M5 never fabricates these
  metrics.

## Reports

The API response can be saved as `keyword_intelligence_audit.json`. Generate or
regenerate all reports offline from that validated saved response:

```sh
uv run --locked --no-sync python scripts/generate_keyword_reports.py \
  reports/keywords/keyword_intelligence_audit.json \
  --output-dir reports/keywords
```

Outputs:

- `keyword_intelligence_audit.json`
- `KEYWORD_OPPORTUNITIES.md`
- `KEYWORD_IMPLEMENTATION_PLAN.md`
- `TOPIC_CLUSTER_PLAN.md`

Markdown strings from crawl/imported evidence are quoted and escaped. All
proposed changes require human review; no page or link is automatically
created, edited, or published.

## Benchmark and tests

The synthetic benchmark uses ten pages, 2,000 internal links, 250 imported
terms, and two taxonomy entries over 25 iterations:

```sh
uv run --locked --no-sync python scripts/benchmark_keyword_audit.py
```

It records interpreter/platform, median, P95, and peak traced Python
allocations. The run is a synthetic, single-machine observation, not a
controlled before/after result or live-site performance claim.

Measured on the development workspace with Python 3.12.11 and platform string
`macOS-10.16-x86_64-i386-64bit`: median **2938.61 ms**, P95 **3164.04 ms**,
peak traced Python allocations **24,841,130 bytes**. The runtime reported
processor string `i386`; it did not report the physical CPU model or system
RAM, so those are not treated as independently measured benchmark facts.

```sh
uv run --locked --no-sync pytest -q tests/test_keyword_audit.py
```

## Security and milestone boundary

M5 is read-only and makes no unauthorized outbound requests. Optional model
intent advice uses the same configured Claude adapter and is explicitly enabled
per request; deterministic tests do not invoke it. Crawled
and imported strings remain untrusted data. M6 is not part of this
implementation.
