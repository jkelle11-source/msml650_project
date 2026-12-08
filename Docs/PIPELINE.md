# The live telemetry pipeline

**Stack:** `anomalypulse-pipeline` ([`AnomalyPulse/infra/pipeline/`](../AnomalyPulse/infra/pipeline/)) · **Code:**
`AnomalyPulse/pipeline/` (`forwarder/`, `aggregator/`, `window_builder/`)

How a service's telemetry reaches the models while the system runs: each minute becomes a window built the way the
training set's were, a few minutes after the requests it describes. This page is the path, what the pipeline writes
and when, what late telemetry does, its alarms, the IAM at each hop, and what live windows do differently from
training's. Why it is built this way: [Decisions/LIVE_PATH.md](../Decisions/LIVE_PATH.md).

---

## The path

```text
service Lambda  print(json)
  → CloudWatch Logs  /aws/lambda/anomalypulse-<svc>
  → second subscription filter  anomalypulse-pipeline  { $.request_id = "*" }   (the shipper's is the first)
  → forwarder Lambda → EventBridge bus anomalypulse-pipeline → SQS queue anomalypulse-telemetry
  → Aggregator Lambda → pipeline/records/ in the telemetry bucket
  → window builder Lambda, every minute → pipeline/health/, pipeline/windows/, the Incidents table's health item
  → a WindowReady event on the bus → a rule → Diagnosis Lambda
```

- **Beside the shipper, never instead of it.** A log group allows two subscription filters and the shipper uses
  one, so the second gives the pipeline its own copy of every telemetry line, while `raw/` fills exactly as it did
  for the dataset. The pipeline writes only under `pipeline/` and to the Incidents table.
- **Every record passes through SQS.** A burst waits in the queue instead of being lost, and the queue's backlog
  is the plan's §16 measure.
- **A filter can't send to EventBridge or SQS** (only to Lambda, Kinesis, Firehose or OpenSearch), hence the
  forwarder.
- **Every hop delivers at least once,** so the window builder drops duplicates by `(service, request_id)`, as the
  dataset export does.
- **The Diagnosis Lambda listens for WindowReady events** on the bus, through a rule, rather than being called by the
  window builder ([LIVE_DIAGNOSIS.md](LIVE_DIAGNOSIS.md)).

## The parts

| Part | Name | What it does |
|---|---|---|
| Forwarder Lambda | `anomalypulse-pipeline-forwarder` | Turns each batch CloudWatch Logs sends into bus events of up to 100 records, 10 events per PutEvents call, and fails the batch if any event is refused. Lambda retries a failed batch twice, then puts it in the undelivered queue |
| Bus and rule | `anomalypulse-pipeline`, `anomalypulse-telemetry-to-queue` | Routes the forwarder's events to the queue. The rule retries delivery for 1 hour (not the default 24), then puts the event in the undelivered queue |
| Telemetry queue | `anomalypulse-telemetry` | Holds each event until the Aggregator has filed it: 4 days at most. A message the Aggregator fails comes back after 185 s (6 × its 30 s timeout, plus its 5 s batching window); after 5 failures it goes to `anomalypulse-telemetry-dlq`, kept 14 days |
| Undelivered queue | `anomalypulse-telemetry-undelivered` | Telemetry that never reached the telemetry queue, kept 14 days |
| Aggregator Lambda | `anomalypulse-pipeline-aggregator` | Reads up to 100 messages at a time, waiting up to 5 s to fill a batch, at most 5 at once. Writes one file per minute per run, records unchanged and not deduplicated, and reports only the messages it failed |
| Window builder Lambda | `anomalypulse-pipeline-window-builder` | Runs every minute (at about :45, which matters: see "When a minute's window is ready"), one run at a time, never retried: the next run is the retry. Rebuilds the health of the last 3 minutes, newest first, and builds each of the last 10 minutes' windows once that minute's 4 snapshots are in |
| Incidents table | `anomalypulse-incidents` (SSM `/anomalypulse/tables/incidents/name`) | The newest minute's health for the dashboard, and the incident store's records |

## What it writes

