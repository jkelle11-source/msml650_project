# Detect and classify on the live path

**Lambda:** `anomalypulse-diagnosis` ([`AnomalyPulse/ml/diagnosis/`](../AnomalyPulse/ml/diagnosis/): `handler.py`,
`incident.py`, `forbidden_names.json`) · **Stack:** `anomalypulse-ml`
([`AnomalyPulse/infra/ml/template.yaml`](../AnomalyPulse/infra/ml/template.yaml))

How each live window goes through the Isolation Forest, then the classifier, inside the Diagnosis Lambda, what comes
back, and the rule that groups diagnosed minutes into incidents. The windows come from the pipeline
([PIPELINE.md](PIPELINE.md)), the models from [DETECTION.md](DETECTION.md) and [CLASSIFICATION.md](CLASSIFICATION.md),
the loader from [ML_INFERENCE.md](ML_INFERENCE.md); the incident store acts on the replies
([INCIDENT_STORE.md](INCIDENT_STORE.md)). Why the rules are what they are: [Decisions/LIVE_PATH.md](../Decisions/LIVE_PATH.md).

---

## The path

```text
window builder  → WindowReady event on bus anomalypulse-pipeline          (the pipeline)
  → rule anomalypulse-window-ready-to-diagnosis → Diagnosis Lambda (async)
      window → Tier-1 guard → detector (anomaly_iforest)
             → if anomalous: classifier (incident_type) → incident_type, confidence
  → on success: the reply goes back to the pipeline bus as a Lambda destination event   (the incident store subscribes)
  → on failure (3 tries), or if EventBridge can't deliver it within the hour:
      the event goes to the anomalypulse-diagnosis-failed queue (alarmed)
```

- **Two pointers, one cold start.** The Lambda loads the classifier from `ANOMALYPULSE_MODEL_POINTER`
  (`/anomalypulse/ml/models/incident_type`) and the detector from `ANOMALYPULSE_DETECTOR_POINTER`
  (`/anomalypulse/ml/models/anomaly_iforest`). Both load through the same `load_model`, with all its checks. Startup
  also refuses a detector that isn't a `detector`, or one whose `columns` differ from the classifier's: one window
  feeds both models.
- **The classifier runs only on flagged windows.** A window the detector clears comes back `NORMAL` with no
  probabilities.
- **Direct calls get the same answer.** A direct `{"windows": [...]}` call to the deployed Lambda goes detector →
  classifier too, and gets the reply below, but writes no latency metric line: its windows can be days old, and their
  latency would swamp the live path's. Only with no detector configured (`ANOMALYPULSE_DETECTOR_POINTER` and
  `ANOMALYPULSE_DETECTOR_DIR` unset) does the Lambda answer with the classifier alone ([ML_INFERENCE.md](ML_INFERENCE.md)).
- **The Lambda keeps no state.** A repeated or out-of-order window gets the same answer each time. Grouping minutes
  into incidents is `incident.py`'s rule (below), which the incident store runs against what it stores.

**How the incident store subscribes:** a rule on `anomalypulse-pipeline` matching source `lambda`, detail-type
`Lambda Function Invocation Result - Success`, and `detail.requestContext.functionArn` (prefix
`arn:aws:lambda:us-east-2:<account>:function:anomalypulse-diagnosis`). The reply is under `detail.responsePayload`.

## The reply

To a WindowReady event, or a direct `{"windows": [...]}`:

```json
{"model":    {"task": "incident_type", "estimator": "logistic_regression", "job": "…", "version_id": "…"},
 "detector": {"task": "anomaly_iforest", "estimator": "isolation_forest", "job": "…", "version_id": "…",
              "threshold": -0.3695},
 "key": "pipeline/windows/dt=2026-11-06/minute=14-11.json",
 "predictions": [{
   "window_start": "2026-11-06T14:11:00.000Z",
   "anomalous": true, "score": -0.52,
   "label": "TRAFFIC_SPIKE",
   "probabilities": {"CASCADING_FAILURE": 1e-06, "…": "…", "TRAFFIC_SPIKE": 0.97},
   "incident_type": "TRAFFIC_SPIKE", "confidence": 0.97,
   "latency": {"window_end": "2026-11-06T14:12:00.000Z", "announced_at": "2026-11-06T14:14:46.000Z",
               "diagnosed_at": "2026-11-06T14:14:47.250Z", "since_window_end_s": 167.25, "since_announced_s": 1.25}
 }],
 "inference_ms": 1.9, "detect_ms": 1.2, "classify_ms": 0.6}
```

