# SGA SEO V1 Phase 0 • Security and publication review

18 December 2026 · Local inspection only · Publication blocked

## Verified findings

Gitleaks 8.30.1 ran in directory, all-local-refs Git, staged diff and isolated source-copy modes. Scanner output was redacted before processing. Only path, line, rule and abbreviated commit were retained. No candidate value was submitted to a provider.

| Scope | Location | Rule | Classification |
|---|---|---|---|
| Working tree | docs/STRUCTURED_DATA_INTELLIGENCE.md line 176 | generic-api-key | Confirmed false positive |
| Local history | Same path and line, d55a04672e24 | generic-api-key | Confirmed false positive |
| Local history | Same path and line, effe270e4b69 | generic-api-key | Confirmed false positive |
| Staged diff | No matches | — | No scanner finding |
| Isolated source and architecture copy | Same path and line in the source population | generic-api-key | Same false positive, no additional credential |

The two Git blob lines were compared to the active line and matched byte-for-byte. The line is ordinary English prose in the optional semantic review section, enumerating model cost and token metadata. It contains no credential assignment. The first historical commit is reachable from HEAD. The second is reachable under the broader all-refs scan but is not an ancestor of HEAD. This distinction explains why a HEAD-only scan can return fewer findings.

No genuine credential or unresolved credential was established among these alerts. No revocation is indicated by the three alerts. A negative scan cannot certify that every file is secret-free. Retain local environment files and their backup outside Git. If separate evidence establishes credential exposure, revoke or rotate at the issuer before any separately authorized cleanup. No history rewriting was performed.

Reproduction commands use exit code zero for findings, so inspect the JSON entries explicitly. Keep raw output private and extract only the listed metadata.

```sh
GIT_OPTIONAL_LOCKS=0 gitleaks dir . --redact=100 --no-banner --report-format json --report-path - --exit-code 0
GIT_OPTIONAL_LOCKS=0 gitleaks git --log-opts=--all . --redact=100 --no-banner --report-format json --report-path - --exit-code 0
GIT_OPTIONAL_LOCKS=0 gitleaks git --staged . --redact=100 --no-banner --report-format json --report-path - --exit-code 0
```

## Release blockers

1. **Partially staged crawler.** The index deletes two local initializations at HEAD lines 148–149 while keeping their uses in WebsiteCrawler. Ruff F821 on the staged blob reports undefined robots and sitemap_sources at staged lines 207 and 208. The corresponding working file passes the same check. It uses the newer crawl state. This is a functional release blocker even with zero staged secret alerts.
2. **Incomplete dependency closure.** The staged src/sga/orchestration/adapters.py line 23 imports sga.keyword_audit.intent. The working file src/sga/keyword_audit/intent.py is untracked, as are alignment.py and recommendations.py. The candidate is not a self-contained checkout. Phase 0 fixture changes are also outside the index.
3. **Publication rights and confidentiality.** The existing tracked population includes site-specific exports, audit findings, historical screenshots, local paths and compressed reports. Realistic data can be confidential even when it does not match a credential rule. No publication authority or adequate anonymization was established for those materials.
4. **Index ownership.** The origin of the pre-existing staging operation remains independently unverified. The activity observed during H.1 does not itself prove authorization.

Read-only checks of the two crawler versions can be repeated with the existing virtual environment.

```sh
git --no-optional-locks show :src/sga/crawler/service.py | .venv/bin/ruff check --no-cache --select F821 --stdin-filename service.py -
.venv/bin/ruff check --no-cache --select F821 src/sga/crawler/service.py
```

## Confidentiality inventory

The review enumerated 470 index paths. For staged paths it examined the indexed version, and for other paths it screened the available working files. The screening classified path, known site references, host-local paths, email-shaped strings, authentication field names, metric literals and binary data. The counts overlap. They are review leads rather than confirmed disclosures.

| Signal | Files | Staged paths |
|---|---:|---:|
| Known site identifiers | 150 | 3 |
| Email-shaped text | 15 | 1 |
| Absolute home-directory paths | 6 | 0 |
| Authentication field names | 10 | 0 |
| Numeric measurement or identifier patterns | 13 | 3 |
| Binary or compressed material | 21 | 0 |

Staged site references occur in tests/test_crawler.py starting at line 23, tests/test_offline_adapters.py line 40 and tests/test_verification.py starting at line 114. Staged measurement patterns include src/sga/orchestration/verification.py, tests/test_alignment.py and tests/test_calibration.py. These signals can include synthetic tests and code. They do not establish that client records or contact details are cleared for redistribution.

Restrict at least the audit exports and screenshots under docs, including the guavatrees audit and competitor series, tambola-seo-audit.md, TAMBOLA_MARKDOWN_E2E_2026-11-02.json, tambola-audit-dashboard.jpg and SEO_RETEST_2026-12-07.report.json.gz. The tracked .DS_Store is also unsuitable for publication. Binary files were inventoried, without full visual or embedded-metadata review. The 24 staged fixture files require provenance clearance. Previously committed content may already be present in local history. No live remote visibility was investigated.

## Outstanding work

Require owner review of the exact staged set and a rights or sanitization decision for reports, fixtures, screenshots and compressed material. Test any separately authorized release candidate from its own complete snapshot. Keep operational credentials, account/session material, private evidence, raw scans and client observations out of public artifacts. No approval to publish, stage or repair the index is implied.
