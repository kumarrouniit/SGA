# External Backlink Intelligence (M4C)

SGA M4C is an offline, read-only evidence analyzer. It does not request
external source pages, competitor URLs, or Guava Trees pages; does not access
Claude; and does not create publisher contacts or placements.

## API contract

`POST /api/v1/seo/backlink-audit` accepts strict JSON with:

- `audited_at`: required timezone-aware ISO timestamp.
- Exactly one of `observations` or `current_snapshot`.
- Optional `previous_snapshot` for comparison with a current snapshot.
- Optional provider-attributed `competitor_observations`.
- Optional explicit `target_topic_mappings` and `brand_names`.

Request bodies are capped at 10 MB and JSON nesting at 32 levels. Each record
collection is capped at 5,000 records and combined snapshot/comparison inputs at 10,000. One backlink audit
can run per application process. Unsupported fields, invalid URLs, timestamps,
source state, and incomparable snapshot scopes are rejected with HTTP 422;
oversized bodies receive 413; a busy audit slot receives 503.

Destination URLs must be HTTPS on a configured approved host from M2's fixed
Guava Trees allowlist. `SGA_BACKLINK_APPROVED_DESTINATION_HOSTS` can restrict
that set, but cannot expand it. The endpoint accepts no local file paths. CSV
and JSON file import is available only through the explicitly invoked local
report generator.

```json
{
  "audited_at": "2026-10-14T12:00:00Z",
  "observations": [
    {
      "source_page_url": "https://news.example.com/tree-guide",
      "destination_url": "https://guavatrees.com/tree-care",
      "anchor_text": "tree care",
      "rel_attributes": ["nofollow"],
      "observation_timestamp": "2026-10-13T12:00:00Z",
      "provider_name": "manual-review",
      "data_origin": "manual_submission",
      "import_timestamp": "2026-10-14T10:00:00Z"
    }
  ],
  "target_topic_mappings": [
    {
      "url": "https://guavatrees.com/tree-care",
      "keywords": ["tree care"]
    }
  ],
  "brand_names": ["Guava Trees"]
}
```

Response fields include a stable audit ID, normalized backlink observations
with stable evidence IDs, attribute and anchor classifications, referring
domain summaries, destination groupings, evidence freshness, snapshot changes,
competitor gap candidates, findings, limitations, and 11 campaign briefs. The
response is also Pydantic-validated.

## Import format

The offline parser accepts a UTF-8 JSON array, a JSON object containing only an
`observations` array, or strict CSV with required headers:

```text
source_page_url,destination_url,observation_timestamp,provider_name,data_origin,import_timestamp
```

Optional CSV headers include `source_referring_domain`, `anchor_text`,
`image_alt_text`, `image_link`, `rel_attributes` (space-separated tokens),
`first_seen`, `last_seen`, `placement_context`, `publisher_evidence`,
`acquisition_method`, `acquisition_method_evidence`, verification evidence,
`placement_key`, and `topical_relevance_evidence`. JSON object duplicate keys,
unsupported encodings, excess fields, invalid dates, and unsafe destinations
are rejected. Import supports bytes only and performs no file or network I/O.
The CLI reads only the exact input path supplied by its local operator and
reads at most 10 MB plus one sentinel byte.

## Observation and classification rules

- Verification states are `provider_reported`, `independently_verified`,
  `unverified`, and `unavailable`. An independent state requires separate
  reviewer, method, check time, and evidence summary. This records submitted
  verification evidence; SGA does not independently fetch or attest it.
- `rel` observations retain normalized tokens. Attribute classifications are
  ordinary followable, `nofollow`, `sponsored`, `ugc`, combined attributes, or
  unknown. No `dofollow` token is required.
- Backlink type is `image` only when image evidence says it is an image.
  Acquisition methods such as editorial, guest post, resource page, citation,
  partnership, digital PR, research, case study, directory, brand mention, and
  podcast contribution stay `unknown` unless both a method and supporting
  source evidence are supplied.
- Anchor classes reuse M4B's deterministic classifier: branded, exact match,
  partial match, generic, naked URL, image alt text, empty, and other
  descriptive. Exact/partial match requires an explicit topic mapping.
  Destination alignment is assessed from the explicit target path/topic
  evidence only; otherwise it is not assessed.
- Domain grouping uses the bundled Public Suffix List implementation to derive
  registrable domains and group subdomains (for example, `news.example.co.uk`
  and `shop.example.co.uk` under `example.co.uk`). The bundled list has a
  fixed release and is not refreshed during analysis; unrecognized suffixes
  are conservatively grouped by their source hostname.
- Domain counts and concentration are descriptive, not authority scores or
  ranking predictions. No arbitrary backlink score or anchor percentage is
  calculated.

## Snapshot comparison

Snapshots require matching provider and declared scope, timezone-aware capture
times, and strictly increasing dates. One record per source/provider (or an
explicit `placement_key`) is compared deterministically. A changed record
reports anchor, normalized destination, and/or `rel` changes. Ambiguous
multiple placements are not force-matched. A record absent from an incomplete
export is `not_observed_in_latest_snapshot`, not lost. Even complete provider
exports do not confirm removal: `confirmed_lost` requires separate,
source-specific manual-inspection or publisher-confirmation evidence as well
as complete exports.

## Competitor gaps and campaigns

Competitor observations must be separately named and provider-attributed. They
are never collected through the crawler. A referring domain seen for a
competitor but absent from submitted Guava Trees records is reported as a
candidate gap with source URLs, competitor destinations, and explicit topical
relevance evidence when supplied. Domain overlap alone is marked
`not_assessed`; it does not assert publisher fit or interest.

All 11 campaign categories are returned. Categories without directly relevant
supplied evidence are explicitly labeled generic strategy templates and list
no publisher leads. Guest-post and outreach plans are draft-only and require
human research, editorial, spam-policy, legal, and factual review before any
external action.

## Reports and CSV safety

The CLI writes `external_backlink_audit.json`, `BACKLINK_STRATEGY.md`, and
`GUEST_POST_PLAN.md` from validated JSON/CSV evidence. No fabricated live-site
report is generated. Markdown untrusted strings are JSON-quoted, HTML-escaped,
and have inline-code delimiters escaped. `render_backlink_csv` is an optional
library renderer that prefixes formula-like/control-prefixed cells before
CSV quoting to prevent spreadsheet formula injection; the CLI does not write
CSV by default.

```sh
uv run python scripts/generate_backlink_reports.py provider-export.csv \
  --audited-at 2026-10-14T12:00:00+00:00 \
  --import-timestamp 2026-10-14T10:00:00+00:00 \
  --output-dir reports/backlinks
```

## Benchmark

Run the 2,000-record, 10-destination, 100-registrable-domain, 25-iteration
synthetic benchmark:

```sh
uv run --locked --no-sync python scripts/benchmark_backlink_audit.py
```

It reports runtime environment, median, P95, and peak traced Python
allocations. Results are uncontrolled, synthetic measurements; they are not
before/after comparisons or live-site performance claims.

Focused offline tests:

```sh
uv run --locked --no-sync pytest -q tests/test_backlink_audit.py
```
