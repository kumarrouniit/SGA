# Automatic specialist data sources

Choose **Automatic audit · all 10 specialists** in the dashboard. No evidence-file upload is required. Source configuration/readiness is shown above the audit form, and the report records each source's outcome. Missing credentials, provider refusal, quota limits or measurement failure produce a partial report; they are never reported as successful empty audits.

## Priority and coverage

1. Six existing specialists share the authorized crawl and the global comparison pass.
2. Advanced keyword research automatically uses each retained keyword/content batch in the protected Linux worker. Each batch selects up to 100 candidates. Full research outputs are saved as property-scoped child audit reports, linked from the main report. This does not measure search volume or ranking changes.
3. Local Lighthouse 13.6.0 measures the requested URL on a simulated mobile device using a fresh Chrome profile. Its HTTPS resource requests are routed through a disposable proxy that resolves and pins public addresses and rejects private destinations. Execution is limited to 150 seconds; browser/operator credentials are not forwarded. This is one-page lab evidence, not real-user field Core Web Vitals and not measurements of every page. Google PageSpeed Insights is an optional fallback when local measurement is not configured.
4. DataForSEO discovers up to three competitor domains per configured search location (up to four markets). SGA collects each reachable public homepage while respecting robots rules and public DNS/TLS restrictions. The competitor specialist compares these observations with up to ten primary-site pages. Business audience and market facts remain unspecified unless supported; discovery overlap alone does not prove direct business competition.
5. DataForSEO supplies up to 100 one-per-referring-domain backlink observations. Records remain provider-reported, not independently verified. Results are a provider sample, not a complete backlink inventory.

Claude remains the configured AI engine. DataForSEO is an external data index, and Lighthouse is a measurement tool. They do not replace the Claude API key. The automatic collectors do not currently request additional Claude inference; existing optional AI analysis paths retain their own budget controls.

## Connect DataForSEO privately

Run in an interactive Terminal:

```sh
cd /Users/rouniitkumar/Desktop/SGA
.venv/bin/python scripts/connect_data_sources.py --dataforseo
```

The command prompts privately for API login and password, one to four comma-separated search location codes, and explicit opt-in to billable requests. Each automatic audit makes at most one competitor-discovery request per configured market (up to four) and one backlink request, without paid retries. Provider prices and account balance apply; this is a request-count limit, not a guaranteed dollar cap. Credentials are stored in the local ignored `.env`, never in report JSON or browser storage.

Restart the service after configuration:

```sh
launchctl kickstart -k gui/$(id -u)/com.sga.private
```

PageSpeed API credentials are optional with local Lighthouse available:

```sh
.venv/bin/python scripts/connect_data_sources.py --pagespeed
```

## Local performance installation

The pinned package and lockfile live under `.tools/lighthouse/`. Reinstall dependencies with:

```sh
npm ci --prefix .tools/lighthouse --ignore-scripts --no-audit --no-fund
```

SGA uses absolute executable paths in `SGA_LIGHTHOUSE_NODE`, `SGA_LIGHTHOUSE_CLI`, and `SGA_LIGHTHOUSE_CHROME`. Node must satisfy the package's engine requirement. Chrome runs headlessly with a disposable profile; the normal signed-in browser profile is not used.

## API

`GET /api/v1/data-sources` returns authenticated, secret-free connection status.

Submit automatic work through durable history:

```json
{"crawl_request":{"url":"https://guavatrees.com/","full_site":true,"max_pages":500,"max_depth":50},"automatic_specialists":true}
```

Provider calls remain disabled unless credentials and paid-request opt-in are configured. A source marked `configured` indicates settings are present, not a guarantee that its remote account has quota or endpoint access. The source's live outcome is recorded in each report.

## Four-country setup

Run `.venv/bin/python scripts/connect_data_sources.py --dataforseo --four-markets` in your private Terminal. This selects United States (2840), India (2356), United Arab Emirates (2784), and Saudi Arabia (2682). Each automatic audit can make four billable competitor-discovery requests and one backlink request. No paid retries are made. Each country retains separate observations and completion status. Discovery currently uses English in all four countries; Arabic-language discovery is not included. Credentials and explicit local billing opt-in are required before live verification.
