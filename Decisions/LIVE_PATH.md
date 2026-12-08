# Decisions: the live path

The live pipeline, the Diagnosis Lambda's rule, the incident store and the feed. What is true now is in
[PIPELINE.md](../Docs/PIPELINE.md), [LIVE_DIAGNOSIS.md](../Docs/LIVE_DIAGNOSIS.md),
[INCIDENT_STORE.md](../Docs/INCIDENT_STORE.md) and [INCIDENT_FEED.md](../Docs/INCIDENT_FEED.md).

## 2026-11-01 · A second subscription filter feeds EventBridge and SQS, beside the shipper

**Decided:** A second subscription filter on each service log group feeds a forwarder Lambda, then an EventBridge bus,
an SQS queue and an Aggregator, so every record passes through the queue. The pipeline is a stack of its own and never
replaces the shipper; the Diagnosis Lambda subscribes to WindowReady events on the bus.
**Why:** The shared stack was frozen until the test set existed, and the test set's telemetry had to reach S3 the way
training's did ([DATASET.md](DATASET.md)). SQS lets a burst wait instead of being lost, and its backlog is the plan's
measure. A schedule reading `raw/` was rejected: SQS would carry one message a minute, and `raw/` keys carry no
minute, so every run would list the whole day's files. A filter can't send to EventBridge or SQS directly, hence the
forwarder. A subscription adds a rule without changing the pipeline's code.
**Where:** M8-1 (#28), PR #90; [PIPELINE.md](../Docs/PIPELINE.md).

## 2026-11-01 · Each minute is built twice: health first, the full window once its snapshot lands

**Decided:** The window builder writes each minute's health, for the dashboard, from the request records just after the
minute ends, and the full 106-column window, for the models, about 2¾ minutes after it ends.
**Why:** The models refuse a window with any empty value, and its CloudWatch columns exist only after the metrics
extractor's 2-minute settle. Holding the dashboard back for them would trip its `NO_DATA` rule, which fires at 3
minutes. The cost is a live detection about 2¾ minutes after the first flagged window ends.
**Later:** The test set measured the whole chain at a median of 249.5 s from fault to stored diagnosis, half of it the
CloudWatch settle ([LATENCY_AND_FIGURES.md](../Docs/LATENCY_AND_FIGURES.md)).
**Where:** M8-1 (#28), PR #90; [PIPELINE.md](../Docs/PIPELINE.md), "When a minute's window is ready".

## 2026-11-01 · `build_matrix` runs unchanged on the live path

**Decided:** Live windows are built by the dataset's own `build_matrix`. With no labels, their temporal columns look
back over every earlier minute.
**Why:** On validation rebuilt as a live stream, this changes one classifier answer and one detector answer. A rule
skipping the minute after idle time would remove only the second, and matching training more closely would take the
labels or the manifest, which must never shape the models' input.
**Where:** M8-1 (#28); [PIPELINE.md](../Docs/PIPELINE.md), "Live windows and training windows".

## 2026-11-05 · Event locks on the bus; `ListBucket` on the whole bucket accepted

**Decided:** Each sender may put only its own events on the pipeline bus (`ForAllValues` and `Null` conditions on
source and detail-type). The window builder keeps `ListBucket` on the whole telemetry bucket.
**Why:** Without the locks, the forwarder could put a WindowReady event and make the Diagnosis Lambda score a made-up
window; IAM's policy simulator caught it (2 of 41 checks failed). Without `ListBucket`, S3 answers a missing key with
403 instead of 404, and the window builder reads only a 404 as "not there yet"; the grant lists key names, never
contents, and narrowing it would mean listing calls in place of reads.
**Where:** M8-1 (#28), its IAM review; [PIPELINE.md](../Docs/PIPELINE.md), "IAM at each hop".

## 2026-11-05 · `NO_DATA` while telemetry is late

**Decided:** With Linu: each window-builder run records whether the late-telemetry alarm is on, and the dashboard
answers `NO_DATA` while it is.
**Why:** The console couldn't tell an idle system from a stuck pipeline, and a late minute's numbers may be missing
records. The console needed no change: `NO_DATA` already means "don't trust these numbers".
**Where:** PR #91; [PIPELINE.md](../Docs/PIPELINE.md), "When telemetry is late".

## 2026-11-06 · A minute counts only when the forest flags it and the classifier names a fault

**Decided:** The Diagnosis Lambda runs the Isolation Forest first and the classifier only on the windows it flags, and
gives a window an `incident_type` only when both agree.
**Why:** On validation's live-built windows the forest alone keeps flagging for about 3 minutes after each fault and
flags the first minute after idle time; the classifier lets go sooner and calls the after-idle minutes NORMAL.
Requiring both removed most of that tail: every fault run opened exactly one incident of its own type (112 of 112),
and no healthy run opened one.
**Later:** Live traffic from a laptop made the forest flag about half of the healthy minutes; the classifier kept every
one of them from opening an incident ([ML.md](ML.md)).
**Where:** M8-2 (#29), PR #93; [LIVE_DIAGNOSIS.md](../Docs/LIVE_DIAGNOSIS.md).

## 2026-11-08 · An incident reports the type with the most minutes, not the latest minute's

**Decided:** `incident.py` opens an incident on its first counted minute, closes it after 2 minutes that don't count,
and reports the type with the most counted minutes so far, a tie going to the most recent.
**Why:** As a fault ends, the classifier often names a different type for its last minute or two. On validation
rebuilt as the live stream, taking each minute's type closed 21 of 112 incidents with the wrong type (13 of 21
dependency failures as `LAMBDA_DEGRADATION`) and made 36 type changes, 23 after the fault had ended, each a Bedrock
call explaining the wrong type. The most-minutes type closed all 112 as their run's.
**Where:** M8-2 (#29) proposed the rule, M8-3 adopted it; PR #97; [LIVE_DIAGNOSIS.md](../Docs/LIVE_DIAGNOSIS.md),
"Opening and closing incidents".

## 2026-11-08 · The incident store is its own stack, one event at a time

**Decided:** The incident store is a stack of its own (`anomalypulse-incidents`), not part of the explanation stack,
and its Lambda runs with reserved concurrency 1.
**Why:** Two minutes processed at once could read the same state and lose one.
**Where:** M8-3 (#30), PR #98; [INCIDENT_STORE.md](../Docs/INCIDENT_STORE.md).

## 2026-11-08 · The baseline, the metrics and when to call Bedrock

**Decided:** Jake agreed the three rules on #30, from the GenAI contract's proposals with three changes: the baseline
also leaves out minutes the detector flagged, the three standard metrics come after the others, and an incident makes
at most 5 calls. The baseline is the mean of the last 5 healthy windows, fixed when the incident opens; at most 10
metrics go to Bedrock, moved and type-signal metrics first; Bedrock is called whenever the stored diagnosis isn't for
the incident's current type.
**Why:** The detector flags for minutes after a fault and the first minute after idle time, so a minute it flags is no
clean baseline even when the classifier calls it NORMAL. A cap should drop context before it drops evidence. Five
calls cover the opening, the type changes (a cascade changed type 3 times on the first live run of every injector) and
a retry after a failed call, without letting one incident run up Bedrock's bill.
**Where:** M8-3 (#30), PR #98;
[DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md), "The baseline, the metrics and when to call".

## 2026-11-08 · `affected_services` only grows while an incident is open

**Decided:** An incident's `affected_services` starts as its opening minute's list, and each counted minute adds the
services that cross a line, never removing one.
**Why:** Replacing it with each counted minute's list let the last counted minute shrink it. That minute is often the
first one after the fault, when nothing crosses any more and the rule falls back to the one service that rose most: the
first live spike's record ended as `["order-service"]`, and 88 of validation's 112 replayed records ended with one
service.
**Where:** M8-3 (#30), PR #98 and #100; [DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md).

## 2026-11-08 · The ground-truth reference comes from the experiment lock

**Decided:** When an incident opens, the store reads the running experiment's id from the experiment lock and keeps it
beside the prediction, never inside it or Bedrock's input. No lock means a real incident; a failed read fails the event.
**Why:** Telemetry carries no experiment id, by design, and a wrong reference would be worse than none.
**Later:** An incident opens about 4 minutes after its first minute starts, so 4 of the test set's incidents carry the
next run's id; the evaluation matches incidents to runs by their first minute instead
([LATENCY_AND_FIGURES.md](../Docs/LATENCY_AND_FIGURES.md)).
**Where:** M8-3 (#30), PR #98; [INCIDENT_STORE.md](../Docs/INCIDENT_STORE.md).

## 2026-11-08 · Each diagnosis keeps its input, and a flagged one is retried once per type

**Decided:** At Josh's request for the incident feed, the store keeps the input each diagnosis was made from, and
retries a diagnosis whose self-check found an unsupported claim or causal wording, once per incident type, resending
its input with the answer and the findings.
**Why:** The feed check needs the input to hold every shown claim to it. A retry lets a fixable answer be replaced; one
per type keeps retries from using up the calls a later type change needs.
**Later:** On the test set, 82 retries, 55 of them kept ([GENAI_EVALUATION.md](../Docs/GENAI_EVALUATION.md)).
**Where:** PR #102; [INCIDENT_STORE.md](../Docs/INCIDENT_STORE.md).

## 2026-11-08 · Wording and citation findings keep a diagnosis off the console

**Decided:** A stored diagnosis whose self-check found causal or ordering wording, or a bullet that cites no input
metric, is held back (`diagnosis: null`, "Severity pending") until an answer without them replaces it. Every other
finding is shown. From the review on 2026-11-09: a diagnosis made for the incident's earlier type is also held back
during a type change; a retry that clears what held a diagnosis back is kept even with a finding the feed shows; and a
bullet citing no metric is a `citation` finding, so it is retried and held back.
**Why:** Showing such a diagnosis would render an observed sequence as causation, or a claim that traces to nothing.
A type change writes the new type before its Bedrock call, so the old type's diagnosis would otherwise sit under the
new prediction.
**Where:** M8-4 (#31), PR #103 and its review; [INCIDENT_FEED.md](../Docs/INCIDENT_FEED.md).

## 2026-12-05 · Bedrock is asked again once the incident type's own signals show

**Decided:** Once per incident type, on a counted minute whose input shows one of the type's own signals moving that
the stored diagnosis's input didn't, the store asks Bedrock again with that minute's input, before any retry and
within the 5 calls.
**Why:** An incident opens on its first counted minute, and a fault that starts partway through a minute can be counted
before its own signals show: the throttling injector first spends DynamoDB's banked capacity, about 30 s. On
2026-12-01 and 12-05 the first minute had no throttled reads, and Bedrock named throttling from Cart's or Payment's
flat metrics; a minute later Products had over 5,000 throttled reads. Replayed on the four live throttling incidents,
the re-ask fires on 11-26, 12-01 and 12-05, and not on 12-04, whose first counted minute was already full throttling.
The affected-services extension decided the same day sends the throttled table in the first place
([GENAI.md](GENAI.md)).
**Later:** On demo day, 2026-12-07, it fired on five of the seven takes, those started at :24 to :43 past the minute,
the demo's among them, and each second diagnosis passed the self-check.
**Where:** M10-4 (#42), PR #125; [INCIDENT_STORE.md](../Docs/INCIDENT_STORE.md).
