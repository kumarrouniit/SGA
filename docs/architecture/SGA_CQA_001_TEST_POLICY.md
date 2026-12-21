# SGA-CQA-001 · Test and review policy

| Impact | Typical change | Mandatory validation |
|---|---|---|
| MINOR | Ordinary prose or small dashboard change | Static, discovery, focused unit, threat and dependency checks, full offline |
| MODERATE | Technical indexability, keyword logic or report module | Same checks with all affected integration, analytical and negative tests included in full offline |
| MAJOR | Orchestration, lifecycle, persistence, shared utilities, evidence, engines, tests | All above plus the combined PostgreSQL run, fixture collision checks, recovery, concurrency and performance comparison |
| CRITICAL | Auth, ledger, provider, execution controls, CI, configuration, locks or baseline | All major checks, safeguard-specific threat review, independent review and explicit owner approval |

Use the highest applicable risk regardless of line count. Full offline on even small changes keeps discovery and skip checks consistent. The focused threat suite is always enabled. Reviewers must add threat-specific negative cases for new boundaries. Automated path matching cannot infer intent inside arbitrary files. Escalate with a full manual run when the impact exceeds the classifier. No automated downgrade is provided.

## Regression contract

The baseline contains Phase 3 rows in the order identity digest, offline result, optional database result and reconciled result. The snapshot protects 124 inputs, including test sources and evaluation records. The 23 independently frozen benchmark hashes are compared separately. Seventeen pre-existing formatting exceptions are conditional on exact file content. Changed files must meet Ruff formatting. All receive lint checks.

Full execution includes integration-marked offline cases. The two opt-in Claude cases must stay disabled. A new passing case can run immediately. New skips fail until a reviewed migration. A removed or renamed case produces a missing hash, with additions shown separately. Git rename hints and Python assert AST changes assist review. File hashes also detect changes to helpers, parametrization and non-assert checks. Do not infer a rename from matching counts.

For a migration, preserve the old records, supply a reviewed identity mapping, reasoning, replacement coverage and new expectations. Once the baseline is in the base commit, changes need `cqa/baseline-review.json` with previous and next file SHA-256 values in `previous` and `next`, plus `reason` and `affected`. Update protected inputs, population guard counts, database module list and checksum-specific scanner exceptions only with independent approval. Initial adoption requires manual comparison with Phase 3. Promote new passing identities in subsequent reviewed baselines to protect them against deletion.

## Analytical scope

- Crawler and technical audit cases cover robots policy, HTTP redirects, canonicals and indexability.
- Investigation calibration checks disagreement, incomplete inventories, independent rejection and common-mode errors. Claim and verification suites exercise attribution, abstention and partial fulfillment.
- Phase 3 decisions cover recommendation eligibility, business tie-breaking and frozen study results. Report and workflow tests cover output generation and delivery constraints.

Passing these synthetic and historical checks does not establish professional SEO accuracy. Independent adjudication and production validation remain separate.