| Field | Meaning |
|---|---|
| `anomalous`, `score` | The detector's answer: `score` is `score_samples`, anomalous when below `detector.threshold` |
| `label`, `probabilities` | The classifier's answer when it ran; `"NORMAL"` and `null` when the detector cleared the window |
| `incident_type`, `confidence` | **The output.** Set only when the detector flags the window *and* the classifier names an incident; `confidence` is that label's probability. Otherwise both are `null` |
| `latency` | Below |

**Why both must agree.** On validation's live-built windows ([PIPELINE.md](PIPELINE.md), "On the minutes only the live
path scores"), the detector alone keeps flagging for about 3 minutes after a fault ends, and flags the first full
minute after idle time. The classifier names an incident in only 78 of 112 first recovery minutes, 24 of 56 second
ones and 2 of 138 third ones, and calls both after-idle minutes NORMAL. A minute the classifier names but the detector
clears is `null` too: the detector comes first.

**Errors** are the loader's (`BadWindow`, `BadModel`; [ML_INFERENCE.md](ML_INFERENCE.md)). Live, an event that fails
is retried twice by Lambda, then put in `anomalypulse-diagnosis-failed` (kept 14 days), and the alarm
`anomalypulse-diagnosis-failed` goes off. An event EventBridge can't hand to the Lambda at all (a missing permission,
throttling) lands in the same queue after an hour of retries: it is the rule's dead-letter queue, so no window is
dropped unseen.

## The Tier-1 guard on the live path

The Feature/Label Boundary guard (`features.guard`) can't run in the Lambda: its image is built from `ml/` alone, and
the guard reads the field catalog, the manifest schema and the injector registry. So `write_forbidden_names.py` copies
the guard's list into `forbidden_names.json`, and the Lambda checks two things against it, with the guard's own
whole-word rule:

1. **Every model's `columns`, at startup.** A package with a Tier-2 column is never loaded (`BadModel`).
2. **Every window's keys, on every call.** A window with a Tier-2 key is refused (`BadWindow: forbidden columns in
   the window: …`). `build_vector` would refuse any name outside the model's columns anyway; this one names the
   leak.

`test_handler.py` keeps the copy honest. It fails while `forbidden_names.json` differs from
`guard.forbidden_names()`, and it checks that all 106 real feature columns pass the Lambda's check. Rerun
`python ml/diagnosis/write_forbidden_names.py` after any change to the catalog, the schema or an injector, and
commit the file.

The reply carries `incident_type`, which is a Tier-2 name *as a feature*. It is the model's output, never an input,
so the guard doesn't apply to it.

## Detection latency (plan §16)

Each window's reply holds `latency`, and each window of a WindowReady event also writes one log line in
CloudWatch's embedded metric format (a direct call writes none, above). Lambda turns that line into metrics in the
namespace `AnomalyPulse/Diagnosis` (dimension `Function`), with no API call and no extra permission:

| Metric | What it measures |
|---|---|
| `SinceWindowEndSeconds` | From the end of the window's minute to its diagnosis: the live path's share of detection latency. Expect about 2¾ min (the window waits for the minute's CloudWatch snapshot, [PIPELINE.md](PIPELINE.md)), plus the call |
| `SinceAnnouncedSeconds` | From the WindowReady event to the diagnosis: EventBridge, the async queue and the Lambda (cold starts included) |
| `InferenceMs` | Building the vectors, the detector and the classifier |
| `Anomalous`, `Incident` | 1 or 0 for the window: flagged by the detector; given an `incident_type` |

**End-to-end detection latency,** from the fault's start to its first incident minute, needs the fault's start. That
is ground truth (Tier-2), so the Lambda never sees it; the evaluation joins it offline
([LATENCY_AND_FIGURES.md](LATENCY_AND_FIGURES.md)).

Logs Insights on `/aws/lambda/anomalypulse-diagnosis`:

```text
filter event = "diagnosis"
| stats count(*) as windows, sum(Anomalous) as flagged, sum(Incident) as incident_minutes,
        pct(SinceWindowEndSeconds, 50) as end_p50_s, pct(SinceWindowEndSeconds, 90) as end_p90_s,
        max(SinceWindowEndSeconds) as end_max_s, pct(SinceAnnouncedSeconds, 50) as announced_p50_s