| Where | Written by | What |
|---|---|---|
| `pipeline/records/dt=YYYY-MM-DD/minute=HH-MM/part-<run id>.jsonl` | Aggregator | The minute's records, one JSON record per line, exactly as the services printed them. A minute is several files, and a record can repeat |
| `pipeline/health/dt=YYYY-MM-DD/minute=HH-MM.json` | Window builder | The minute's health (below). Rewritten by each of the next two runs, so records still on their way are counted |
| `pipeline/windows/dt=YYYY-MM-DD/minute=HH-MM.json` | Window builder | `{"window_start", <the 106 columns>}`. Written once: the file marks the minute done |
| Incidents table, `pk = "HEALTH"`, `sk = "LATEST"` | Window builder | The newest minute's health, and `telemetry_late`: whether the late alarm was on at the run. What the dashboard read API reads |
| Bus event, `Source` `anomalypulse.pipeline`, `DetailType` `WindowReady` | Window builder | Its `detail` is `{"windows": [<the window>], "key": "<its file>"}`, the Diagnosis Lambda's input shape. A rule's Lambda target receives the whole event, with that under `detail`; the Diagnosis Lambda's rule passes the whole event on, with no `InputPath`, so the Lambda also gets the event's `time`, when the window was announced, for its latency. Only for a window with no empty value, and sent before its file is written, so a failed send is retried by the next run. A failed file write after a sent event means the next run sends it again, so the Diagnosis Lambda accepts a repeat, and windows out of order: after a gap, one run announces several, and EventBridge keeps no order |

**Health** is the input `AnomalyPulse/dashboard/builder.py` takes, 14 keys: `window_start`,
`system_p95_latency_ms`, and for `product`, `cart`, `order` and `payment` the features' own `_request_rate` (per
second), `_error_rate_5xx` and `_p95_latency_ms`. A service with no requests has `0.0`, `null`, `null`. The system
p95 is the 95th percentile of Product's, Cart's and Order's requests themselves (Payment is reached only through
Order). On a busy minute, health's columns equal the full window's.

**The health item for the dashboard.** Its numbers come back from DynamoDB as `Decimal`s, which `build_dashboard` takes
as they are but `json.dumps` can't write: the dashboard's live source converts them before replying. A write never
replaces a newer minute, and the window builder's role can write no item whose `pk` isn't `HEALTH`. Beside the 14 keys,
the item holds `telemetry_late` (true or false), and `build_dashboard` answers `NO_DATA` while it is true
("When telemetry is late"). The minute's health file leaves it out: it is the pipeline's state at the run, not the
minute's.

**The Incidents table.** Keys `pk` and `sk`, both strings, so each writer lays out its own items: the `HEALTH`
partition is the window builder's, and `INCIDENT` and `INCIDENT_STATE` the incident store's
([INCIDENT_STORE.md](INCIDENT_STORE.md)). UTC ISO times sort in time order, so a Query on `INCIDENT`, newest first
with a limit of 1, returns the latest incident. The table is on-demand and kept if the stack is deleted or the table
replaced.

## When a minute's window is ready

A window named T covers [T, T + 1 min). It is built in two stages:

| Stage | Ready | Holds | Read by |
|---|---|---|---|
| Health | About T + 1¾ min, rebuilt at T + 2¾ and T + 3¾ | Requests, 5xx rate and p95 latency for each service, and the system p95, from the request records alone | The dashboard's `health` |
| Full window | About T + 3¾ min, once the minute's snapshots are in | All 106 columns of `features.build_matrix`, CloudWatch columns included | The models |

The Diagnosis Lambda refuses a window with any empty value, and a minute's CloudWatch columns exist only once
the metrics extractor writes its snapshot, which waits 2 minutes for CloudWatch to settle
(`METRICS_LAG_MINUTES`). Holding the dashboard's numbers back for it too would trip the contract's `NO_DATA`
rule, which fires when the latest window is more than 3 minutes old. So a live detection comes about 2¾ minutes
after the end of the first flagged window, plus the Diagnosis Lambda's own time: later than the offline detection
latency in [DETECTION.md](DETECTION.md), which stops the clock at that window's end
([LATENCY_AND_FIGURES.md](LATENCY_AND_FIGURES.md) splits the whole wait into its steps).

**Health stays inside the dashboard's 3 minutes.** Just before a run, the newest health is about 2¾ minutes old,
and the run writes the next one within 1 s when idle and 3.3 s at 10× traffic (measured: the health item was at
most 167 s old). A run that fails leaves no newer minute, so the dashboard shows `NO_DATA` for about 45 s until
the next run: correct, since the pipeline has stopped for that long.

**Both depend on the second the runs start at, and a new rule picks a new one.** EventBridge counts a
`rate(1 minute)` rule's minutes from when the rule was created, so the runs start at about :45 only because
that is when this rule was created. A run starting at second s has two deadlines:

