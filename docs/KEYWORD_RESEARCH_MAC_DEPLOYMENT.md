# Advanced keyword research on the private Mac deployment

Advanced keyword research now runs from the Mac dashboard using the existing
local `sga-linux` Lima VM. The browser, authentication, PostgreSQL database and
saved-report history remain on the Mac. No cloud worker or paid AI call is used.

## Use it

1. Open `https://127.0.0.1:8000/` and sign in.
2. Open a completed shared-crawl or keyword audit.
3. Select **Research this report · up to 100 candidates**.
4. The new report is saved in history and links back to its source audit.
   Expand **Keyword candidates** and **Page mapping recommendations**, or download
   the full JSON. The tables display at most 100 rows each; JSON retains all rows.

The specialist selector also accepts a validated research request JSON upload.
The worker readiness indicator is probed inside the VM, rather than inferred
from the Mac's operating system. If unavailable, start the VM and refresh:

```sh
/usr/local/bin/limactl start sga-linux
```

The `com.sga.keyword-vm` per-user LaunchAgent starts this existing VM at Mac login.
The VM remains running between jobs; it has 4 GB RAM configured. Stopping it
makes research unavailable while the other Mac-hosted modules remain usable.

## Evidence and bounds

The one-click path uses the saved M5 keyword and optional M6 content responses.
It authorizes the source report and the resulting first-party URL scope, validates
source references, and records the source run ID. It does not accept a client
claim that a run ID is trusted. Competitor evidence is not fabricated or inferred.

The default registration selects up to 100 source keyword candidates, balanced
round-robin across pages and alphabetically within each page. This is a bounded
analysis selection, not search-demand prioritization. The report states how many
of the original candidates were selected; all original candidates remain in the
source audit. Unregistered, unavailable and omitted evidence remain explicit.
The selection does not establish search volume, ranking, difficulty or CPC.

The underlying engines retain their evidence-count and output-size budgets.
Large diagnostic lists are limited to 99 messages plus an explicit omitted-message
count. A multi-page provenance fix permits a keyword's other page observations
only when the original M5 source proves them; unproven page references still fail.

## Execution and installation

`LimaSystemdManager` sends bounded JSON to a private guest temporary directory and
starts a transient user-systemd service. It retains and verifies these controls:

- `MemoryMax=1G` and `MemorySwapMax=0`.
- `RuntimeMaxSec=30s` and `TimeoutStartSec=30s` (the latter also bounds oneshot jobs).
- `KillMode=control-group`, `SendSIGKILL=yes`, `TimeoutStopSec=1s`.
- Child address-space, output-file and core-dump limits from the original worker.
- One research job per supervisor, bounded input/output transfer, cancellation and
  cleanup. There is no in-process fallback if the VM or controls are unavailable.

The runtime is installed from source plus locked dependencies into a versioned
guest release. The installer copies Python source, project metadata and lockfile;
it does not copy `.env`, database dumps, operator credentials or audit history.
Lima's existing read-only home mount is unchanged. Source code is trusted; this
is resource isolation for analysis, not a sandbox for executing arbitrary code.

Reinstall after changing worker code, then restart the Mac API:

```sh
cd /Users/rouniitkumar/Desktop/SGA
.venv/bin/python scripts/setup_keyword_vm.py --configure --install-login-agent
launchctl kickstart -k gui/$(id -u)/com.sga.private
```

The installer writes only the three non-secret `SGA_KEYWORD_WORKER_LIMA_*`
configuration values in `.env`. The guest `current` link points to a versioned
release; prior releases are retained. The final worker release used in the
five-page verification was `d4c7d94d77e2550c1e42`.

Normal completion, cancellation and timeout clean the worker unit and temporary
files. If the Mac process is killed abruptly, the guest systemd execution deadline
still terminates the worker; temporary files may remain in the guest's `/tmp`
until cleanup or reboot. Interrupted dashboard runs require an explicit retry.

Transport behavior follows the [Lima shell interface](https://lima-vm.io/docs/reference/limactl_shell/).
The resource controls use [systemd transient service settings](https://github.com/systemd/systemd/blob/main/docs/TRANSIENT-SETTINGS.md).

## Verification — 2 November 2026

- Final regression suite: **919 passed, 3 skipped**.
- Actual VM verification: populated research, real 1 GB cgroup OOM termination,
  real 30-second oneshot timeout, host deadline, cancellation, temporary cleanup,
  and unavailable-VM failure without fallback. See `KEYWORD_VM_VERIFICATION_2026-11-02.json`.
- Real HTTPS/authentication/disposable PostgreSQL verification: research creation
  from saved evidence, lineage, unassigned-source denial, saved results surviving
  restart, session revocation and logout. See `KEYWORD_MAC_E2E_2026-11-02.json`.
- Actual five-page Guava Trees source report:
  `08028550-be56-4dd9-95bf-fe4eee3eb09c`.
- Completed browser-created research run:
  `5d0fd22b-5c98-4762-ac0a-f816bd420f98`.
- Result: **100 selected candidates from 500 source candidates; 500 page mappings;
  10 page-overlap findings and 10 corresponding review recommendations**. No
  keyword clusters or topic gaps were established in this run. The UI's 20-item
  total includes both findings and recommendations, not 20 separate SEO defects.
- These overlap findings do not prove ranking cannibalization. Search-performance
  evidence remains unavailable in this workflow.

One failed development run remains visible in history; it was retained rather
than deleted. The original source audit is unchanged.

Browser verification also confirmed the saved report reopens after refresh, the
keyword table renders actual source terms, and the downloaded JSON contains all
500 mappings and the source run ID. Download size: 7,614,802 bytes. Screenshot:
`keyword-research-mac-report.jpg`.

The actual private SGA service was then restarted; the same browser report
reopened with status completed, confirming live deployment persistence too.
