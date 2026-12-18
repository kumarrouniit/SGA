# SGA SEO V1 Phase 0 • Regression and resource evidence

18 December 2026 · **Combined PostgreSQL isolation PASS** · Synthetic inputs only

## Verified results

A single invocation on one newly initialized PostgreSQL cluster passed all 133 selected tests in 1,111.50 seconds. No skip, failure, database clearing between modules, replacement run or outcome override was required. The migration test used the existing random-schema fixture on the same database. The test order put the earlier workflows before the interface suite, retaining the conditions that exposed the five collisions.

| Test module | Passed |
|---|---:|
| test_orchestration_persistence | 11 |
| test_orchestration_execution | 6 |
| test_offline_graph | 6 |
| test_verification_ledger | 4 |
| test_hardening_dag | 11 |
| test_revision_chains | 12 |
| test_replacement_closure | 8 |
| test_supersession | 21 |
| test_orchestration_interface | 32 |
| test_boundary_h1 | 21 |
| test_database_postgres | 1 |

The full offline collection passed 1,494 tests with 122 skipped in 98.87 seconds. It included 71 crawler, 17 API and 26 structured-data agent tests, guarded TLS and MainAgent compatibility checks. Of those 122 skips, 120 passed in the combined run. The other 13 combined passes overlapped successful offline tests. The remaining two skips were the explicitly disabled live Claude integrations. All 1,616 unique identities match H.1, including 1,614 passes. No prior expectation or frozen file changed.

| Evidence | SHA-256 |
|---|---|
| Offline normalized identity/status pairs | `e55c8464ce889f78074ba69b096836498c7121cae63d14c0f5430c80ac43206c` |
| Combined normalized identity/status pairs | `f90753efbe74184ae15bd4843fbf23f33f59ba8fe9dd23f3bd88d48e8e4412ba` |
| Reconciled pairs, identical to H.1 | `8f710143f53bfdf312a5abeb658f3b988d07ee714bed6507053a253a5ee06ba0` |
| Original offline XML | `4b22a749c5d5e68466161d862309d31abb8e7f14a5745660e31815f123298502` |
| Original combined XML | `3dcce78bb74c1259658b7381c3de089e2a3ab618e827e7118b6d6c84c66fccfd` |

The XML hashes identify this execution only. Raw XML contains machine-specific fields and is temporary. Use the normalized hashes for repeatability. The combined test ledger at the end of this report preserves individual outcomes and durations.

## Root cause and correction

The historical suite allocated fixed scenario IDs. tests/test_offline_graph.py:102 build derived both tenant and workflow IDs from that integer. Earlier ledger tests created flows directly. Later H tests attempted API initialization under the same protected scope. src/sga/orchestration/integration.py:148 initialize correctly refused to accept the old flow as an API replay because its marker was missing.

| Prior failing H case | Original seed | Earlier owner |
|---|---:|---|
| mapping | 2301 | tests/test_replacement_closure.py:89 session |
| report | 2100 | tests/test_supersession.py:255 report_session |
| chain | 2302 | tests/test_replacement_closure.py:89 session |
| resource | 716 | tests/test_verification_ledger.py:248 test_races, final pair starting from 710 |
| shared | 1320 and 1321 | tests/test_revision_chains.py:113 session and :283 test_available. Both share tenant seed 1320 |

The test-only engine view at tests/test_orchestration_interface.py:39 interface_engine supplies an offset of 1,000,000 to the module fixture at line 45 and subprocess child at line 221. The graph fixture adds it before deriving tenant and workflow IDs. Other callers retain offset zero. Selection of the single-task 716 budget and the two-workflow shared 1320 scope occurs on the original logical IDs. No production ledger check or assertion was relaxed. Obsolete fixture-shadowing lint suppressions were removed.

After the combined run a read-only query grouped sg_event by the original and offset tenants. For each of 2301, 2100, 2302 and 716 the old tenant had one distinct workflow and zero API markers. The new tenant had one workflow and one marker. For 1320 the original tenant held two workflows and zero markers, and the interface tenant held two workflows and two markers. This rules out clearing the old records as the explanation for success. The database still reported migration 0010_verification.

## Resource baseline

Measurements use tests/test_boundary_h1.py:414 test_end_to_end. SQL counts are before_cursor_execute events, including readback and identity checks. RSS is the cumulative macOS process high-water mark converted to MiB. The elapsed interval includes trace handling. Recovery counts are node_recover events in the disposable ledger. Pauses count advances requesting independent approval.

