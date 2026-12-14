# Guava Trees Agentic SEO System (SGA)

Private Mac deployment and the integrated deterministic crawl-to-report
workflow are documented in [PRIVATE_MAC_DEPLOYMENT.md](docs/PRIVATE_MAC_DEPLOYMENT.md).
`POST /api/v1/seo/audit` combines technical, on-page, internal-link, and keyword
analysis over one crawl or saved evidence. It requires authentication/property
authorization and does not call Claude. Open `/` for the authenticated browser
dashboard. Dashboard audits use `/api/v1/audit-runs` to persist property-scoped
history and JSON reports in PostgreSQL; interrupted runs remain visible after
restart. See [dashboard and history](docs/DASHBOARD_AND_HISTORY.md).

SGA is a read-only FastAPI service that analyzes SEO evidence explicitly
supplied by the caller. The LangGraph main agent selects a configured Claude
tier deterministically; the SEO agent requests schema-constrained JSON and
validates it before responding. Claude inference is optional and requires an
explicit API key. Deterministic SEO audits and health checks run offline.

The optional crawler is disabled by default and, when deliberately enabled,
only fetches read-only pages from explicitly authorized Guava Trees hosts for
local callers. The service does not modify a site or CMS, publish content,
perform outreach, or make external AI/API calls unless a caller explicitly
opts into Claude inference. Submitted page text is untrusted input and is not
followed as instructions. SEO findings must reference evidence fields supplied
in the request.

## Requirements

- Python 3.12+
- `uv`
- An Anthropic API key only when Claude-backed analysis is wanted

## Configuration

Copy `.env.example` to `.env` to override defaults:

```sh
cp .env.example .env
```

Supported settings use the `SGA_` prefix:

