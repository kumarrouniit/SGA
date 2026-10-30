# M2 Crawler Security Boundaries

## Authorization and exposure

The crawler is disabled by default (`SGA_CRAWLER_ENABLED=false`). Enabling it
does not make it a public crawl service: `POST /api/v1/crawl` accepts requests
only when the direct peer address is loopback. Common forwarded client-IP
headers are rejected. Run Uvicorn with `--no-proxy-headers` as in the README
so the ASGI server does not rewrite the peer address before the application
checks it. Use a loopback-bound development server; a reverse proxy with a
non-loopback peer will be rejected. The API has no user authentication
system, so do not expose it publicly or treat loopback checks as a substitute
for deployment access controls.

Only HTTPS URLs on the exact hostnames `guavatrees.com` and
`www.guavatrees.com` are accepted. Embedded credentials, non-default ports,
IP literals, non-canonical hostnames, and other domains are rejected. This
host allowlist is the crawler's authorization boundary; operators must have
permission to crawl those sites before enabling the feature.

## Network protections

- DNS lookup is repeated for each request and redirect. Every returned IPv4
  and IPv6 address must be globally routable; one private, reserved, loopback,
  or link-local answer rejects the whole set.
- The production transport pins validated DNS addresses into its TCP
  connection backend. HTTPX/httpcore still use the requested hostname for
  HTTP Host and TLS certificate/SNI validation, while the socket connects to
  the validated literal IP. The backend refuses connections without a pin and
  refuses Unix sockets.
- Redirects are not followed automatically. Each target is canonicalized,
  checked against the allowlist, DNS-validated, and pinned before a request.
  Cross-domain redirects, redirect loops, and more than five redirects fail.
- Environment proxy settings are disabled (`trust_env=False`, `proxy=None`)
  so a proxy cannot bypass the pinned connection path.
- Requests use GET only and send neither authorization credentials nor
  cookies. The client does not execute JavaScript, submit forms, or log in.
- Robots rules are fetched before page content. A `404` means no robots file;
  other non-success results, invalid robots text, and request failures fail
  closed. The crawler applies the most-specific matching `Allow` or `Disallow`
  rule (preferring `Allow` for equal-specificity ties), independent of
  directive order. Disallowed pages and sitemap files are not fetched.

The pinning transport uses HTTPX's underlying httpcore network-backend hook,
which is not a public HTTPX extension point. HTTPX/httpcore upgrades must be
reviewed and the pinned-connection tests rerun before deployment. `httpcore`
is explicitly bounded below major version 2 for this integration.

## Crawl bounds and behavior

- Maximum 10 pages per request; maximum depth 2; at most 2 concurrent page
  requests.
- Per-request timeout defaults to 10 seconds; total crawl timeout defaults to
  60 seconds. These are configurable within bounded ranges.
- Page responses are capped at 1 MB by default. `robots.txt` is capped at
  64 KB. Robots-declared sitemap files are fetched through the same URL
  allowlist, DNS validation, redirect checks, and 64 KB response cap. At most
  five sitemap files and 2,000 URLs are processed per crawl. Sitemap XML with
  a document type or entity declaration is rejected; only UTF-8 sitemap XML
  is accepted. Only URLs matching the exact approved hosts are retained;
  sitemap links still obey the normal page and depth limits.
- The in-memory successful-result cache holds at most 32 entries and expires
  them according to `SGA_CRAWLER_CACHE_TTL_SECONDS`; set it to `0` to disable.
- Extraction is local and deterministic with selectolax. A crawl does not
  initialize or call Claude.
- Partial results include failures, actual request count, and elapsed time.
  A page's `404` is recorded as observed evidence only; the crawler does not
  infer whether the URL ought to exist or assign SEO severity.
  Discovered sitemap and internal-link URLs are returned as partial discovery
  evidence. The crawler currently leaves `site_discovery_complete` and
  `crawl_coverage_complete` false; a parsed sitemap is not proof of exhaustive
  site coverage. Sitemap URLs are also returned separately from general site
  discovery so downstream audits can distinguish URL lists from linked-page
  observations without implying that sitemap contents were retained.

## Evidence and non-goals

Extracted evidence includes final URL and status, title, description, H1-H6
headings, canonical URL, meta robots directives, internal and outbound links
with anchor text and `rel`/`target` values, images and alt text, visible main
text, word count, fetch timestamp, and SHA-256 content fingerprint. Internal
and outbound mean the destination hostname is or is not in the exact
allowlist. An outbound hyperlink is not evidence of an inbound backlink.

M2 does not crawl JavaScript-rendered content, authenticate, submit forms,
modify sites, publish content, perform outreach, or obtain backlink data.
The crawler does not claim that all visually hidden content can be detected;
main-text extraction is a lightweight HTML heuristic, not a browser
rendering/accessibility engine. The API does not provide a persistent audit
log or user authentication.

## Configuration and offline verification

Set `SGA_CRAWLER_ENABLED=true` only for an explicitly authorized local
development session. Limits are configured with the `SGA_CRAWLER_*` settings
documented in the README. No production website is crawled by the automated
test suite; tests use injected DNS resolvers and HTTPX mock transports.

Run the crawler regression tests and lint from the repository root:

```sh
uv run --locked --no-sync pytest -q tests/test_crawler.py
uv run --locked --no-sync ruff check .
```