- **The newest health must be written within 60 − s seconds,** before the one before it turns 3 minutes old. At
  :45 that leaves 15 s, against 3.3 s at 10× traffic. Past about :55, the dashboard would show `NO_DATA` for a
  moment every minute.
- **The newest minute's last records must have landed when the run reads them.** They can wait 13 s in the queue
  alone. Before about :20, the health item would miss them: the next two runs count them in the minute's health
  file, but the item has moved on to the next minute by then.

So the runs should start between about :20 and :50. Any deploy that creates the rule draws a new second: a new
stack, or a template change that replaces the rule. After one, read the runs' start times (macOS `date`; the last
10 minutes):

```bash
AWS_PROFILE=dev AWS_REGION=us-east-2 aws logs filter-log-events \
  --log-group-name /aws/lambda/anomalypulse-pipeline-window-builder \
  --filter-pattern '"START RequestId"' --start-time $(( ($(date +%s) - 600) * 1000 )) \
  --query 'events[].timestamp' --output text | tr '\t' '\n' | while read t; do date -u -r $((t / 1000)) +%H:%M:%S; done
# 22:37:45, 22:38:45, ...
```

Outside :20–:50, rename the window builder's schedule event (`EveryMinute` in the template) and deploy again:
CloudFormation replaces the rule, which draws a new second.

## When telemetry is late

**The window builder assumes a minute's records are in about 3¾ minutes after it starts,** when it rebuilds that
minute's health for the last time and builds its window: a minute's last records have about 165 s. Normally the
oldest message in the queue has waited at most 13 s (12 s at 10× traffic). Records are late only when the
Aggregator falls behind or fails: a message it fails waits out the queue's 185 s before it is tried again.

**What late records do:**

- **Health undercounts, for good.** The minutes whose records came after their last rebuild say 0 requests. The
  dashboard would show them as healthy and idle, so while the late alarm is on it shows `NO_DATA` instead (below).
- **Windows are built without them, for good.** A window with no records has empty columns and isn't announced.
  A window with some of its records can have no empty value, and is then announced with wrong numbers.

**The signal is the alarm `anomalypulse-telemetry-late`:** the queue's oldest message has waited over 120 s. It goes
off about 2¼ minutes after the age passes 120 s, since SQS reports to CloudWatch a minute or two late. While it is in
alarm, and for the minutes just before it, treat windows, announcements and health as possibly missing records.

**The dashboard shows `NO_DATA` while the alarm is on.** Each run reads the alarm's state and puts it in the health
item as `telemetry_late`, and `build_dashboard` treats a late minute as it treats a stale one, since its numbers may be
missing records. The alarm runs behind the queue at both ends: the first paused minutes can still show as idle until
it goes off, and `NO_DATA` lasts a few minutes past the drain, since the alarm clears late too.

Windows are not held back until their records are in: an SQS standard queue keeps no order and its age metric
arrives late, so the window builder has no exact way to know.

## Alarms

None has an action: each one's state shows in the CloudWatch console. The late alarm's state also reaches the
dashboard, as `NO_DATA`.

| Alarm | In alarm while |
|---|---|
| `anomalypulse-telemetry-undelivered` | Anything is in the undelivered queue: telemetry lost before the telemetry queue |
| `anomalypulse-telemetry-dlq` | Anything is in `anomalypulse-telemetry-dlq`: the Aggregator failed it 5 times |
| `anomalypulse-telemetry-late` | The telemetry queue's oldest message has waited over 120 s (above). The dashboard shows `NO_DATA` meanwhile |
| `anomalypulse-pipeline-window-builder-errors` | The window builder has failed 3 runs in a row: windows and health have stopped |

## IAM at each hop

Each Lambda's role allows what its code calls, on the resources it uses, and nothing else, and each Lambda can
be invoked only by its one caller. Every role trusts only Lambda, has no AWS managed policy, and logs only to its
own log group. None uses `AWSLambdaBasicExecutionRole`, which may write to any log group, the services' included,
and those feed `raw/` and this pipeline.

