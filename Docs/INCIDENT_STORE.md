# The incident store

**Code:** `AnomalyPulse/incidents/` · **Stack:** `infra/incidents/` (`anomalypulse-incidents`)

The Lambda `anomalypulse-incidents` takes each diagnosed minute, groups minutes into incidents with
`ml/diagnosis/incident.py`, asks `anomalypulse-explain` to explain each incident, and stores a record the dashboard
reads in the Incidents table. Its input is the Diagnosis Lambda's reply ([LIVE_DIAGNOSIS.md](LIVE_DIAGNOSIS.md)), what
it sends Bedrock is in [DIAGNOSIS_CONTRACT.md](DIAGNOSIS_CONTRACT.md), and how its records reach the console is in
[INCIDENT_FEED.md](INCIDENT_FEED.md). Why it works this way: [Decisions/LIVE_PATH.md](../Decisions/LIVE_PATH.md).

## The path of one event

1. **Event in.** The Diagnosis Lambda's success destination puts each reply on the pipeline bus. A rule
   (`anomalypulse-diagnosed-window-to-incidents`) hands the event to the Lambda. The reply is
   `detail.responsePayload`, and the feature window is `detail.requestPayload.detail.windows[0]` (read from the
   window's file in S3 if it is missing).
2. **Skip what it has seen.** A window not newer than the incident state's `last_window` changes nothing, so
   repeats and stragglers are harmless.
3. **Step.** `incident.step` returns the new state and `changes` (`opened`, `type_changed`, `closed`).
4. **Close the old incident.** When one window closes an incident after a gap and opens the next, `step`
   returns only the new incident's state, so the old one is closed from the state loaded before the call
   (`ended_at` = its last counted minute + 1 minute).
5. **Open.** The record is written first, with `diagnosis: null`, so the console shows "Severity pending". The
   baseline is fixed here, and the ground-truth reference is read from the experiment lock.
6. **Explain.** Up to 5 calls per incident. Whenever the stored diagnosis is not for the incident's current
   type: when it opens, at each `type_changed`, and on the next counted minute after a failed call. Build the input
   (`incidents/builder.py`), check it with `genai.contract.validate_input`, call `anomalypulse-explain`, and store the
   diagnosis with the input it was made from, or the error. A diagnosis that failed its self-check is stored, flagged.
   Two more calls are possible, each once per incident type:
   - **Re-asked once the type's own signals show.** On a counted minute whose input shows one of the type's own
     signals (`builder.TYPE_SIGNALS`) moving that the stored diagnosis's input didn't (`builder.new_evidence`),
     Bedrock is asked again with this minute's input. This comes before a retry. An incident opens on its first
     counted minute, and when a fault starts partway through a minute, that minute can count before the fault's own
     signals show: the database-throttling injector first spends DynamoDB's banked capacity (about 30 s), so the
     first counted minute can have no throttled reads yet. Types with no signals of their own (a traffic spike, a
     cascade) are never re-asked. The re-ask's diagnosis replaces the stored one unless it would be held back from
     the dashboard while the stored one is shown (`record.evidence_kept`). Each re-ask writes an `incident_reask` log
     line (its finding kinds or its error, and whether it was kept), and the type goes into `reasked_for`, also when
     the call failed.
   - **A retry for a flagged diagnosis.** When the stored diagnosis's self-check found something the input doesn't
     support (a number, time, service, claim, or a citation of a metric it lacks or of none) or causal or ordering
     wording (`record.RETRY_KINDS`, each finding's kind from `genai.self_check.kind`), the next counted minute resends
     the flagged diagnosis's own input with the answer and its findings (not a severity disagreement), and asks
     Bedrock to fix them ([DIAGNOSIS_CONTRACT.md](DIAGNOSIS_CONTRACT.md), "Revising an answer"). Its diagnosis
     replaces the flagged one if its self-check is clean (a severity disagreement alone doesn't count: the rubric's
     severity is reported anyway), or if the flagged one is held back from the dashboard and the retry has nothing
     that would hold it (`record.retry_kept`; [INCIDENT_FEED.md](INCIDENT_FEED.md)); otherwise the flagged one stays.
     Each retry writes an `incident_retry` log line: the flagged diagnosis's finding kinds, the retry's (or its
     error), and whether it was kept.
7. **State last.** The state item is written after everything else. If the Lambda dies before that, the retry
   repeats the minute (Bedrock may be called twice) instead of leaving an incident with no diagnosis and no
   retry.

## What it stores

Everything is in `anomalypulse-incidents` (SSM `/anomalypulse/tables/incidents/name`). The `HEALTH` partition is
the window builder's.

**One item per incident:** `pk = "INCIDENT"`, `sk = started_at`.

| Field | What it holds |
|---|---|
| `incident_id` | `inc-` plus `started_at`, the same for the whole incident |
| `status`, `ended_at` | `OPEN` or `CLOSED`; `ended_at` is `null` while open |
| `prediction` | The dashboard's shape: `incident_type`, `confidence`, `started_at`, `detected_at`, `affected_services`, `model` (`estimator`, `job`). `affected_services` only grows while the incident is open: the opening minute's list, plus each counted minute's services that cross the line |
| `diagnosis` | The dashboard's `diagnosis`, or `null` until Bedrock answers (or if it failed) |
| `diagnosis_input` | The input that diagnosis was made from, as `validate_input` accepted it, for the feed check; `null` until a diagnosis is stored |
| `diagnosis_for_type` | The incident type that diagnosis was made for |
| `bedrock_calls`, `retried_for`, `reasked_for`, `diagnosis_error` | Calls so far (at most 5, retries and re-asks included), the incident types whose flagged diagnosis has been asked for again, the incident types re-asked once their own signals showed (absent on records stored before 2026-12-05), and the last call's error (`for_type`, `type`, `message`), cleared by a good call |
| `evidence_metrics`, `self_check`, `runbook` | The explanation Lambda's other outputs, for the feed check and the evaluation |
| `experiment_id` | The ground-truth reference (Tier-2), at the top level and never inside `prediction` or Bedrock's input. Absent for a real incident, with no experiment running |
| `latency` | The first diagnosis's round trip: `window_end_to_diagnosis_s` (the first counted minute's end to its diagnosis), `diagnosis_to_stored_s` (that diagnosis, `detected_at`, to the first diagnosis stored), `bedrock_ms` (that call's) |

`detected_at` is the `latency.diagnosed_at` of the incident's first counted minute. `prediction.incident_type` is the
incident's own type (the most counted minutes), never the latest minute's label
([Decisions/LIVE_PATH.md](../Decisions/LIVE_PATH.md)).

**One state item:** `pk = "INCIDENT_STATE"`, `sk = "CURRENT"`. It holds `incident.py`'s state (also kept after an
incident closes, so the next window can be checked against it), the last 5 healthy windows (the classifier said
`NORMAL` and the detector did not flag the minute; from any run, however old), and the baseline fixed for the open
incident. It has its own `pk` so that a newest-first Query on `INCIDENT` never returns it.

**The ground-truth reference** comes from the experiment lock, read when the incident opens. A lock whose `expires_at`
has passed (a crashed run) is ignored. No lock means a real incident. A failed read fails the event, which lands in the
failure queue, instead of storing a wrong reference.

**When an incident closes.** Only when later minutes arrive: two in a row that don't count, or a window more than
2 minutes after the last minute that counted. Idle time announces no window, so if traffic stops within about
4 minutes of a fault's end (the last counted minute is often the first one after the fault, then two quiet minutes
must be announced), the record stays `OPEN` until the next traffic, and a console reading it would show an active
incident while the system is idle. The next run's first window then closes it with the right `ended_at`. A live run
should therefore keep traffic running at least 4 minutes after a fault ends; the simulator's default `--recovery` and
the cascade spec's `recovery_s` are both 300 s.

