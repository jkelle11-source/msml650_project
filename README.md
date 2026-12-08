# AnomalyPulse

**Serverless AI-Powered Incident Detection and Root-Cause Analysis**

AnomalyPulse watches a small serverless e-commerce application on AWS, detects abnormal behaviour with machine
learning, names the kind of incident, and uses generative AI (Claude on Amazon Bedrock) to explain the likely cause
and what to do about it. Known failures are injected on purpose, so every incident comes with its ground truth, and
detection and classification can be scored rather than only demonstrated.

A five-person course project (UMD MSML650, fall 2026). The design the team started from is
[Docs/PROJECT_PLAN.md](Docs/PROJECT_PLAN.md); this README describes what was built.

## Results at a glance

Scored on a held-out test set of 350 experiments, generated on later days than the 700 the models were trained and
validated on, with magnitudes interleaved with the training bands and a shifted traffic mix:

- **Detection.** The live rule (the Isolation Forest flags a minute and the classifier names a fault) caught 99.9% of
  fault windows, with false alarms on 2.4% of healthy ones. A simple threshold rule, Model 0, caught 47%: a margin of
  +53 points [48, 58].
- **Classification.** Accuracy 0.910 and macro-F1 0.869 (0.992 on validation). Traffic spikes, database throttling and
  Lambda degradation hold across the held-out bands; dependency failure fell to 54% recall, because the shifted mix
  changes Order's latency, and most misses were called cascades. All 30 cascades were recognized, a median of 58.5 s
  after two faults were active together.
- **The detector alone is fragile.** Under the shifted mix the Isolation Forest flagged every test window; the
  classifier having to agree is what keeps the false alarms at 2.4%.
- **Diagnosis.** 97.6% of the 2,095 claims in 296 Bedrock diagnoses trace to their input, and 0.46% of mentions were
  hallucinated. In a blind comparison, runbooks cut actions that are wrong about this stack from 15 lists in 30 to 2.
- **Latency.** About four minutes from a fault's start to its stored diagnosis (median 249.5 s), half of it waiting for
  CloudWatch's metrics to settle.
- **Cost.** $5.6 × 10⁻⁷ per inference, with nothing running between calls, and $0.28 per experiment. At 1 request a
  second the shop and its monitoring together cost about $56 a month at list price.

**What this supports:** generalization across held-out regions of the simulator's parameter space, with a weakness to
workload shift. It says nothing about real production incidents. The full Evaluation Integrity Statement, with its
evidence, is in [Docs/BASELINE_AND_INTEGRITY.md](Docs/BASELINE_AND_INTEGRITY.md).

