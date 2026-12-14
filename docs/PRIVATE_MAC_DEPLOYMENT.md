# Private Mac deployment

**Dashboard and history are now available:** open `https://127.0.0.1:8000/`.
See [DASHBOARD_AND_HISTORY.md](DASHBOARD_AND_HISTORY.md) for browser usage and
the PostgreSQL-backed lifecycle. The command-line workflow below remains
available; its synchronous endpoint does not save audit history.

The integrated release runs a synchronous, deterministic six-module SEO
workflow over one crawl. The local API, terminal client, and browser dashboard
are available; dashboard audits have persistent history. This is not completion
of the full v9 plan.

## Start

On 2 November 2026, the per-user Mac LaunchAgent `com.sga.private` was installed
and started. It runs independently of the chat, starts at login, and restarts
after an unsuccessful exit. Its definition is
`~/Library/LaunchAgents/com.sga.private.plist`; logs are under
`~/Library/Logs/SGA/`. Initial Python startup can take around a minute on this
environment. PostgreSQL remains a separately managed dependency.

Manage the installed service from a trusted terminal:

```sh
launchctl print gui/$(id -u)/com.sga.private
launchctl bootout gui/$(id -u)/com.sga.private
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.sga.private.plist
```

Stop the background service before starting the foreground launcher below or
running tests that use its coordination lock. The installer is reproducible:
`.venv/bin/python scripts/install_private_service.py`.

From the repository root, using the existing Python environment:

```sh
.venv/bin/python scripts/run_private.py --enable-crawler
```

This uses the configured PostgreSQL database and the existing local certificate
and private key under `~/.config/sga/local-tls/`. It binds only
`https://127.0.0.1:8000`, uses one worker, and disables proxy headers. The
launcher requires secure auth configuration and a private key inaccessible to
group/other users. It does not run migrations, create accounts, or enroll hosts.
Stop it with Ctrl-C. Stop the service before running the full regression suite,
which uses the same single-worker coordination lock.

API documentation: `https://127.0.0.1:8000/docs`. The local certificate is
self-signed; the CLI trusts that exact certificate without disabling TLS
verification. Renew the existing certificate before its 27 November 2026 expiry.

## Authorize a property

Use an existing administrator login in a trusted terminal. Do not put passwords
in commands or chat. Only enroll a hostname you are authorized to analyze:

```sh
.venv/bin/sga auth provision-property --login YOUR_ADMIN_LOGIN \
  --display-name "Guava Trees" --hostname guavatrees.com
```

This creates a persistent property and administrator self-assignment and prompts
for the password. Do not rerun it if the hostname is already enrolled. The
current crawler remains restricted to `guavatrees.com` and
`www.guavatrees.com`; arbitrary multi-property crawling is still pending. Each
hostname in audit evidence must resolve to the same assigned property; aliases
and cross-property evidence cannot bypass this boundary.

## Run and save a report

```sh
.venv/bin/python scripts/audit_private.py https://guavatrees.com/ \
  --login YOUR_ADMIN_LOGIN --max-pages 10 --output audit-result.json
```

The client prompts privately for the password, uses secure session cookies and
the session-bound CSRF token, calls the workflow, and attempts logout afterward.
The output must be a new file in an existing directory. Session tokens and
passwords are not saved. Reports contain submitted/site evidence; keep them in
an appropriate local location rather than committing them by default.

## API contract

`POST /api/v1/seo/audit` accepts exactly one of:

```json
{"crawl_request":{"url":"https://guavatrees.com/","max_pages":10,"max_depth":1}}
```

or `{"crawl_evidence": <saved CrawlResponse>}`. Both require an authenticated
session and active property assignment. Live collection additionally requires
crawler opt-in and a loopback caller. The evidence path does not fetch a site.

The response contains technical, on-page, internal-link and keyword reports,
page/fetch-failure counts, module failures, and limitations. Module HTTP errors
produce `partial`/`failed` status; authorization failures abort immediately.
Unexpected engine errors remain server errors. `completed` means module
execution completed, not that crawl coverage or SEO quality is complete.
The workflow makes no Claude calls. It has a 10 MB request limit and one active
workflow slot; individual module concurrency guards remain in effect.

## Next release priorities

1. Verify real operator login, property enrollment, and a live bounded audit.
2. Generalize property-scoped collection without weakening destination controls.
3. Extend saved report history with raw evidence archival and cross-module prioritization.
4. Extend the dashboard with additional specialist modules and property administration.
5. Verify restart/recovery and background service installation, then optional
   approved external providers.

The foreground launcher runs until stopped; the installed LaunchAgent provides
launch at login and restart after failure. A complete Mac reboot and PostgreSQL
startup ordering have not been tested.
