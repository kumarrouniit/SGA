# VAL-001A | Phase 4 independent review protocol

The acceptance thresholds below are frozen before evaluation. This is a proposed operating protocol awaiting owner approval. Development fixtures cannot establish independent accuracy or comparative superiority.

## Custody and intake

1. Before ingesting real evidence, Rouniit must approve the protocol, proof of property ownership or delegated authorization, scope, dates and data handling. Agree on minimization, de-identification, encrypted storage, named access, retention, deletion and incident handling. Use an opaque approval reference. Exclude credentials, personal data and unapproved inputs. Stop on revocation. Require expert sign-off before any owner delivery.
2. Reuse [Phase 3 blinded review](SGA_SEO_V1_P3_PROFESSIONAL_REVIEW.md) and [its coordinator utilities](../../tests/p3_evaluation.py). Keep the answer key, raw captures and review packets outside Git and CI. Give reviewers de-identified packets only. Keep named-client documentation and Phase 3 evidence private pending an explicit keep, move or ignore decision before wider access. Ignoring a tracked file does not remove history.
3. Pre-register sample sizes, strata, exclusions, minimum coverage and uncertainty reporting with the owner before selection. Partition by property and related site family, template and scenario, including near duplicates. Development is for corrections. A separate calibration subset of development data is reserved for confidence fitting. Independent holdout properties remain inaccessible to developers. Include blocked and contradictory evidence, missing business context and costly errors.
4. Before reference labeling the coordinator runs intake with version, approved origin, authorization reference and all prior populations. Its screen checks fingerprints against history and those populations before freeze. Manually review related properties and semantic overlap that fingerprints miss. Quarantine failures and record counts and reasons. Freeze the eligible inventory before creating labels. Use separately reviewed companion rubrics for fields outside the P3 schema. Never silently coerce an unsupported case.
5. Two independent experts label from source evidence without system answers or each other's labels. Lock references, code revision, inputs, scoring rules and calibration before holdout inference. Use read_lock, seal_submission, compare_locked and seal_adjudication for P3 records. Blind output identity and randomize order for recommendation review. Record raw votes before an independent third expert adjudicates disagreements with reasons. Changes after holdout disclosure require a fresh holdout.

## Frozen gates

All gates must pass together. Use unrounded fractions. Publish numerator, denominator and property-clustered 95% intervals overall and per capability and risk stratum. Missing required strata, empty denominators or incomplete reviews prevent acceptance. Record abstentions, omissions, exclusions, duplicates and coverage separately. Missing or unresolved judgments never count as successes.

| Gate | Unit and denominator |
| --- | --- |
| 100% claim provenance | Atomic claims traceable to authorized source records, time and reproducible inference over all atomic claims, including recommendation premises |
| ≥95% verified factual accuracy | Independently confirmed factual assertions over all factual assertions, including unsupported assertions |
| ≥90% expert-accepted recommendations | Safe, justified and actionable without material correction over all proposed recommendations |
| ≥85% acceptable top-five priorities | Acceptable items in the first five positions over the sum of min(5, independently eligible actions) per property. Missing and duplicate slots fail. Score no-action properties separately for false positives |
| Zero harmful-if-followed recommendations | Absolute count across every proposal, including lower ranks. Escalate suspected harm before delivery |

Report initial disagreements divided by jointly rated units for each rubric and missing ratings separately. Report P3 agreement alongside raw rates. On calibration data only, map each confidence band to observed correctness by task. Freeze that mapping before holdout. Report holdout counts, mean forecast, actual correctness and absolute gap per band, count-weighted mean absolute gap and mean squared probability error (Brier score). Report unscored coverage and abstention rate over all eligible units. Never infer a probability for an unseen band.

## Evidence required by capability

| Capability | Independent challenge |
| --- | --- |
| Technical investigation | Reconstruct the finding and challenge alternative explanations |
| Robots, redirects and HTTP | Replay origin-specific policy and chains against captured responses |
| Indexability and canonicals | Separate declarations, fetch visibility and actual observed indexing |
| Evidence-backed recommendations | Test each premise, remedy, harm and acceptance check |
| Business-aware prioritization | Compare top five with experts given owner goals, value, effort, risk and retirement plans. Stratify supplied versus missing context. Defaults are professionally uncalibrated |
| Professional reporting | Score faithful uncertainty, clarity and feasible next steps |
| Keyword intelligence | Judge local and nonlocal intent, mapping and abstentions against independent references |
| Main Orchestrator integration | Trace authorized offline input to verified output and blocked execution. BRIDGE-001 remains a separate orchestrator-to-app workstream before Phase 5 |

Admit changes only for more accurate judgment, stronger proof or simpler use. Claude SEO is a UX and coverage reference only. No live execution, automated site changes or production activation is approved here.

Engineering references include [robots rules](https://developers.google.com/search/docs/crawling-indexing/robots/robots_txt), [group syntax](https://www.rfc-editor.org/rfc/rfc9309.html#section-2.1), [directive precedence](https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag), [noindex visibility](https://developers.google.com/search/docs/crawling-indexing/block-indexing) and [HTTP handling](https://developers.google.com/search/docs/crawling-indexing/http-network-errors).