| Workflow | Calls logged | Transitions | Recovery visits | Approval pauses | Receipts | SQL operations | Seconds | Peak RSS MiB | Assessment |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Technical | 5 | 13 | 2 | 1 | 1 | 675 | 1.56 | 193.79 | Satisfied |
| Mapping | 16 | 62 | 7 | 5 | 5 | 3,887 | 10.62 | 193.99 | Satisfied |
| Structured report | 15 | 61 | 6 | 4 | 5 | 3,554 | 9.04 | 194.13 | Satisfied |
| Three revisions | 15 | 39 | 6 | 3 | 3 | 2,123 | 7.25 | 194.16 | Satisfied |
| Recommendation chain | 25 | 121 | 11 | 9 | 10 | 9,413 | 23.04 | 196.45 | Partial |

All five finished with zero unresolved task liability, zero reserved tasks and zero monetary consumption. The largest used ten of twenty allowed tasks and left seven transitions under the 128 limit. Four actions were insufficient and one required manual review. The operation sequence completed while the objective remained unsatisfied. The compact schedule control used 97 transitions and eight receipts versus 128 and seven on the legacy route. The shared race yielded one approval pause and one resource exhaustion, preserving a total of seven receipts. Recovery, cancellation, process exit, financial and concurrent verification assertions passed.

In the separate instrumented test within this invocation, tests/test_orchestration_interface.py:688 test_profile recorded the following medians in milliseconds.

| Operation | Samples | Median ms |
|---|---:|---:|
| Analytical kernel | 2 | 0.543 |
| Evidence registration | 2 | 1.960 |
| Verification | 2 | 45.862 |
| Capacity check | 10 | 2.206 |
| Reservation | 2 | 15.137 |
| Checkpoint | 28 | 6.048 |
| Settlement | 2 | 8.180 |

Revision preview took 123.89 ms and installation 180.05 ms in that trace. These times are local observations. Registration and verification do not isolate every byte of decoding, hashing or custody I/O. They must not be added to end-to-end time as independent costs.

## Unresolved issues and future work

The fixtures support this clean combined order on a fresh cluster. Fixed identifiers still make arbitrary repeated execution against a previously used database unsafe. No claim is made about every test ordering. Future work should benchmark operation-specific read costs and consider deterministic per-run namespaces if persistent test databases become necessary. These measurements do not establish production throughput or independent SEO quality.

## Reproduction contract

Use macOS, Python 3.12.11 from the existing project .venv, and local PostgreSQL 17.11. Start in the original SGA directory. Use a fresh test root per combined run. The original project contains ignored configuration, so never copy it wholesale or load its environment. Only H.1 manifest-listed source and architecture files were copied. The current two fixture edits replace their H.1 versions. No Git metadata, .env, user account state, provider secrets or operational database belongs in the test root.

The following zsh recipe reproduces the test order. Use a private local terminal. Keep the original workspace as the starting directory. Temporary outputs may include synthetic URL and test parameters. Do not publish raw XML.

```zsh
set -eu
umask 077
V="$PWD/.venv/bin"
R="$(mktemp -d /private/tmp/SGA005G-H-P0-XXXXXXXX)"
export R
mkdir "$R"/{repo,results,socket,home,tmp}
"$V/python" -B - <<'PY'
import hashlib, os, pathlib, shutil
P = pathlib.Path
dest = P(os.environ["R"]) / "repo"
base = P.home() / "SGA-Preservation/SGA-005H1-Evidence"
edits = {
    "tests/test_offline_graph.py": "a29bf39c110f1e064a8d6270fc4f9ac96f75439d0280f2fb064f89d1fd015005",
    "tests/test_orchestration_interface.py": "9eadf32b0e9071a83935acdff02007626f6c16ce500ada67b73c29b8f96c1754",
}
for manifest in ("source.sha256", "docs.sha256"):
    for row in (base / manifest).read_text().splitlines():
        expected, n = row.split(None, 1)
        p = P(n)
        assert not p.is_absolute() and ".." not in p.parts
        assert not p.is_symlink() and p.name != ".env"
        assert hashlib.sha256(p.read_bytes()).hexdigest() == edits.get(n, expected)
        (dest / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dest / p)
PY
initdb -D "$R/data" -U synthetic --auth-local=trust --auth-host=reject --no-locale -E UTF8
pg_ctl -D "$R/data" -l "$R/server.log" -o "-h '' -k $R/socket -p 59591" -w start
trap 'pg_ctl -D "$R/data" -m fast -w stop' EXIT
createdb -h "$R/socket" -p 59591 -U synthetic sga_test_g
cd "$R/repo"
common=(HOME="$R/home" PATH="$V:/usr/local/bin:/usr/bin:/bin" TMPDIR="$R/tmp"
        PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src:$PWD/tests")
pg=(PGHOST="$R/socket" PGDATABASE=sga_test_g PGPORT=59591 PGUSER=synthetic
    SGA_TEST_DATABASE_DISPOSABLE=1 SGA_G_PRIVATE=1
    SGA_TEST_DATABASE_URL="postgresql+psycopg://synthetic@/sga_test_g?host=$R/socket&port=59591")
env -i "${common[@]}" SGA_COORDINATION_LOCK_FILE="$R/isolated.lock" "${pg[@]}" \
  python -m pytest -q --tb=short -p no:cacheprovider \
  tests/test_{orchestration_persistence,orchestration_execution,offline_graph,verification_ledger,hardening_dag,revision_chains,replacement_closure,supersession,orchestration_interface,boundary_h1,database_postgres}.py \
  --junitxml=../results/combined.xml
env -i "${common[@]}" SGA_COORDINATION_LOCK_FILE="$R/offline.lock" \
  python -m pytest -q --tb=short -p no:cacheprovider --junitxml=../results/offline.xml
```