```

```text
filter event = "diagnosis"
| fields window_start, anomalous, score, label, incident_type, confidence, SinceWindowEndSeconds
| sort window_start asc
```

## Opening and closing incidents

`incident.step(state, prediction) -> (state, changes)` is a pure function that the incident store calls on each
reply's predictions, in `window_start` order, with the state it stored:

- **A minute counts** when it has an `incident_type` (detector and classifier agree).
- **Opens** on the first minute that counts; `started_at` is that minute.
- **Stays open** through minutes that count. Its `incident_type` is the type with the most counted minutes so
  far, a tie going to the type counted most recently, and its `confidence` is that type's latest. A cascade
  goes `DATABASE_THROTTLING`, then `CASCADING_FAILURE` once that has as many minutes, reported as
  `type_changed`. A type the classifier names only as a fault lets go doesn't replace the fault's.
- **Closes** after `CLOSE_AFTER` (2) minutes in a row that don't count, or when the next window comes more than 2
  minutes after the last minute that counted. Gaps happen: the window builder announces no window with an empty
  value, so idle traffic leaves holes. `ended_at` is the end of the last minute that counted.
- **Repeats and stragglers** (EventBridge keeps no order) are ignored: a window not newer than the last one applied
  changes nothing.
- `changes` lists `opened`, `type_changed` and `closed`. The incident store calls Bedrock on the first two
  ([DIAGNOSIS_CONTRACT.md](DIAGNOSIS_CONTRACT.md), "The baseline, the metrics and when to call").

**On validation.** `v1`'s 140 validation runs (slots 561–700) were rebuilt as the live stream, as
[PIPELINE.md](PIPELINE.md) measured them ("How it was measured"), in the order they ran. Their 1,400 complete windows
went through this Lambda's code with the served classifier and forest, then through `incident.py` in window order:

- **Every fault run opened exactly one incident** (112 of 112), and none split in two. No incident opened on a NORMAL
  run, or anywhere away from a fault.
- **It opens in the fault's first minute or the next** (its `started_at` within 50 s of the fault's start, the median
  by type within 14 s) and **ends 1–2 minutes after the fault does** (a median 25–92 s after the fault's end by type,
  at most 160 s): the classifier's recovery tail.
- **Its type at the close is the run's own in 112 of 112**, with 13 `type_changed`, all cascades becoming
  `CASCADING_FAILURE`.
- **Per window,** 502 of the 510 fault windows get their run's type. The other 8 are each their run's first labeled
  fault minute. Of 375 NORMAL-labeled windows, 2 get a type, both minutes in which a fault was active for under half
  the minute.

`CLOSE_AFTER` is the one setting. Raise it if live runs show incidents splitting.

## Deploying

The pipeline stack (`anomalypulse-pipeline`) must already be deployed: the rule and the destination name its bus.

```bash
cd AnomalyPulse
python -m pytest -q ml/diagnosis ml/job/test_detectors.py           # no AWS

# 1. Promote the forest as the detector (its packaged 1%-of-healthy threshold, -0.3695).
python -m ml.launch promote anomalypulse-train-iforest-20261031T224214Z --dry-run
python -m ml.launch promote anomalypulse-train-iforest-20261031T224214Z

# 2. Deploy (admin: it changes an IAM role). Do this after step 1, or every cold start fails reading
#    a pointer that isn't there.
cd infra/ml && sam build && AWS_PROFILE=admin sam deploy