![The classifier's margin over the threshold rule, by fault type, with the false alarms it costs](Docs/images/m9-6/fig4_baseline_margins.png)

![Fault to stored diagnosis takes about four minutes, half of it CloudWatch's two-minute settle](Docs/images/m9-6/fig6_latency_breakdown.png)

The detailed results: [detection and classification](Docs/TEST_SET_RESULTS.md), [the threshold baseline and evaluation
integrity](Docs/BASELINE_AND_INTEGRITY.md), [GenAI quality](Docs/GENAI_EVALUATION.md), [cost and
performance](Docs/COST_AND_PERFORMANCE.md), and [latency with the report figures](Docs/LATENCY_AND_FIGURES.md). How the
test set was scored, and why: [Decisions/EVALUATION.md](Decisions/EVALUATION.md).

## How it works

```mermaid
flowchart LR
  runner["Runner host<br/>simulator and workload"] -->|requests and faults| api
  subgraph shop["The monitored shop"]
    api["API Gateway"] --> svc["Product, Cart, Order<br/>and Payment Lambdas"]
    svc --> ddb[("DynamoDB")]
  end
  svc -->|telemetry| logs["CloudWatch Logs"]
  logs -->|shipper| raw[("S3 raw records")]
  logs -->|forwarder| queue["EventBridge, SQS<br/>and the Aggregator"]
  metrics["CloudWatch metrics"] -->|extractor| snap[("S3 metric snapshots")]
  queue --> wb["Window builder<br/>a window a minute"]
  snap --> wb
  wb -->|WindowReady| diag["Diagnosis Lambda<br/>Isolation Forest, then classifier"]
  diag --> store["Incident store"]
  store -->|explain| bedrock["Bedrock<br/>Claude Sonnet 4.6"]
  wb -->|health| tbl[("Incidents table")]
  store --> tbl
  tbl --> readapi["Read API"] --> console["SRE console"]
  raw --> dataset[("Dataset v1")]
  dataset --> sm["SageMaker training"]
  sm -->|model packages| diag
```

The runner host sends steady traffic to the shop and injects faults on schedule. Every request prints one structured
telemetry line. A shipper files the lines in S3, where they became dataset `v1`, on which the models were trained in
SageMaker. Live, a second copy of every line flows through EventBridge and SQS to a window builder, which turns each
minute into a 106-column feature window once CloudWatch's metrics for it are in. The Diagnosis Lambda scores each
window, the incident store groups flagged minutes into incidents and asks Bedrock to explain each one, and the SRE
console shows the prediction, the diagnosis and the injected ground truth side by side.

### The shop and its telemetry

Four services (Product, Cart, Order and Payment) behind one REST API, on Lambda and DynamoDB, in one shared stack.
Every request emits one JSON record against a closed schema that separates what a monitor can observe (Tier 1, which
may become features) from ground truth (Tier 2, which never may), and a metrics extractor adds the CloudWatch counts a
handler can't see, such as DynamoDB throttles. Details: [APPLICATION.md](Docs/APPLICATION.md),
[TELEMETRY_CONTRACT.md](Docs/TELEMETRY_CONTRACT.md). Why: [Decisions/SHOP_AND_TELEMETRY.md](Decisions/SHOP_AND_TELEMETRY.md).

### The incident simulator

A Python tool that injects incidents on schedule: traffic spikes, real DynamoDB throttling (reading a provisioned
table past its capacity), Lambda slowdowns, payment failures, and cascades of several at once. Every run writes a
manifest, its ground truth, which never reaches the models. Details:
[SIMULATOR_INTERFACE.md](Docs/SIMULATOR_INTERFACE.md), [DB_THROTTLING_INJECTOR.md](Docs/DB_THROTTLING_INJECTOR.md),
[CASCADE.md](Docs/CASCADE.md). Why: [Decisions/SIMULATOR.md](Decisions/SIMULATOR.md).

### Dataset v1 and evaluation integrity

1,070 experiments, most of them ten minutes long, all sent from one EC2 instance at 20 requests a second: 700 for
training and validation, then a 350-run test set on later days and a 20-run stress slice. The test set's magnitudes
are interleaved with the training bands, it shifts the traffic mix and adds confounders and 2- and 12-minute faults,
and a guard fails the build if a ground-truth field reaches the features. Details: [DATASET.md](Docs/DATASET.md), [TRAINING_SET.md](Docs/TRAINING_SET.md),
[TEST_SET.md](Docs/TEST_SET.md), [EVALUATION_INTEGRITY.md](Docs/EVALUATION_INTEGRITY.md),
[LABELING.md](Docs/LABELING.md), [FEATURE_MATRIX.md](Docs/FEATURE_MATRIX.md). Why: [Decisions/DATASET.md](Decisions/DATASET.md).

### Detection and classification

An Isolation Forest flags anomalous minutes, and a logistic regression names one of five incident types (it beat
XGBoost on validation). Both are trained in SageMaker and served from a Lambda, with no SageMaker endpoint. A threshold
rule, Model 0, is the floor they are measured against. Details: [DETECTION.md](Docs/DETECTION.md),
[CLASSIFICATION.md](Docs/CLASSIFICATION.md) (the classifier on validation), [ML_INFERENCE.md](Docs/ML_INFERENCE.md).
Why: [Decisions/ML.md](Decisions/ML.md).

### Diagnosis with Bedrock

Claude Sonnet 4.6 on Bedrock turns the classified incident and its metrics into a summary, a root cause, evidence and
recommended actions. A schema lets each evidence bullet cite only its input's metrics, a self-check holds every claim
to that input, symptom order is worded as an observed sequence rather than causation, and a runbook per incident type
informs the actions. Details: [DIAGNOSIS_CONTRACT.md](Docs/DIAGNOSIS_CONTRACT.md). Why: [Decisions/GENAI.md](Decisions/GENAI.md).

### The live path

The window builder announces each complete minute on an EventBridge bus. The Diagnosis Lambda counts a minute only
when the forest and the classifier agree, and the incident store opens and closes incidents, asks Bedrock to explain
each, and keeps each record beside its ground-truth reference. Details: [PIPELINE.md](Docs/PIPELINE.md),
[LIVE_DIAGNOSIS.md](Docs/LIVE_DIAGNOSIS.md), [INCIDENT_STORE.md](Docs/INCIDENT_STORE.md),
[INCIDENT_FEED.md](Docs/INCIDENT_FEED.md). Why: [Decisions/LIVE_PATH.md](Decisions/LIVE_PATH.md).

### The console

A static web console, run from the presenting laptop, reads one JSON object from the dashboard read API and shows the
system's health, the active incident, Bedrock's diagnosis, and the model's prediction beside the injected ground truth.
Details: [DASHBOARD_CONTRACT.md](Docs/DASHBOARD_CONTRACT.md), the [console's README](AnomalyPulse/console/README.md).
Why: [Decisions/CONSOLE.md](Decisions/CONSOLE.md).

## Running it

- **The deployment no longer exists:** every stack and its data were deleted on 2026-12-08, the day after the demo,
  so the dashboard URL and the shop's API no longer answer. What was deleted, and in what order:
  [Docs/DEMO_RUNBOOK.md](Docs/DEMO_RUNBOOK.md), "Teardown after the course".
- **AWS access, deploying the eight stacks, and every test suite:** [Docs/OPERATIONS.md](Docs/OPERATIONS.md).
- **An experiment:** [Docs/SIMULATOR_INTERFACE.md](Docs/SIMULATOR_INTERFACE.md), sent from the runner host
  ([Docs/DATASET.md](Docs/DATASET.md), "The runner host").
- **The live demo, step by step** (it ran on 2026-12-07): [Docs/DEMO_RUNBOOK.md](Docs/DEMO_RUNBOOK.md). Why:
  [Decisions/DEMO.md](Decisions/DEMO.md).

## Repository layout

| Path | What's there |
|---|---|
| [`AnomalyPulse/services/`](AnomalyPulse/services/) | The four service Lambdas |
| [`AnomalyPulse/layers/telemetry/`](AnomalyPulse/layers/telemetry/) | The telemetry schema and validator, and the fault reader every handler uses |
| [`AnomalyPulse/simulator/`](AnomalyPulse/simulator/) | The incident simulator, the batch runner, and the dataset's queues and integrity controls |
| [`AnomalyPulse/labels/`](AnomalyPulse/labels/), [`features/`](AnomalyPulse/features/) | Window labels, and the feature matrix with its leakage guard |
| [`AnomalyPulse/ml/`](AnomalyPulse/ml/) | SageMaker training and the Diagnosis Lambda |
| [`AnomalyPulse/genai/`](AnomalyPulse/genai/) | The Bedrock explanation layer, its runbooks and its evaluation |
| [`AnomalyPulse/pipeline/`](AnomalyPulse/pipeline/) | The live pipeline's three Lambdas |
| [`AnomalyPulse/incidents/`](AnomalyPulse/incidents/) | The incident store, the feed check and the live check |
| [`AnomalyPulse/dashboard/`](AnomalyPulse/dashboard/), [`console/`](AnomalyPulse/console/) | The dashboard read API and the SRE console |
| [`AnomalyPulse/cost/`](AnomalyPulse/cost/), [`report/`](AnomalyPulse/report/) | The cost measurement and the report figures |
| [`AnomalyPulse/infra/`](AnomalyPulse/infra/) | One folder per CloudFormation (SAM) stack, the runner host's included |
| [`Docs/`](Docs/) | How each part works, and the results |
| [`Decisions/`](Decisions/README.md) | Why it was built this way, dated |

Some names carry the ticket that made them, such as `AnomalyPulse/ml/m9_2_metrics.py` (M9-2) or `Docs/images/m9-6/`
(M9-6): [Docs/PROJECT_HISTORY.md](Docs/PROJECT_HISTORY.md) says what each ticket was.

## Team

Five people built AnomalyPulse in ten milestones, from September to December 2026. Each was assigned these areas:

| | Assigned |
|---|---|
| Jake | The shared stack, the telemetry contract and S3 landing zone, the simulator framework, the dataset harness and runner host, SageMaker training and the Diagnosis Lambda, the dashboard read API, the live pipeline, cost and performance, the demo environment and runbook |
| Josh | The Product service, the workload and traffic spike, generating the training and test sets, the Bedrock diagnosis and its runbooks, the incident feed, the GenAI evaluation, the demo script and deck |
| Linu | The Cart service, the DB-throttling injector, the evaluation-integrity controls, the SRE console and its live wiring, latency and the report figures, the console's demo polish |
| Melisa | The Order service, cascade orchestration, window labeling, anomaly detection, live detection and classification, the detection and classification metrics, the demo's detection segment |
| Rachel | The Payment service and the metrics extractor, the payment-failure and Lambda-degradation injectors, the feature matrix and its leakage guard, the classifier and Model 0, the incident store, the baseline and integrity report, the demo's injection choreography |

Ticket by ticket, with dates and pull requests: [Docs/PROJECT_HISTORY.md](Docs/PROJECT_HISTORY.md).

## Future work

Half of the four minutes from fault to diagnosis is the pipeline waiting for CloudWatch, and a classifier on the 87
feature columns that come from the request records alone could name a fault about two minutes sooner, if its accuracy
holds. The detector would also need recalibrating whenever normal traffic changes. The options, and an order to try
them in: [Docs/FUTURE_WORK.md](Docs/FUTURE_WORK.md).