The migration test uses its own random schema in the same disposable database. The eleven-module command must pass as a unit. The complete offline invocation runs without PG flags and includes the four TLS handshake tests. During this measurement the two invocations overlapped with different worker locks, so absolute timings may differ on replay. Shut down only the cluster created for the run. Retain reviewed summaries before disposing of that run's temporary directory.

## Reconcile by identity

Use the H.1 `identities.json` keys, each built from JUnit classname, two colons and test name. Normalize instance-specific root paths, home directory, fixture site aliases, synthetic emails and synthetic database URLs exactly as in H.1. Reject duplicates within one XML. Require identical offline collection membership, zero errors or failures in both XMLs, and a completed combined execution for every previously passing identity skipped offline. Never overwrite a failure with another run. Count an identity once even when both runs exercised it. Hash the UTF-8 JSON serialization of sorted identity/status pairs with compact separators and default ASCII escaping.

```python
# Run from the same isolated repo, with R exported.
import collections, hashlib, json, os, pathlib, re, xml.etree.ElementTree as ET
P = pathlib.Path
root = P(os.environ["R"])
old = json.loads((P.home() / "SGA-Preservation/SGA-005H1-Evidence/identities.json").read_text())
def sanitize(s):
 s=s.replace(str(root),'TESTROOT').replace(str(P.home()),'/Users/LOCAL_USER')
 s=re.sub(r'(?i)guav[a-zA-ZÀ-ÿ]*trees|playtambola|xn--guavtrees-9za','fixture-site',s)
 s=re.sub(r'[\w.+-]+@[\w.-]+\.[a-zA-Z]+','fixture@example.invalid',s)
 s=re.sub(r'://[^/\s<>@]+@','://fixture@',s)
 return re.sub(r'postgresql://[^"\s<>]*','DB_FIXTURE',s,flags=re.I)
res = root / "results"
def xml(name):
 result={}
 for n in ET.parse(res/(name+'.xml')).iter('testcase'):
  k=sanitize(n.get('classname')+'::'+n.get('name'))
  assert k not in result
  result[k]=next((x for x in ['failure','error','skipped'] if n.find(x) is not None),'passed')
 return result
a, b = xml("offline"), xml("combined")
assert set(b) <= set(a) == set(old)
assert set(b.values()) == {"passed"} and set(a.values()) <= {"passed", "skipped"}
final = a | b
assert final == old
print(collections.Counter(final.values()))
print(hashlib.sha256(json.dumps(sorted(final.items()), separators=(",", ":")).encode()).hexdigest())
```

<details>
<summary>Combined test ledger in execution order, seconds and outcome</summary>

