# Project history

AnomalyPulse was built by five people (Jake, Josh, Linu, Melisa and Rachel) in ten milestones, from September to
December 2026. Each milestone was a GitHub milestone and each ticket a GitHub issue, with its specification and
Definition of Done. Ticket IDs such as `M8-3` still appear in commit messages, code comments and some file and folder
names; this page says what each one was, who it was assigned to, and where it is documented now. Why things were built
the way they were is in [Decisions/](../Decisions/README.md).

The milestone files the issues were copied from are in the repository as of the tag `pre-docs-cleanup`.

## Milestones

| Milestone | What it delivered | Done (UTC) |
|---|---|---|
| M1 Serverless application | The shop: Product, Cart, Order and Payment services behind API Gateway, with their DynamoDB tables, in one shared stack | 2026-09-28 |
| M2 Observability | Structured telemetry from every request, the Tier-1/Tier-2 schema, the S3 landing zone and the CloudWatch metrics extractor | 2026-10-05 |
| M3 Incident simulator | The simulator framework, the workload generator and the injectors: traffic spike, DB throttling, Lambda degradation, payment failure and cascades | 2026-10-15 |
| M4 Dataset | The batch runner and runner host, the leakage controls, window labels, the feature matrix, and dataset `v1`'s 700 training and validation runs | 2026-10-25 |
| M5 ML | SageMaker training, the Diagnosis Lambda, the two detectors, the incident classifier and the Model 0 baseline | 2026-11-01 |
| M6 GenAI | Bedrock diagnoses held to their evidence, and runbooks for the recommended actions | 2026-11-06 |
| M7 Dashboard | The dashboard read API and the SRE console | 2026-11-02 |
| M8 Integration | The live loop: telemetry pipeline, live detection and classification, the incident store, the feed and the live console | 2026-11-11 |
| M9 Evaluation | The test set, then detection, classification, baseline, cost, GenAI and latency results | 2026-11-26 |
| M10 Final demo | The demo environment, its runbook and rehearsals, and the live demo on 2026-12-07 | 2026-12-08 |

A milestone is done on the day its last ticket closed, except M4: dataset `v1`'s last training batch finished on
2026-10-25, five days after its ticket closed.

## Tickets

"Assigned" is the ticket's assignee. Dates are when the GitHub issue closed (UTC). PRs are the pull requests that
built each ticket.