| Setting | Default | Description |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` or `SGA_ANTHROPIC_API_KEY` | unset | Enables paid Claude inference; not needed for startup or offline audits |
| `SGA_REPORT_OUTPUT_ROOT` | unset | Approved root for local competitor and opt-in performance evidence reports; create the directory before writing reports |
| `SGA_WORKER_COUNT` | `1` | Must remain `1` while budget reservations are process-local |
| `SGA_COORDINATION_LOCK_FILE` | `/tmp/sga-agentic-seo.lock` | POSIX lock held for the API lifespan to reject a competing service worker |
| `SGA_CLAUDE_FAST_MODEL` | `claude-haiku-5-5` | Fast tier for simple classification and keyword intent |
| `SGA_CLAUDE_BALANCED_MODEL` | `claude-sonnet-5-5` | Balanced tier for content evaluation |
| `SGA_CLAUDE_ADVANCED_MODEL` | `claude-opus-5-5` | Advanced tier for complex strategy |
| `SGA_CLAUDE_API_TIMEOUT_SECONDS` | `30` | Bounded request timeout (maximum 120) |
| `SGA_CLAUDE_MAX_OUTPUT_TOKENS` | `1024` | Response token budget (maximum 8192) |
| `SGA_CLAUDE_MAX_INPUT_TOKENS` | `32000` | Estimated input ceiling (maximum 128000) |
| `SGA_CLAUDE_MAX_RETRIES` | `2` | Bounded transient-failure retries (maximum 3) |
| `SGA_CLAUDE_REQUEST_COST_LIMIT_USD` | `0.10` | Request cost guard; tier-specific limits also apply |
| `SGA_CLAUDE_AUDIT_COST_LIMIT_USD` | `0.50` | Aggregate audit and escalation cost guard |
| `SGA_CLAUDE_FAST_CACHE_WRITE_1H_USD_PER_MILLION` | `0.20` | Haiku 5.5 one-hour prompt-cache creation price |
| `SGA_CLAUDE_BALANCED_CACHE_WRITE_1H_USD_PER_MILLION` | `4.0` | Sonnet 5.5 one-hour prompt-cache creation price |
| `SGA_CLAUDE_ADVANCED_CACHE_WRITE_1H_USD_PER_MILLION` | `8.0` | Opus 5.5 one-hour prompt-cache creation price |
| `SGA_CLAUDE_FAST_LARGE_INPUT_USD_PER_MILLION` | `0.50` | Haiku 5.5 input price for prompts above 100K tokens |
| `SGA_CRAWLER_ENABLED` | `false` | Explicitly enable the local-only read-only crawl API |
| `SGA_CRAWLER_TIMEOUT_SECONDS` | `10` | Per-request timeout (maximum 30 seconds) |
| `SGA_CRAWLER_TOTAL_TIMEOUT_SECONDS` | `60` | Total crawl timeout (maximum 120 seconds) |
| `SGA_CRAWLER_MAX_RESPONSE_BYTES` | `1000000` | Maximum bytes read for each page |
| `SGA_CRAWLER_CACHE_TTL_SECONDS` | `60` | Bounded in-memory cache TTL; `0` disables cache |
| `SGA_CRAWLER_USER_AGENT` | `SGAReadOnlyCrawler/1.0 (+https://guavatrees.com/robots)` | Descriptive user agent used for robots rules |

The router accepts only the versioned Claude IDs and capabilities documented
in [the routing policy](docs/MODEL_ROUTING_POLICY.md); arbitrary environment
values do not approve new models. Cost ceilings are enforced before dispatch,
including the global request limit, and shared reservations prevent overlapping
audits from overspending. Token preflight uses all request content and a
conservative local bound; it makes no token-count API call. Usage-based costs
are estimates, not actual billed amounts. Review current Anthropic pricing and
configure tier-specific prices. Keep keys in an untracked local `.env` file or
secret manager, never in URLs or logs. A Claude API call occurs only for
endpoints/tasks that explicitly need model analysis and only when a key is
configured.

Budget reservations and inference concurrency are process-local. The API
holds the configured POSIX coordination lock for its lifespan and rejects a
second worker using the same lock file; `WEB_CONCURRENCY` must also be unset or
`1`. Run one service process only. Multi-process, multi-host, and deployments
whose storage does not provide reliable `flock` semantics require a durable
shared coordinator and are not supported. The lock file's parent directory
must already exist. `SGA_REPORT_OUTPUT_ROOT` is required when writing local
competitor reports; create and protect that directory before use. Report
destinations are confined to this root and the four report filenames are
fixed.

## Start the API

From the repository root:

```sh
uv run uvicorn sga.main:app --host 127.0.0.1 --port 8000 \
  --workers 1 --no-proxy-headers
```

The API documentation is available at `http://127.0.0.1:8000/docs`.

## Endpoints

### Liveness

```sh
curl -i http://127.0.0.1:8000/health
```

This endpoint does not make an inference request.

### System status

```sh
curl -i http://127.0.0.1:8000/api/v1/system/status
```

The response reports application liveness and whether a Claude key is
configured. It makes no Anthropic request and exposes no credential.

### SEO analysis

Only the evidence provided in the request is analyzed; this endpoint does not
fetch the URL.

```sh
curl -i http://127.0.0.1:8000/api/v1/seo/analyze \
  -H 'Content-Type: application/json' \
  -d '{
    "url": "https://example.com/services",
    "http_status": 404,
    "page_title": "Services"
  }'
```

The response echoes the URL and supplied evidence alongside validated findings
and recommendations, confidence, and limitations. A 404 observation
does not imply whether that URL is intended to exist; supplied 404/5xx
observations are handled deterministically without inference. Semantic analysis
requires an Anthropic key. Invalid requests return `422`, unavailable Claude
service returns `503`, inference timeouts return `504`, and invalid or
unsupported model output returns `502`.

### Offline performance evidence audit

`POST /api/v1/seo/performance-evidence-audit` processes saved Lighthouse,
PageSpeed Insights, and CrUX JSON supplied in the request. It uses the M2 URL
authorization rules, performs no crawl or external fetch, and makes no Claude
request. Field CrUX and Lighthouse lab observations remain separate; origin
metrics are never substituted for page metrics. Report files are optional and
require the configured `SGA_REPORT_OUTPUT_ROOT`. See the [M9.0 performance
evidence guide](docs/M9_PERFORMANCE_EVIDENCE.md) for the contract, thresholds,
limits, and offline benchmark.

### Read-only website crawl (opt-in)

The crawler is disabled by default. To enable it for a local development run,
set `SGA_CRAWLER_ENABLED=true`. The endpoint independently checks that the
direct TCP caller is loopback; forwarded-IP headers are rejected, and the
example server command disables proxy-header rewriting. Only HTTPS URLs on
`guavatrees.com` or `www.guavatrees.com` are accepted.

```sh
SGA_CRAWLER_ENABLED=true uv run uvicorn sga.main:app \
  --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers

curl -i http://127.0.0.1:8000/api/v1/crawl \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://guavatrees.com/","max_pages":10,"max_depth":1}'
```

`POST /api/v1/crawl` returns deterministic page evidence (status, metadata,
headings, canonical and robots directives, classified links, image alt text,
main text, word count, main-content source, bounded paragraph fingerprints and
excerpts, fetch timestamp, and content fingerprint), plus partial failures,
request count, and elapsed time. The crawl is capped at 10 pages,
depth 2, 2 concurrent requests, 1 MB per response by default, 10 seconds per
request, and 60 seconds overall. Crawling does not initialize or call Claude.
Disabled crawling returns `404`; non-loopback callers receive `403`; invalid
URLs receive `422`. Response-level fetch failures are listed explicitly in
the response.

The crawler validates every DNS answer and connects to the validated IP
instead of resolving the hostname again at socket-connect time. It disables
environment proxies, follows redirects manually with validation at every
hop, uses GET only, sends no authorization or cookies, and checks robots rules
before fetching pages. See [crawler security boundaries](docs/CRAWLER_SECURITY.md)
before enabling it. Do not expose the API publicly or enable crawling without
explicit authorization.

### Deterministic technical SEO audit

`POST /api/v1/seo/technical-audit` analyzes supplied M2 evidence without
calling Claude or accessing a website:

```sh
curl -i http://127.0.0.1:8000/api/v1/seo/technical-audit \
  -H 'Content-Type: application/json' \
  -d '{
    "crawl_evidence": {
      "requested_url": "https://guavatrees.com/",
      "pages": [],
      "failures": [],
      "request_count": 0,
      "elapsed_ms": 0,
      "completed_at": "2026-10-13T10:00:00Z"
    }
  }'
```

Alternatively, pass `{"crawl_request":{"url":"https://guavatrees.com/"}}` to
collect and audit in one request. This collection path works only when
`SGA_CRAWLER_ENABLED=true` and the direct caller is loopback; it uses the
existing M2 URL, DNS-pinning, robots, proxy, redirect, and request-limit
controls. It is opt-in and never runs automatically. Evidence-only audits
accept at most 10 pages and are bounded by the M2 evidence schema.

The response includes stable audit and issue IDs, verified/advisory/unverified
status, priority and rationale, supporting evidence, recommendation,
confidence, evidence timestamp, limitations, acceptance test, and checks
unavailable from the supplied evidence. Since M2 does not return robots.txt
contents or sitemap coverage, these are explicitly marked unavailable; no
Google indexing or selected-canonical status is inferred.

### Deterministic on-page content audit (M4A)

`POST /api/v1/seo/onpage-audit` analyzes validated M2 crawl evidence without
network access or an LLM. Supply exactly one of `crawl_evidence` or
`crawl_request`. Evidence-only use is available regardless of crawler settings;
the optional crawl path requires `SGA_CRAWLER_ENABLED=true` and a loopback
caller, and uses the existing crawler security controls.

```sh
curl -i http://127.0.0.1:8000/api/v1/seo/onpage-audit \
  -H 'Content-Type: application/json' \
  -d '{
    "crawl_evidence": {
      "requested_url": "https://guavatrees.com/",
      "pages": [],
      "failures": [],
      "request_count": 0,
      "elapsed_ms": 0
    },
    "target_keywords": ["tree care"],
    "target_intent": "commercial",
    "page_goal": "lead_generation",
    "minimum_word_count": 100,
    "maximum_average_sentence_words": 35,
    "keyword_repetition_review_ratio": 0.08
  }'
```

The audit reports deterministic page statistics, evidence-qualified findings,
exact and Unicode-normalized target keyword matches, optional target-intent
indicator comparisons, and unavailable checks. Word-count, sentence-length,
keyword-repetition, and content alignment results are review heuristics, not
ranking rules. Without a supplied target intent, intent status is
`not_assessed`; no live SERP intent, rankings, traffic, or keyword metrics are
inferred.

Generate `onpage_seo_audit.json`, `ONPAGE_SEO_REPORT.md`, and
`ONPAGE_IMPLEMENTATION_PLAN.md` from a saved M2 response:

```sh
uv run python scripts/generate_onpage_seo_reports.py crawl-evidence.json \
  --keyword "tree care" --target-intent commercial \
  --page-goal lead_generation --output-dir reports/onpage-audit
```

Run the synthetic, offline performance benchmark:

```sh
uv run python scripts/benchmark_onpage_audit.py
```

Detailed rules, evidence requirements, thresholds, security boundaries,
reports, and the synthetic benchmark measurement are documented in
[ONPAGE_SEO_AUDIT.md](docs/ONPAGE_SEO_AUDIT.md).

### Deterministic internal-link intelligence (M4B)

`POST /api/v1/seo/link-audit` builds a verified internal-link graph and
classifies anchor evidence without network or LLM access in offline mode.
It supports M2's existing optional, authorized crawler path and emits
evidence-backed recommendations only. See
[INTERNAL_LINK_INTELLIGENCE.md](docs/INTERNAL_LINK_INTELLIGENCE.md) for the
request contract, link rules, security limits, saved-evidence report command,
and synthetic benchmark.

### External backlink intelligence (M4C)

`POST /api/v1/seo/backlink-audit` analyzes JSON-validated backlink evidence
offline. The local report tool also imports strict JSON or CSV exports; it
does not expose filesystem paths through the API or fetch external sources.
Destination URLs must use the explicitly configured subset of M2's approved
Guava Trees HTTPS hosts. Provider-reported evidence is not independently
verified unless separate verification evidence is submitted. Competitor
records are separately attributed evidence and do not grant crawler access.

```sh
curl -i http://127.0.0.1:8000/api/v1/seo/backlink-audit \
  -H 'Content-Type: application/json' \
  -d '{
    "audited_at": "2026-10-14T12:00:00Z",
    "observations": [{
      "source_page_url": "https://news.example.com/tree-guide",
      "destination_url": "https://guavatrees.com/tree-care",
      "anchor_text": "tree care",
      "rel_attributes": ["nofollow"],
      "observation_timestamp": "2026-10-13T12:00:00Z",
      "provider_name": "manual-review",
      "data_origin": "manual_submission",
      "import_timestamp": "2026-10-14T10:00:00Z"
    }]
  }'
```

Generate the three reports from an explicitly selected local JSON or CSV file:

```sh
uv run python scripts/generate_backlink_reports.py provider-export.csv \
  --audited-at 2026-10-14T12:00:00+00:00 \
  --import-timestamp 2026-10-14T10:00:00+00:00 \
  --output-dir reports/backlinks
```

Run M4C focused tests and its offline benchmark:

```sh
uv run --locked --no-sync pytest -q tests/test_backlink_audit.py
uv run --locked --no-sync python scripts/benchmark_backlink_audit.py
```

All campaigns are evidence-backed briefs or clearly labeled generic research
templates. Guest-post and outreach materials remain drafts for human review;
the system never buys, places, publishes, or submits backlinks. See
[BACKLINK_INTELLIGENCE.md](docs/BACKLINK_INTELLIGENCE.md) for evidence states,
snapshot semantics, importing rules, report details, and limitations.

### Keyword and semantic intelligence (M5)

`POST /api/v1/seo/keyword-audit` provides offline keyword discovery, intent
classification, page mapping, taxonomy-grounded entities, topic planning, and
conservative cannibalization candidates from validated crawl and supplied
evidence. It does not invent search metrics or ranking relationships. Optional
Claude intent advice is explicitly enabled per request and cannot
override deterministic evidence. All recommendations are read-only and require
human approval.

See [KEYWORD_INTELLIGENCE.md](docs/KEYWORD_INTELLIGENCE.md) for the request
contract, classifications, report generation, security limits, and synthetic
benchmark. Run M5 tests and its offline benchmark with:

```sh
uv run --locked --no-sync pytest -q tests/test_keyword_audit.py
uv run --locked --no-sync python scripts/benchmark_keyword_audit.py
```

### Advanced content intelligence (M6)

`POST /api/v1/seo/advanced-content-audit` analyzes saved M2 crawl evidence
offline, or can use the existing crawler only when its established opt-in and
local-caller restrictions are met. Deterministic findings and checks unavailable
from supplied evidence are returned without Claude. Matching M3, M4A, M4B and
M5 evidence plus validated purpose, rendered-viewport, snippet, trust and
first-party evidence can enrich the read-only analysis; M4C backlink evidence
is not treated as on-page proof. Optional Claude semantics are per-request,
advisory-only, and routed through the existing provider and budget controls.
Consolidation candidates require exact paragraph-fingerprint overlap and human
review; the endpoint does not make URL or publishing changes.

See [ADVANCED_CONTENT_INTELLIGENCE.md](docs/ADVANCED_CONTENT_INTELLIGENCE.md)
for request and evidence requirements, interpretation limits, report
generation, and the synthetic offline benchmark. Run its focused tests and
benchmark with:

```sh
uv run --locked --no-sync pytest -q tests/test_advanced_content.py
uv run --locked --no-sync python scripts/benchmark_advanced_content.py --iterations 100 --pages 5
uv run --locked --no-sync python scripts/benchmark_advanced_content.py --iterations 100 --pages 10
```

The benchmark is synthetic and offline; 25-page inputs exceed the current
10-page crawl/schema limit.

### Competitor intelligence (M7 checkpoint)

`POST /api/v1/seo/competitor-audit` is an offline, read-only checkpoint for
qualifying supplied competitor profiles and comparing explicit target-service
terms, page structure, M6 content cues, qualitative trust assertions, and
target-query intent against selected saved crawl pages. Validated M4A/M4B/M5/M6
result evidence may be attached. It does not fetch competitor URLs, search the
web, or invoke Claude by default. Optional semantic advisories require the
explicit `use_claude_semantics: true` request field and use the existing
approved router and shared in-process budget coordinator. Competitor profile,
page, and trust records are caller-supplied and not independently verified;
findings are limited to supplied evidence and require human review. Budget
reservations are process-local, so multi-worker deployments require a durable
shared coordinator for deployment-wide limits.

See [COMPETITOR_INTELLIGENCE.md](docs/COMPETITOR_INTELLIGENCE.md) for the
supported request fields and limitations. Run its tests with:

```sh
uv run --locked --no-sync pytest -q tests/test_competitor_intelligence.py
uv run --locked --no-sync python scripts/benchmark_competitor_intelligence.py --sessions 3 --iterations 100
```

### Structured data intelligence (M8.3)

`POST /api/v1/seo/structured-data-audit` analyzes saved M2 evidence offline by
default. It extracts only bounded JSON-LD, Microdata and supported RDFa
fragments; it does not retain full HTML, fetch URLs or contexts, execute markup,
or call Claude. M8.1 adds a versioned Schema.org subset plus a separate dated
Google Search feature-policy registry; M8.2 adds property-level consistency
assessments against supplied M2 title, text, heading, link, image and metadata
evidence. A `supported` status means a supplied observation matched, not that a
business or editorial fact was independently verified. Unknown extensions
remain unvalidated rather than rejected, and Google results are not an
eligibility or display guarantee. A crawl request remains subject to the
existing opt-in crawler security controls. Recommendations require human
review. Optional saved M4A/M6 audit responses must match the supplied crawl's
scope and timestamps; their references are advisory and do not independently
verify claims. M8.3 adds explicit `use_claude_semantics: true` opt-in through
the Main Agent and existing approved Claude router; the default remains
deterministic with zero model calls. Semantic output is separately reported,
page/entity-scoped to cited evidence, advisory-only, and fails back to
deterministic findings when unavailable or invalid. It requires the existing
single-worker deployment restriction because budgets are process-local.

The audit can be reported locally beneath the configured
`SGA_REPORT_OUTPUT_ROOT` with `sga.structured_data.reports.write_reports`.
Reports are confined to the approved root and use fixed filenames. See
[STRUCTURED_DATA_INTELLIGENCE.md](docs/STRUCTURED_DATA_INTELLIGENCE.md) for
supported syntax, claim-assessment semantics, optional semantic routing,
versioned vocabulary and Google policy sources, limits, and interpretation
boundaries.

```sh
uv run --locked --no-sync pytest -q tests/test_structured_data.py
uv run --locked --no-sync pytest -q tests/test_structured_data_agent.py
uv run --locked --no-sync python scripts/benchmark_structured_data.py --iterations 100
```

To create `technical_seo_audit.json`, `TECHNICAL_SEO_REPORT.md`, and
`SEO_IMPLEMENTATION_PLAN.md` from a saved M2 response:

```sh
uv run python scripts/generate_technical_seo_reports.py crawl-evidence.json \
  --output-dir reports/technical-audit
```

The script reads only the specified local JSON file, validates it against the
crawler evidence schema, and writes reports to the selected local output
directory. Its Markdown evidence is JSON-quoted and labeled as untrusted; plan
instructions require human review and do not publish or modify a website.
Benchmark the deterministic engine offline with:

```sh
uv run python scripts/benchmark_technical_audit.py
```

Application logs are JSON records with event names and non-sensitive
operational fields; supplied page text and URLs are not logged. Inference logs
include selected model/tier, effort, bounded latency, token usage, estimated
cost, retry count, schema-validation status, and end-to-end LangGraph duration.
Prompts, page evidence, and secrets are not logged.

### Supplied search performance evidence

Shared-crawl audit requests and saved audit runs accept an optional
`search_query_page_evidence` array (up to 100 rows). Each row supplies a
`query`, `page_url`, `provider_name`, timezone-aware `observed_at` and an
`evidence_status` of `provider_reported` or `independently_verified`.
Optional metrics are `clicks`, `impressions` and `average_position`.
SGA checks property access for each row. The keyword specialist receives rows
for pages in its crawl batch, and the Markdown lists the supplied observations.
Provide query-and-page data together. This input uses supplied evidence and
does not authorize or fetch Search Console data.

### Search Console URL Inspection

Full-site audits that include Technical SEO can inspect a sample of audited
URLs with the Search Console connection. Set
`SGA_SEARCH_CONSOLE_INSPECTION_LIMIT` to control the sample size (default
3, maximum 20, or 0 to disable). Canonical and indexability findings take
precedence in the sample. To pin an exact Google property, set
`SGA_SEARCH_CONSOLE_INSPECTION_PROPERTIES` to a JSON mapping such as
`{"example.com":"sc-domain:example.com"}`. Otherwise, SGA chooses from the
Google properties accessible to the configured token.

SGA checks its own property assignment before requesting evidence. Inspection
reads Google's indexed snapshot and preserves Google's last crawl time alongside
SGA's crawl date. Quota or token failures leave unfinished URLs Not Assessed.

#### Offline access and renewal

Set `SGA_SEARCH_CONSOLE_GRANTS_FILE` in the private service environment to an
absolute path outside the checkout, for example `/Users/me/.config/sga/grants.json`.
Use the Google OAuth client that issued the grant. With the authorized work
account, request offline consent for only
`https://www.googleapis.com/auth/webmasters.readonly`. For a client registered
with Google OAuth Playground, select your own OAuth credentials, offline access
and consent, then exchange the authorization code. Enter the refresh token
only at the local hidden prompt.

```sh
.venv/bin/python scripts/connect_search_console.py example.com sc-domain:example.com /private/path/client.json
```

The helper checks property access and atomically saves the client credentials
and refresh token in an owner-only file. Reload the service after changing the
environment path. Subsequent grant replacements are picked up on the next call.
Repeat for each host and exact property. For multiple properties on one host,
pin the inspection property using the mapping above. With a grant file configured,
missing assignments fail closed. Without one, the legacy shared
`SGA_SEARCH_CONSOLE_ACCESS_TOKEN` requires manual replacement and a reload.
SGA caches renewed access tokens in memory and renews them before expiry or
once on HTTP 401. Reconnect a revoked grant using the same helper.

## Tests and lint

Run full SEO verification, including both live Claude tests:

```sh
uv run --locked --no-sync python scripts/verify_seo.py
```

This command requires a configured Anthropic API key and may incur API charges.
It runs the offline suite, then runs each live test with its own explicit
selection. Verification fails if either live test is skipped. Pass `--live-only`
to run just the two live tests.

For offline development, run the test suite and Ruff:

```sh
uv run --locked --no-sync pytest -q
uv run --locked --no-sync ruff check .
```

These commands use fake provider clients and do not call Anthropic's model or
token-counting APIs. Deterministic M2–M5 audits continue to run without an API
key. The unit coverage includes concurrent reservations, retries, escalation,
token boundaries, model capability checks, cache pricing, and budget
reconciliation.

Run a fully mocked Claude-path benchmark with no external request:

```sh
uv run --locked --no-sync python scripts/benchmark_claude.py
```

Tests block external network access by default, including when an API key is
available through `.env`. The guard permits only `api.anthropic.com` for an
exactly selected live test with its matching opt-in flag and an environment
API key. Selecting a whole test file or suite does not enable live access.

The legacy Claude SEO smoke test may incur charges:

```sh
SGA_RUN_CLAUDE_INTEGRATION=1 uv run --locked --no-sync pytest -q tests/test_live_claude.py::test_live_claude_seo_analysis
```

The constrained Haiku live test uses one API request, low effort, at most 256
output tokens, and $0.01 per-request, tier, and audit ceilings:

```sh
SGA_RUN_CLAUDE_HAIKU_LIVE=1 uv run --locked --no-sync pytest -q tests/test_live_claude_haiku.py::test_live_claude_haiku_low_effort_structured_seo_response
```

See [Claude architecture](docs/CLAUDE_ARCHITECTURE.md),
[model routing policy](docs/MODEL_ROUTING_POLICY.md),
[migration notes](docs/CLAUDE_MIGRATION.md), and the
[mocked Claude performance baseline](docs/CLAUDE_PERFORMANCE_BASELINE.md).

The backend allows only one active inference at a time. Run one Uvicorn worker
to preserve that limit process-wide:

```sh
uv run uvicorn sga.main:app --host 127.0.0.1 --port 8000 --workers 1
```

## Limitations and next milestone

- Analysis quality and schema compliance depend on the configured Claude model;
  invalid output is rejected rather than repaired into a success response.
- SEO analysis continues to operate only on supplied evidence. Optional
  crawling is a separate deterministic evidence-collection endpoint; it does
  not generate LLM findings and has no persistent storage.
- The inference limit is in-process and assumes one Uvicorn worker.
- The system-status endpoint reports configuration only; it makes no paid
  request and does not test Anthropic connectivity.
- Claude latency and costs depend on the provider, selected model, request
  size, and current pricing. Cost values are estimates, not guarantees.

M5 keyword/topic intelligence and M6 advanced-content intelligence are
implemented to their documented scopes. The integrated local workflow covers
six deterministic crawl-based modules. All ten specialists are listed in the dashboard,
with supplied-evidence runs for competitor, backlink and performance analysis.
Advanced keyword research uses the protected local Lima/Linux worker on this Mac;
see [Mac keyword research](docs/KEYWORD_RESEARCH_MAC_DEPLOYMENT.md). A browser dashboard and durable audit history are
available; full all-module orchestration remains pending.
# SGA