# 3. A direct call: the reply has "detector", and each prediction "incident_type". It writes no
#    metric line (only WindowReady events do).
aws lambda invoke --function-name anomalypulse-diagnosis --cli-binary-format raw-in-base64-out \
  --payload file://event.json reply.json --profile dev
```

**The role's event lock.** Lambda puts the destination events as the function's role, and the role may put only
`lambda` / `Lambda Function Invocation Result - Success` events: the pipeline's event locks ([PIPELINE.md](PIPELINE.md),
"The event locks"), without their `'Null'` lines. When the destination is created, Lambda checks the role's
`PutEvents` with no source or detail-type, and those lines refused the check: the first deploy failed with
`CREATE_FAILED` on `DiagnosisFunctionEventInvokeConfig`, "The function execution role does not have permissions to
call PutEvents", and rolled back. The lines add nothing here: EventBridge fails any entry without a `Source` and
`DetailType`, so every event that lands carries both, and `ForAllValues` holds each to the allowed value.

**After a deploy that recreates the destination,** check that its events get through: the function's
`DestinationDeliveryFailures` metric (namespace `AWS/Lambda`) must stay at 0. If it doesn't, the lock's values don't
match what Lambda sends: remove the `Condition` block in `diagnosis-destinations`, and record the change with the IAM
checks ([PIPELINE.md](PIPELINE.md), "IAM at each hop").

## Checking a live run

Send the traffic from the runner host, never a laptop ([DETECTION.md](DETECTION.md), "Where live traffic comes
from"), and start it at least 6 minutes before the fault (`--baseline 360`), so the first windows aren't after-idle
ones. About 5 minutes after the run ends, `python3 -m incidents.live_check` checks its minutes and its incident
([INCIDENT_STORE.md](INCIDENT_STORE.md), "Checking a live run"). One run of each injector, back to back, from
`AnomalyPulse/infra/runner` (each `--` starts the next when the one before ends, and a failed one stops the rest):

```bash
bash drive.sh run taxonomy \
  start-incident --type noop --duration 300 --baseline 360 --created-by "$USER" -- \
  start-incident --type db-throttling --intensity 0.7 --band 3.5 4.5 --duration 300 --baseline 360 --created-by "$USER" -- \
  start-incident --type lambda-degradation --intensity 0.7 --band 800 1100 --duration 300 --target order-service \
    --baseline 360 --created-by "$USER" -- \
  start-incident --type payment-failure --intensity 0.7 --band 500 1500 --duration 300 --baseline 360 --created-by "$USER" -- \
  start-cascade --spec simulator/cascades/example.json --created-by "$USER"
```

The `noop` run opens no incident. Each fault run opens one, which closes as `DATABASE_THROTTLING`,
`LAMBDA_DEGRADATION`, `DEPENDENCY_FAILURE` and `CASCADING_FAILURE` (the cascade's first minutes may read as its first
fault's type).

## Evidence

- 2026-11-06, one live traffic spike (`exp-20261106T234446Z-809e`, ×6–8, 5 minutes): the fault's 5 full minutes and
  the first minute after it came back `TRAFFIC_SPIKE` (0.987–1.0); `incident.py` opened one incident on them and
  closed it 74 s after the fault ended; no other minute had an incident type. Each window was diagnosed 169–177 s
  after its minute ended, with no errors and no failed or dropped deliveries.
- 2026-11-07, one live run of each injector plus a NORMAL run, on training bands at intensity 0.7: each fault run
  opened exactly one incident, closed as its own type (opened 1–43 s after its fault started), and the NORMAL run
  opened none; 0 errors and an empty failure queue throughout. These runs sent traffic from a laptop, and the forest
  flagged 7 of the NORMAL run's 16 minutes, all called `NORMAL` by the classifier, which is how runner-only traffic
  was found ([DETECTION.md](DETECTION.md)). The cascade changed type 3 times on the way, so the incident store caps its
  Bedrock calls.
- Every run since (the incident store's and console's live checks, the test set's 371 runs, the demo's takes) has gone
  through this path ([INCIDENT_STORE.md](INCIDENT_STORE.md), [LATENCY_AND_FIGURES.md](LATENCY_AND_FIGURES.md)).