**For the dashboard.** `build_dashboard` treats any incident it is given as active (`active_incidents` is 1 and the
status is `INCIDENT`), so the live source must pass only an `OPEN` record. `incidents.record.to_incident` returns
the three fields it reads, with `diagnosis: null` while a diagnosis flagged for causal or ordering wording, or a
bullet that cites no input metric, is held back, and while the stored diagnosis was made for the incident's
earlier type: a type change writes the new type before its call ([INCIDENT_FEED.md](INCIDENT_FEED.md)).
Numbers come back from DynamoDB as `Decimal`; `record.from_dynamodb` converts them.

## Round-trip latency

Each stored diagnosis writes one embedded-metric log line (namespace `AnomalyPulse/Incidents`, dimension
`Function`) with `SinceWindowEndSeconds` (the minute's end to its diagnosis, about 170 s), `DiagnosisToStoredSeconds`
(the diagnosis to the record stored, including Bedrock's call), `RoundTripSeconds` (the two added) and `BedrockMs`,
each from the minute that triggered that call, so they can be totalled in Logs Insights with
`filter event = "incident_diagnosis"`. The record's `latency` keeps only the first diagnosis's, so its stretches
belong to one minute: the incident's first counted minute's end to its diagnosis (`detected_at`), then
`detected_at` to the first diagnosis stored, which includes the wait when a failed first call is retried.

## IAM and failures

- **Role `anomalypulse-incidents`:** its own log group; `s3:GetObject` on `pipeline/windows/*`; `GetItem` and
  `PutItem` on the Incidents table with `LeadingKeys` limited to `INCIDENT` and `INCIDENT_STATE` (and the `Null`
  check, because `ForAllValues` alone is true of an empty list); `GetItem` on the experiments table for `LOCK`
  only; `lambda:InvokeFunction` on `anomalypulse-explain`; `ssm:GetParameter` on the four names it reads. It
  cannot write the window builder's `HEALTH` item.
- **One event at a time:** reserved concurrency 1, so two minutes can't read the same state and lose one.
- **Failures:** EventBridge invokes the Lambda asynchronously. It retries twice, then the event goes to
  `anomalypulse-incidents-failed` (kept 14 days; the event is in the message), as does an event EventBridge cannot
  deliver within the hour. The alarm `anomalypulse-incidents-failed` is on while the queue holds a message.
- **Timeout 150 s,** longer than the explanation Lambda's 120 s; the call itself is cut off at 140 s.

## Tests and deploying

```bash
cd AnomalyPulse
python3 -m pytest incidents -q          # none reach AWS
cfn-lint infra/incidents/template.yaml  # optional: pip install cfn-lint
```

`sam build` makes the bundle, which imports in Python 3.13 with nothing else from the repository: the `Makefile` in
`incidents/` bundles `genai/` and `ml/diagnosis/incident.py`. Deploy `anomalypulse-ml`, `anomalypulse-pipeline` and
`anomalypulse-genai` first ([OPERATIONS.md](OPERATIONS.md)).

## Checking a live run

`incidents/live_check.py` reads one finished run and prints PASS or FAIL. It changes nothing. Run it at least
5 minutes after the run ends:

```bash
cd AnomalyPulse
python3 -m incidents.live_check <experiment_id> --profile dev
```

It reads the run's manifest (to know its type and window), the incident records the run opened, and the
Lambda's own log lines and health. For a fault run it passes with exactly one incident, closed, of the run's
type, with its diagnosis stored, 1 to 5 Bedrock calls, the run's `experiment_id` beside (never inside) the
prediction, and a clean read-back through `build_dashboard`. A NORMAL run passes with none. A diagnosis that
failed its self-check, or was made for an earlier type, is printed as a note. The team's `dev` role is enough.

A run's incidents are the records that started from a minute before the run to its end, so a run chained
straight after another doesn't count as the first run's. The step counts and health still cover 10 minutes past the
end, so they can include the next run's first minutes; the latencies are only the run's own incidents'.

## Replaying validation

Validation's 140 runs (slots 561–700) rebuilt as the live stream: each complete window through the Diagnosis Lambda's
`detect_then_classify`, wrapped as the event the rule delivers, then through `core.process` in window order, with the
table, the lock and the explanation Lambda faked. Run it again after a change to `incidents/`, `incident.py`, the
builder's rules or a promoted model. It reaches no AWS, and needs Python 3.13 with the Diagnosis Lambda's libraries,
because it runs the Lambda's own `detect_then_classify`:

```bash
cd AnomalyPulse
python3.13 -m venv <venv> && <venv>/bin/pip install -r ml/requirements-image.txt boto3 jsonschema
incidents/replay/download.sh <dir>                       # read-only, about 940 MB: the runs and both promoted models
<venv>/bin/python incidents/replay/replay.py <dir> <out.json>     # about a minute; add --fail-first or --flag-first for those variants
<venv>/bin/python incidents/replay/analyze.py <out.json>
```

`download.sh` takes each model from its promoted pointer, the versions the Diagnosis Lambda serves.
`replay.py`'s docstring says how each window and event is built.

## Known limits

- **A failed Bedrock call has not happened live,** so the retry after one is covered by the replay only.
- **`observed_sequence` is not sent,** so Bedrock makes no ordering claim.
- **An incident opens about 4 minutes after its first minute starts,** when that minute is classified, so an incident
  from a run that ended sooner carries the next run's `experiment_id`: 4 of the test set's incidents did. Evaluations
  match incidents to runs by their first minute instead ([LATENCY_AND_FIGURES.md](LATENCY_AND_FIGURES.md)).
- **After a backlog,** `step`'s skipping is accepted: a counting window delivered after a newer one is dropped.
- **The re-ask on new evidence** is tested offline and on replays of the four live throttling incidents before it:
  it fires for 2026-11-26, 12-01 and 12-05, and not for 12-04, whose first counted minute was already a full minute of
  throttling.

## Evidence

- **Validation's replay (2026-11-08):** of 1,400 minutes, none failed. One incident per fault run (112), each closed
  as its run's type with its run's `experiment_id`, none on NORMAL runs; 125 Bedrock calls, every input accepted.
  With every incident's first call made to fail, all 112 still got a diagnosis a minute later (226 calls). With each
  type's first answer flagged, every incident got its retry and kept the clean answer: 114 retries, 239 calls, at
  most 4 for an incident; 99 incidents showed "Severity pending" for one minute and 13 for two, and none was still
  held when it closed. At close, every traffic spike listed all four services and every dependency failure Order
  and Payment.
- **The live traffic spike (2026-11-08,** `exp-20261108T200346Z-6040`, from the runner): one incident, opened on the
  fault's first full minute and closed as `TRAFFIC_SPIKE` 74 s after the fault ended; 1 Bedrock call, input accepted;
  216.9 s from the minute's end to the stored diagnosis (Bedrock 41.4 s); 16 invocations with no errors. It found
  two things since fixed: `affected_services` shrank to one service at the incident's last counted minute (now the
  list only grows), and Bedrock said `MEDIUM` where the rubric gives `LOW` (now the diagnosis reports the rubric's).
- **The live cascade (2026-11-08,** `exp-20261108T215845Z-3480`, after a noop warm-up that opened nothing): one
  incident, opened as `TRAFFIC_SPIKE` while the spike ran alone and changed to `CASCADING_FAILURE` a minute later
  (2 Bedrock calls, both inputs accepted); closed as the run's type with all four services and severity `HIGH`, the
  rubric's; 25 steps, no errors.
- **The test set (2026-11-13 to 11-16):** 317 incidents over 371 runs, 82 retries (55 kept), and 3 incidents that
  used all 5 calls ([GENAI_EVALUATION.md](GENAI_EVALUATION.md), [COST_AND_PERFORMANCE.md](COST_AND_PERFORMANCE.md)).