| Ticket | What | Assigned | Closed | PRs | Documented in |
|---|---|---|---|---|---|
| M1-1 (#1) | Shared stack: API Gateway, tables, roles, service Lambdas | Jake | 2026-09-24 | #45, #47 | [APPLICATION.md](APPLICATION.md) |
| M1-2 (#2) | Product service | Josh | 2026-09-28 | #50, #54 | [APPLICATION.md](APPLICATION.md) |
| M1-3 (#3) | Cart service | Linu | 2026-09-26 | #48, #53 | [APPLICATION.md](APPLICATION.md) |
| M1-4 (#4) | Order service | Melisa | 2026-09-28 | #55 | [APPLICATION.md](APPLICATION.md) |
| M1-5 (#5) | Payment service | Rachel | 2026-09-28 | #51 | [APPLICATION.md](APPLICATION.md) |
| M2-1 (#6) | Telemetry schema, validator layer, S3 landing zone, shipper | Jake | 2026-09-30 | #56, #61 | [TELEMETRY_CONTRACT.md](TELEMETRY_CONTRACT.md) |
| M2-2 (#7) | Instrument the Product service | Josh | 2026-10-05 | #60 | [TELEMETRY_CONTRACT.md](TELEMETRY_CONTRACT.md) |
| M2-3 (#8) | Instrument the Cart service | Linu | 2026-10-03 | #59 | [TELEMETRY_CONTRACT.md](TELEMETRY_CONTRACT.md) |
| M2-4 (#9) | Instrument the Order service's dependency fields | Melisa | 2026-10-01 | #57 | [TELEMETRY_CONTRACT.md](TELEMETRY_CONTRACT.md) |
| M2-5 (#10) | Instrument Payment; the CloudWatch metrics extractor | Rachel | 2026-10-04 | #58 | [TELEMETRY_CONTRACT.md](TELEMETRY_CONTRACT.md) |
| M3-1 (#11) | Simulator framework, experiment manifest, fault control plane | Jake | 2026-10-12 | #63 | [SIMULATOR_INTERFACE.md](SIMULATOR_INTERFACE.md) |
| M3-2 (#12) | Workload generator and traffic-spike injector | Josh | 2026-10-15 | #66, #67 | [SIMULATOR_INTERFACE.md](SIMULATOR_INTERFACE.md) |
| M3-3 (#13) | DynamoDB throttling injector | Linu | 2026-10-15 | #70 | [DB_THROTTLING_INJECTOR.md](DB_THROTTLING_INJECTOR.md) |
| M3-4 (#14) | Payment-failure and Lambda-degradation injectors | Rachel | 2026-10-15 | #65, #68 | [SIMULATOR_INTERFACE.md](SIMULATOR_INTERFACE.md) |
| M3-5 (#15) | Cascading-failure orchestration | Melisa | 2026-10-15 | #64 | [CASCADE.md](CASCADE.md) |
| M4-1 (#16) | Batch runner, experiment registry, dataset layout, runner host | Jake | 2026-10-16 | #72 | [DATASET.md](DATASET.md) |
| M4-2 (#17) | Generate the training and validation set (slots 1–700) | Josh | 2026-10-20 | #75, #77 | [TRAINING_SET.md](TRAINING_SET.md) |
| M4-3 (#18) | Evaluation-integrity controls: bands, temporal split, diversity protocol | Linu | 2026-10-18 | #74 | [EVALUATION_INTEGRITY.md](EVALUATION_INTEGRITY.md) |
| M4-4 (#19) | Window labeling policy and labeler | Melisa | 2026-10-19 | #73 | [LABELING.md](LABELING.md) |
| M4-5 (#20) | Feature matrix and Feature/Label Boundary guard | Rachel | 2026-10-19 | #76 | [FEATURE_MATRIX.md](FEATURE_MATRIX.md) |
| M5-1 (#21) | SageMaker training and tuning; the Diagnosis Lambda | Jake | 2026-10-29 | #79, #80, #81 | [ML_INFERENCE.md](ML_INFERENCE.md) |
| M5-2 (#22) | Isolation Forest and supervised binary detector | Melisa | 2026-10-31 | #83 | [DETECTION.md](DETECTION.md) |
| M5-3 (#23) | Incident classifier and Model 0 threshold baseline | Rachel | 2026-11-01 | #82 | [CLASSIFICATION.md](CLASSIFICATION.md) |
| M6-1 (#24) | Bedrock diagnosis pipeline | Josh | 2026-11-02 | #86, #87, #92, #99 | [DIAGNOSIS_CONTRACT.md](DIAGNOSIS_CONTRACT.md) |
| M6-2 (#25) | Runbooks for recommended actions (stretch) | Josh | 2026-11-06 | #89, #113 | [DIAGNOSIS_CONTRACT.md](DIAGNOSIS_CONTRACT.md) |
| M7-1 (#26) | SRE console | Linu | 2026-11-02 | #85 | [console/README.md](../AnomalyPulse/console/README.md) |
| M7-2 (#27) | Dashboard read API | Jake | 2026-10-31 | #84 | [DASHBOARD_CONTRACT.md](DASHBOARD_CONTRACT.md) |
| M8-1 (#28) | Event-driven telemetry pipeline and end-to-end IAM | Jake | 2026-11-05 | #90, #91, #109, #110 | [PIPELINE.md](PIPELINE.md) |
| M8-2 (#29) | Detect and classify on the live path | Melisa | 2026-11-07 | #93, #94, #95, #96 | [LIVE_DIAGNOSIS.md](LIVE_DIAGNOSIS.md) |
| M8-3 (#30) | Classify-to-Bedrock seam; the incident store | Rachel | 2026-11-08 | #97, #98, #101, #102 | [INCIDENT_STORE.md](INCIDENT_STORE.md) |
| M8-4 (#31) | Bedrock output to the incident feed | Josh | 2026-11-09 | #103 | [INCIDENT_FEED.md](INCIDENT_FEED.md) |
| M8-5 (#32) | Dashboard live wiring | Linu | 2026-11-11 | #104 | [DASHBOARD_CONTRACT.md](DASHBOARD_CONTRACT.md) |
| M9-1 (#33) | Generate the test set and stress slice | Josh | 2026-11-16 | #107, #108 | [TEST_SET.md](TEST_SET.md) |
| M9-2 (#34) | Detection and classification metrics | Melisa | 2026-11-23 | #111, #114 | [TEST_SET_RESULTS.md](TEST_SET_RESULTS.md) |
| M9-3 (#35) | Threshold-baseline comparison and evaluation-integrity report | Rachel | 2026-11-24 | #116 | [BASELINE_AND_INTEGRITY.md](BASELINE_AND_INTEGRITY.md) |
| M9-4 (#36) | Cloud cost and operational performance | Jake | 2026-11-24 | #105, #106, #117 | [COST_AND_PERFORMANCE.md](COST_AND_PERFORMANCE.md) |
| M9-5 (#37) | GenAI quality evaluation | Josh | 2026-11-23 | #112, #113, #115 | [GENAI_EVALUATION.md](GENAI_EVALUATION.md) |
| M9-6 (#38) | Latency measurement and report figures | Linu | 2026-11-26 | #118, #119 | [LATENCY_AND_FIGURES.md](LATENCY_AND_FIGURES.md) |
| M10-1 (#39) | Demo environment, deploy, live-injection runbook | Jake | 2026-12-02 | #120, #121, #122 | [DEMO_RUNBOOK.md](DEMO_RUNBOOK.md) |
| M10-2 (#40) | Live incident-injection choreography | Rachel | 2026-12-06 | #123 | [DEMO_RUNBOOK.md](DEMO_RUNBOOK.md) |
| M10-3 (#41) | ML detection and ground-truth reveal segment | Melisa | 2026-12-06 | — | — |
| M10-4 (#42) | Bedrock diagnosis segment, script and deck | Josh | 2026-12-06 | #124, #125 | [DIAGNOSIS_CONTRACT.md](DIAGNOSIS_CONTRACT.md) |
| M10-5 (#43) | Dashboard polish and cascade narration | Linu | 2026-12-06 | — | — |
| M10-6 (#44) | Dry runs and final rehearsal | Everyone | 2026-12-08 | #126 | [DEMO_RUNBOOK.md](DEMO_RUNBOOK.md) |

Pull requests that belong to no single ticket: #46 (stop tracking SAM build artifacts), #62 (Order stops retrying
the Payment invoke), #69 and #71 (M3's wrap-up docs), #78 (the shared stack frozen while `v1` was generated), #88
(M5's ticked boxes), #100 (docs for the severity rubric and `affected_services`), and #127 and #128 (the documentation
cleanups before and after the demo).