```text
0.002  PASS  tests.test_orchestration_persistence::test_edges
0.002  PASS  tests.test_orchestration_persistence::test_exact_balance
40.245  PASS  tests.test_orchestration_persistence::test_postgres_cases
7.843  PASS  tests.test_orchestration_persistence::test_independent_processes
51.787  PASS  tests.test_orchestration_persistence::test_process_death
0.274  PASS  tests.test_orchestration_persistence::test_schema_and_history
0.186  PASS  tests.test_orchestration_persistence::test_serialization_conflict
1.052  PASS  tests.test_orchestration_persistence::test_audit_finance
0.615  PASS  tests.test_orchestration_persistence::test_dependencies_and_scope
1.809  PASS  tests.test_orchestration_persistence::test_reference_and_limits
0.318  PASS  tests.test_orchestration_persistence::test_restart_checkpoint
0.615  PASS  tests.test_orchestration_execution::test_pure_execution
0.021  PASS  tests.test_orchestration_execution::test_isolation
106.709  PASS  tests.test_orchestration_execution::test_execution_matrix
49.139  PASS  tests.test_orchestration_execution::test_graph_exits
15.909  PASS  tests.test_orchestration_execution::test_graph_races
30.279  PASS  tests.test_orchestration_execution::test_architecture
22.406  PASS  tests.test_offline_graph::test_chains
51.602  PASS  tests.test_offline_graph::test_windows
6.525  PASS  tests.test_offline_graph::test_concurrent
1.099  PASS  tests.test_offline_graph::test_receipt_without_evidence
1.180  PASS  tests.test_offline_graph::test_revoked_parent
1.067  PASS  tests.test_offline_graph::test_independent
2.583  PASS  tests.test_verification_ledger::test_revise
55.398  PASS  tests.test_verification_ledger::test_windows
45.108  PASS  tests.test_verification_ledger::test_races
21.515  PASS  tests.test_verification_ledger::test_all_chains
6.392  PASS  tests.test_hardening_dag::test_change[False]
9.977  PASS  tests.test_hardening_dag::test_change[True]
10.709  PASS  tests.test_hardening_dag::test_crash[tasks]
10.663  PASS  tests.test_hardening_dag::test_crash[invalidate]
10.425  PASS  tests.test_hardening_dag::test_crash[before_reuse]
10.257  PASS  tests.test_hardening_dag::test_crash[checkpoint]
8.903  PASS  tests.test_hardening_dag::test_crash[committed]
8.516  PASS  tests.test_hardening_dag::test_race[revise]
8.585  PASS  tests.test_hardening_dag::test_race[verify]
8.287  PASS  tests.test_hardening_dag::test_race[cancel]
13.003  PASS  tests.test_hardening_dag::test_competing_budget
9.853  PASS  tests.test_revision_chains::test_schedule[False]
8.448  PASS  tests.test_revision_chains::test_schedule[True]
2.903  PASS  tests.test_revision_chains::test_chains[multi]
9.133  PASS  tests.test_revision_chains::test_chains[independent]
5.519  PASS  tests.test_revision_chains::test_chains[serp]
20.189  PASS  tests.test_revision_chains::test_available
20.161  PASS  tests.test_revision_chains::test_recover_and_compete
7.460  PASS  tests.test_revision_chains::test_boundaries[edge]
7.593  PASS  tests.test_revision_chains::test_boundaries[reuse]
7.593  PASS  tests.test_revision_chains::test_boundaries[invalidation]
3.065  PASS  tests.test_revision_chains::test_cancel_revised[False]
3.165  PASS  tests.test_revision_chains::test_cancel_revised[True]
0.085  PASS  tests.test_replacement_closure::test_review_regressions
0.020  PASS  tests.test_replacement_closure::test_separate_requests
5.732  PASS  tests.test_replacement_closure::test_chain[links]
5.454  PASS  tests.test_replacement_closure::test_chain[mapping]
12.978  PASS  tests.test_replacement_closure::test_chain[chain]
0.023  PASS  tests.test_replacement_closure::test_pinned
0.002  PASS  tests.test_replacement_closure::test_410_requires_exact_evidence
0.001  PASS  tests.test_replacement_closure::test_no_candidate_authority_from_extra_text
3.475  PASS  tests.test_supersession::test_replace
0.695  PASS  tests.test_supersession::test_block[revoke]
0.693  PASS  tests.test_supersession::test_block[expired]
0.758  PASS  tests.test_supersession::test_block[deny]
0.703  PASS  tests.test_supersession::test_block[consumed]
0.714  PASS  tests.test_supersession::test_block[reserved]
0.753  PASS  tests.test_supersession::test_block[claim]
0.754  PASS  tests.test_supersession::test_block[possible]
0.880  PASS  tests.test_supersession::test_block[unknown]
0.908  PASS  tests.test_supersession::test_block[substitution]
8.186  PASS  tests.test_supersession::test_race[replace reserve]
5.989  PASS  tests.test_supersession::test_race[replace cancel]
6.012  PASS  tests.test_supersession::test_race[replace claim]
6.386  PASS  tests.test_supersession::test_race[replace replace]
6.074  PASS  tests.test_supersession::test_race[cancel reserve]
10.472  PASS  tests.test_supersession::test_cut[invalidate]
10.445  PASS  tests.test_supersession::test_cut[task]
10.486  PASS  tests.test_supersession::test_cut[checkpoint]
10.481  PASS  tests.test_supersession::test_cut[cancel_cut]
10.536  PASS  tests.test_supersession::test_cut[committed]
9.438  PASS  tests.test_supersession::test_report_revision
1.357  PASS  tests.test_orchestration_interface::test_smoke
0.007  PASS  tests.test_orchestration_interface::test_contract_matrix
5.794  PASS  tests.test_orchestration_interface::test_process[creation]
5.972  PASS  tests.test_orchestration_interface::test_process[prepare]
5.860  PASS  tests.test_orchestration_interface::test_process[consume]
6.079  PASS  tests.test_orchestration_interface::test_process[reservation]
5.697  PASS  tests.test_orchestration_interface::test_process[invoke]
5.881  PASS  tests.test_orchestration_interface::test_process[register]
6.117  PASS  tests.test_orchestration_interface::test_process[verify]
6.246  PASS  tests.test_orchestration_interface::test_process[revision]
4.945  PASS  tests.test_orchestration_interface::test_process[cancel]
5.733  PASS  tests.test_orchestration_interface::test_process[recover]
6.437  PASS  tests.test_orchestration_interface::test_concurrent_creation[same]
6.377  PASS  tests.test_orchestration_interface::test_concurrent_creation[different]
0.426  PASS  tests.test_orchestration_interface::test_advisory
2.449  PASS  tests.test_orchestration_interface::test_workflows[technical]
6.504  PASS  tests.test_orchestration_interface::test_workflows[mapping]
5.837  PASS  tests.test_orchestration_interface::test_workflows[report]
4.009  PASS  tests.test_orchestration_interface::test_workflows[multi]
15.058  PASS  tests.test_orchestration_interface::test_workflows[chain]
1.293  PASS  tests.test_orchestration_interface::test_workflows[resource]
16.831  PASS  tests.test_orchestration_interface::test_shared
0.648  PASS  tests.test_orchestration_interface::test_review[deny]
0.751  PASS  tests.test_orchestration_interface::test_review[revoke]
0.551  PASS  tests.test_orchestration_interface::test_review[cancel]
0.547  PASS  tests.test_orchestration_interface::test_review[expired]
0.838  PASS  tests.test_orchestration_interface::test_review[unknown]
0.465  PASS  tests.test_orchestration_interface::test_isolation
0.015  PASS  tests.test_orchestration_interface::test_default_boundary
0.142  PASS  tests.test_orchestration_interface::test_injected_evidence
2.400  PASS  tests.test_orchestration_interface::test_profile
1.186  PASS  tests.test_orchestration_interface::test_asgi_execution
0.010  PASS  tests.test_boundary_h1::test_matrix
1.559  PASS  tests.test_boundary_h1::test_identity
1.606  PASS  tests.test_boundary_h1::test_end_to_end[simple]
10.687  PASS  tests.test_boundary_h1::test_end_to_end[mapping]
9.085  PASS  tests.test_boundary_h1::test_end_to_end[report]
7.298  PASS  tests.test_boundary_h1::test_end_to_end[multi]
23.101  PASS  tests.test_boundary_h1::test_end_to_end[chain]
4.990  PASS  tests.test_boundary_h1::test_cut[identity]
4.845  PASS  tests.test_boundary_h1::test_cut[ingest]
4.834  PASS  tests.test_boundary_h1::test_cut[marker]
4.763  PASS  tests.test_boundary_h1::test_cut[commit]
5.322  PASS  tests.test_boundary_h1::test_race[create:create]
5.342  PASS  tests.test_boundary_h1::test_race[create:conflict]
5.972  PASS  tests.test_boundary_h1::test_race[grant:deny]
6.059  PASS  tests.test_boundary_h1::test_race[grant:cancel]
6.235  PASS  tests.test_boundary_h1::test_race[cancel:cancel]
0.037  PASS  tests.test_boundary_h1::test_analytical_controls
0.404  PASS  tests.test_boundary_h1::test_custody
2.359  PASS  tests.test_boundary_h1::test_history
5.599  PASS  tests.test_boundary_h1::test_cancel_during_ingestion
6.214  PASS  tests.test_boundary_h1::test_grant_revision
1.438  PASS  tests.test_database_postgres::test_migration_upgrade_seed_and_safe_downgrade_refusal
```
</details>