| Lambda | Its role may | Invoked by |
|---|---|---|
| Forwarder | `PutEvents` on the pipeline bus, for `anomalypulse.telemetry` / `TelemetryRecords` events only. `SendMessage` to the undelivered queue, its on-failure destination | CloudWatch Logs, for the 4 service log groups only, each named, in this account |
| Aggregator | `ReceiveMessage`, `DeleteMessage` and `GetQueueAttributes` on the telemetry queue: Lambda's queue reader uses the Aggregator's role. `PutObject` under `pipeline/records/` | Lambda's queue reader. No resource policy is needed |
| Window builder | `ListBucket` on the bucket. `GetObject` under `pipeline/records/`, `pipeline/windows/` and `metrics/`. `PutObject` under `pipeline/health/` and `pipeline/windows/`. `PutItem` on the Incidents table, for `pk = "HEALTH"` only. `PutEvents` on the pipeline bus, for `anomalypulse.pipeline` / `WindowReady` events only. `DescribeAlarms` on the late alarm only | Its schedule rule only |

The policies of the telemetry queue and the undelivered queue (the rule's dead-letter queue) let EventBridge send
to them only for the telemetry rule (`aws:SourceArn`), so no other rule, in this account or another, can fill
them. They don't stop a role in this account that has its own `sqs:SendMessage` grant: of this stack's roles,
only the forwarder's has one, for the undelivered queue, its on-failure destination. The Aggregator's DLQ has no
policy: SQS moves failed messages into it itself. The bus has no resource policy, since within one account the
role policies decide.

**The event locks.** One `PutEvents` call carries up to 10 entries, so EventBridge checks `events:source` and
`events:detail-type` as lists, with one value per entry:

- `ForAllValues:StringEquals` makes every entry match, so one wrong entry refuses the whole call.
- `Null: false` requires both keys, because `ForAllValues` is true of an empty list.

With the locks, the forwarder can't put a WindowReady event, so it can't make the Diagnosis Lambda score a
made-up window. The window builder can't put telemetry. A new event type on this bus needs its sender's
condition widened.

**The health item.** The same pattern, on `dynamodb:LeadingKeys`: the window builder can write the `HEALTH` item, and
no incident. The incident store has its own role, with its own `pk`.

**Accepted: `ListBucket` on the whole bucket.** Without it, S3 answers a missing key with 403 instead of 404, and
the window builder reads only a 404 as "not there yet". It lists key names, never contents: the names show experiment
IDs, and that each experiment has a labels file under `datasets/v1/tier2/labels/`, but not what any label says, and
the role can't read `raw/`, `experiments/` or `datasets/`.

**The late-alarm read.** IAM's policy simulator can't check `DescribeAlarms` on a named alarm (it answers about a
placeholder ARN instead), so the grant is checked by what it does: the role's only CloudWatch grant names the late
alarm's ARN, every run reads that alarm, and with no other grant and no managed policy, IAM refuses the rest by
default.

The shipper, the four services and the metrics extractor, outside this stack, also log only to their own log groups,
and the shipper may be invoked only for the four service log groups ([APPLICATION.md](APPLICATION.md), "Roles"). The
stub Lambda (`anomalypulse-stub-501`) keeps the role SAM gives it, with `AWSLambdaBasicExecutionRole`: it is a
placeholder whose log group feeds nothing.

## Live windows and training windows

The window builder builds each window with `build_matrix`, as the dataset did, with two differences the live path
forces:

- **No labels,** so the temporal columns (`_roll_mean_3`, `_roll_std_3`, `_change`) look back over every earlier
  minute. Training's looked back over the run's labeled windows and its startup minute only
  ([FEATURE_MATRIX.md](FEATURE_MATRIX.md)).
- **No run edges,** so a run's first minutes look back into whatever came before: the previous run's last
  minutes, or nothing after idle time.

The live path also scores every minute, including those training never scored: each run's partial first and
last minutes, its startup minute, onset and recovery.

**How it was measured.** `v1`'s 140 validation runs (slots 561–700) were rebuilt as one live stream. Each run was
built from its own records plus the previous run's when that ran right before it (all but slots 561 and 609,
which followed idle time), with no bounds and no lookback list. The windows were scored with the served
logistic regression and the Isolation Forest, at its packaged threshold. Rebuilt training-style, the same
inputs reproduced the stored features exactly (1,260 windows, 0 cells differ), so every difference below is
the live path's.

### On the windows training scored

- **Only temporal columns change, in 210 of 885 labeled windows, of two kinds.** Each run's first labeled
  (NORMAL) minute (140): its look-back now includes the partial minute before the startup minute. And the
  minutes after DB throttling's surge (70): the minutes labeling excludes as onset now feed the next
  minutes' rolling columns. The other 675 are identical.
- **No live window has an empty cell,** so the Diagnosis Lambda refuses none.
- **The models' answers change on 2 windows:**

