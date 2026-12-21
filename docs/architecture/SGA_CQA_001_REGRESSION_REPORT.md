# SGA-CQA-001 · Local regression report

18–19 December 2026 IST. Application revision 34b2c1d807973c6f5847c196bd46c4e32eb79f83. Machine summary in SGA_CQA_001_RESULTS.json.

| Population | Passed | Skipped | Failed or errors | Seconds |
|---|---:|---:|---:|---:|
| Focused unit | 291 | 0 | 0 | 28.851 including discovery and setup |
| Threat tests | 125 | 0 | 0 | 19.155 test batch |
| Full offline | 1,558 | 143 | 0 | 98.209 including setup |
| Historical PostgreSQL modules | 133 | 0 | 0 | 1,470.594 |
| Investigation | 33 | 0 | 0 | 11.343 |
| Recovery | 10 | 0 | 0 | 26.439 |
| Phase 3 process | 9 | 0 | 0 | 106.321 |
| Combined PostgreSQL | 185 | 0 | 0 | 1,617.696 including setup and cleanup |
| Unique application identities | 1,699 | 2 | 0 | Overlapping runs |
| Separate CQA controls | 13 | 0 | 0 | Included in static checks |

All 1,701 accepted identities matched. The database run covered 141 offline skips and 44 overlapping passes. The two opt-in live Claude tests remained skipped. No missing, changed, newly skipped, failed or added application identities. No historical assertion edits or rename candidates. Repeat offline execution confirmed the first offline result of 1,558 passes and 143 skips.

The database run invoked runner.execute directly while the CLI was being built. Local run metadata was attached during reconciliation after rechecking HEAD, baseline and lock. The raw batch results were preserved separately. SQL deltas were computed from the captured counters. The later CLI wrapper and hosted database environment have not completed their own database run.

Two disposable database startup attempts failed before tests ran. Explicit UTF-8 locale for the clean macOS database environment resolved startup. No test expectations were relaxed. The final cluster reached 0010_verification. Five namespace comparisons passed and the temporary cluster directory was removed. The serial median was 1.693 seconds versus the Phase 3 reference of 1.906. All five runs used 698 statements and 13 transitions. The recommendation chain used 9,413 statements and 121 transitions. Both counts matched the reference. Different loads and a small sample preclude speed claims.

All 124 protected inputs and 23 benchmarks matched. The 356-file source fingerprint was `cac1dc1aeb8bb85dd8aefa2d40f9ee28efbc69e0a6de2af5605d09c8b790a1b0`. Benchmark aggregate was `708c38c78ecc422ac10f98c24613cc50eabc43aed7a89c430afd38a2bbb9304c`. All 1,401 entries across 18 local archives matched. Historical evaluation records were left intact.

The 13 CQA controls include actual failing pytest execution, missing and skipped identities, altered fixtures, configuration drift, risk routing, environment isolation and CLI simulations for missing, failed, skipped and unsubstantiated successful jobs. The scanner also detected an in-memory synthetic pattern. Git preservation was independently checked outside the test suite.