| | Training-style | Live-style |
|---|---|---|
| Classifier: macro F1 | 0.9923 | 0.9899 |
| Classifier: windows wrong | 9 | 10 |
| Detector: recall | 510/510 | 510/510 |
| Detector: healthy windows flagged | 4/336 | 5/336 |
| Detector: fault-start windows flagged | 38/39 | 38/39 |

Slot 668, a cascade's first fault minute right after two surge minutes: `CASCADING_FAILURE` becomes
`DATABASE_THROTTLING`. Slot 561, the batch's first run, after idle time: its first NORMAL minute is flagged
(slot 609, also after idle time, is not). `build_matrix` runs unchanged on the live path all the same
([Decisions/LIVE_PATH.md](../Decisions/LIVE_PATH.md)).

### On the minutes only the live path scores

The detector was fit on NORMAL windows whose look-back held only healthy minutes, so it flags a minute whose
look-back still holds a fault.

- **After a fault ends, the detector keeps flagging for about 3 minutes.** It flagged every recovery minute
  (168 of 168), and 107 of the 110 minutes shared with the next run after an incident run, against 0 of 28 after
  a NORMAL run. Given look-back columns from its own run instead, that shared minute was flagged 4 times in 138.
  The minute after it (the next run's startup minute) was flagged once in 138. The classifier lets go sooner: it
  names an incident in 78 of 112 first recovery minutes, 24 of 56 second ones, and 2 of 138 shared minutes.
- **After idle time, the first full minute of traffic is flagged** (2 of 2 startup minutes, against 1 of 138
  back to back), and the next one in 1 of 2 (slot 561, above). The classifier calls both startup minutes NORMAL.
  The partial minute before them has empty temporal columns, with nothing to look back over, so it can't be
  scored: the Diagnosis Lambda would refuse it.

**What follows from it:**

- **A minute counts only when the classifier also names an incident** ([LIVE_DIAGNOSIS.md](LIVE_DIAGNOSIS.md)), which
  removes most of the detector's tail and both after-idle flags. Even so, to the classifier a live incident lasts
  1–2 minutes longer than its fault.
- **A live run starts its traffic at least 6 minutes before a healthy segment,** and allows about 6 minutes after an
  injected fault ends before the system counts as healthy again: the minutes above, plus the almost 3 minutes after a
  minute ends before its full window is ready ([DEMO_RUNBOOK.md](DEMO_RUNBOOK.md)).
- **Metrics built from the dataset's features never score recovery or startup minutes,** because those are not
  labeled windows; a metric taken from live windows would.

## Evidence

- **Load tests, 2026-11-04 and 05**, with the shipper's copy in `raw/` as the reference, matched record by record:
  a normal run (5 minutes at 20 rps, 6,191 records), a 10× burst (198.6 rps for 3 minutes, 45,256 records) and a run
  with the Aggregator paused for 8½ minutes (3,797 records) each lost, added and repeated nothing, and every complete
  window was built and announced. At 10× traffic the oldest message waited 12 s and the window builder's longest run
  took 10.6 s of its 60. With the Aggregator paused, the queue held 148 messages, the oldest waiting 397 s, the late
  alarm went off, and the backlog drained in about 45 s once the reader was back.
- **IAM, 2026-11-05:** IAM Access Analyzer found nothing on the 11 role policies, 3 trust policies and 2 queue
  policies; IAM's policy simulator answered 46 of 46 allowed and denied cases as expected (before the event locks, 2
  of the then 41 failed); every role has used every service it is granted; a live run after the locks had no errors.
- **`NO_DATA` while late, 2026-11-06:** with the late alarm forced into `ALARM`, a run wrote `telemetry_late = true` and
  `build_dashboard` answered `NO_DATA`; once the alarm cleared by itself, 72 s later, the next run wrote `false`.
- **The roles outside the stack, 2026-11-17:** after narrowing the shipper's, the services' and the metrics
  extractor's roles, each change set held only the intended changes, Access Analyzer found nothing, the policy
  simulator answered 6 of 6 and 20 of 20 as expected, and in live runs every service's invocations equaled its records
  in `raw/` and in `pipeline/records/`, with no `AccessDenied`.
- **The test set, 2026-11-13 to 11-16:** the pipeline scored every minute of the 371 runs; the telemetry queue never
  had more than 1 message waiting (the oldest at most 20 s), and all four failure queues stayed empty
  ([COST_AND_PERFORMANCE.md](COST_AND_PERFORMANCE.md)).
