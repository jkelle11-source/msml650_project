# DynamoDB throttling injector

**File:** `AnomalyPulse/simulator/injectors/db_throttling.py` · **Tests:** `AnomalyPulse/simulator/test_db_throttling.py` ·
**Registry name:** `db-throttling` · **Label:** `DATABASE_THROTTLING` · **Band parameter:** `load_ratio` ·
**Target:** `product-service`. Why it works this way: [Decisions/SIMULATOR.md](../Decisions/SIMULATOR.md).

## What it does

It produces **real** DynamoDB throttling on the Products table. The table sits at a **fixed, low provisioned
read capacity**. For the length of the fault window the injector reads the table directly, at

```text
reads per second  =  load_ratio  x  provisioned RCU
```

on top of whatever the normal workload is sending. The single knob is the **offered-load-to-capacity ratio**
(`load_ratio`), taken from a band (training 1.5–2.5 and 3.5–4.5, test 2.5–3.5 and 4.5–5.5;
[EVALUATION_INTEGRITY.md](EVALUATION_INTEGRITY.md)). The throttle rate is **not** an input: it is whatever DynamoDB
does, and it is measured afterwards.

The ratio counts the injector's own reads. The application's reads come on top: about 7.5 RCU/s at the 20 rps
baseline, so about +0.04 on the ratio at 200 RCU. `observed.offered_ratio` records the total.

## How it works

| Step | What happens |
|---|---|
| `configure()` | Pure. Resolves `intensity` inside the band into `{"load_ratio": x}`. No AWS calls, no clock, same seed gives the same value. |
| `start()` | Looks up the Products table name in SSM (`/anomalypulse/tables/products/name`), reads its provisioned read capacity (RCU) with `describe_table`, and **refuses to run if the table is on-demand** (it cannot be throttled at a low ceiling). Reads the item keys with one `Scan`, then starts the load. |
| the load | Strongly consistent `BatchGetItem` calls of up to 25 keys (every product). Each item is under 4 KB, so each key costs exactly 1 RCU, and reads per second equals RCU per second. 1,100 reads/s is 44 calls a second. The calls are **open-loop**, like the workload's requests: a scheduler thread hands each one to a pool of up to 64 workers at its planned time, whether or not earlier calls have come back. If all 64 are busy, the call is dropped and counted (`calls_dropped`), never sent late. The calls take turns over **16 clients**, each with its own connections (below). |
| the surge | The window opens at **10× capacity until DynamoDB serves it only its capacity**: the reads it served over the last 10 s average no more than 1.5× capacity. Then the band's ratio holds for the rest of the window. See "Burst capacity" below. If the bank isn't spent after 150 s, the surge stops anyway. |
| throttles | A batch DynamoDB could partly serve returns the unread keys in `UnprocessedKeys`; one it could not serve at all raises `ProvisionedThroughputExceededException`. Both count as throttled reads. **Neither is retried**, and the client has retries off (`total_max_attempts=1`): a retry would hide the throttle and change the offered load. |
| `stop()` | Stops the scheduler and waits for calls in flight (each times out after 5 s). Safe before `start()`, after a failed `start()`, and when called twice. Returns `None`. |
| `observe()` | Runs once after the recovery period. Returns the client's counts and the table's CloudWatch counts (see below). |

## What is recorded

`params` (what was asked for) and `observed` (what was measured) are separate in the manifest.

```json
"params":   { "load_ratio": 3.0 },
"observed": {
  "table": "anomalypulse-products-v2",
  "provisioned_rcu": 200,
  "target_reads_per_s": 600.0,
  "surge_end": "bank_spent",
  "surge_s": 43.0,
  "first_throttle_at": "2026-10-16T14:21:06.818Z",
  "bank_spent_at": "2026-10-16T14:21:16.818Z",
  "label_from": "2026-10-16T14:21:21.818Z",
  "steady_reads_per_s": 598.7,
  "achieved_fraction": 0.998,
  "steady_throttle_rate": 0.6612,
  "served_per_s_by_10s": [2000.0, 2000.0, 2000.0, 733.5, 196.2, 189.8, 192.5],
  "steady_peak_served_per_s": 197.4,
  "clients": 16,
  "app_reads_per_s": 7.6,
  "offered_ratio": 3.031,
  "reads_attempted": 228500,
  "reads_throttled": 151000,
  "read_errors": 0,
  "calls_dropped": 0,
  "client_throttle_rate": 0.6608,
  "cw_throttled_requests": 2210.0,
  "cw_throttled_requests_by_operation": { "BatchGetItem": 1105.0, "GetItem": 96.0, "Scan": 1009.0 },
  "cw_read_throttle_events": 151400.0,
  "cw_consumed_read_capacity": 78000.0
}
```

(Illustrative numbers; `served_per_s_by_10s` has 30 entries for a 5-minute window.)

- `first_throttle_at`: when DynamoDB first refused one of the injector's reads. That can come before the bank runs
  out (from the runner over one client, about 3 s into a full one), so nothing is labeled from it.
- `bank_spent_at`: when the surge saw the bank spent: the injector's reads DynamoDB served over the last
  10 s averaged no more than 1.5× capacity.
- `label_from`: `bank_spent_at` plus 5 s. **The window is labeled `DATABASE_THROTTLING` from here** (below).
- `surge_end`, `surge_s`: how the surge ended (`bank_spent`, or `time_limit` after 150 s) and how long it lasted.
- `served_per_s_by_10s`: the injector's reads DynamoDB served, per second, in each 10 s of the load.
- `steady_peak_served_per_s`: the most it served the injector per second over any minute after
  `label_from`. With the bank spent that is capacity less the app's reads (about 192 at 200 RCU).
  **The batch runner reruns a run where it is above 1.25× capacity**: burst capacity came back inside
  the labeled stretch, so the app wasn't throttled for part of it.
- `clients`: how many clients the reads went out over.
- `target_reads_per_s`, `steady_reads_per_s`, `achieved_fraction`: what the ratio asked for and what the client
  really sent after the surge. **The batch runner reruns a run whose `achieved_fraction` is below 0.97.**
- `app_reads_per_s`: the table's consumed RCU per second in the 3 minutes before the window (the application's own
  reads, including a traffic spike's in a cascade). `offered_ratio` = (`steady_reads_per_s` + `app_reads_per_s`) /
  capacity: the ratio DynamoDB actually saw. **In a cascade it is a lower bound**: a spike that began less than
  3 minutes before the window is only partly counted. The bands use `load_ratio`, which this does not affect.
- `steady_throttle_rate`: the share of the injector's reads throttled after the surge. `client_throttle_rate` is over
  the whole window.
- `cw_throttled_requests`: CloudWatch `ThrottledRequests`, summed over **every operation** on the table for the window's
  minutes; `_by_operation` keeps the split. The application's `GetItem` (`GET /products/{id}`) and `Scan`
  (`GET /products`) appear here. A `BatchGetItem` counts only when *all* of its keys were throttled.
- `cw_read_throttle_events`: CloudWatch `ReadThrottleEvents`, which counts each throttled key, table-wide.
- `cw_consumed_read_capacity`: CloudWatch `ConsumedReadCapacityUnits` for the same minutes.

**Feature/Label Boundary.** All of this lives in the manifest only (Tier-2). The injector never writes a `db_throttled`
flag, never logs the fault, and puts nothing in telemetry. The observable signals are CloudWatch **counts**, which the
metrics extractor collects on its own each minute ([TELEMETRY_CONTRACT.md](TELEMETRY_CONTRACT.md)).

## The Products table and its capacity

The table is `anomalypulse-products-v2`, **provisioned at 200 RCU / 5 WCU**. It was created provisioned because a
table's scan cost depends on its history, and on this one a `GET /products` scan costs 0.5 RCU
([Decisions/SIMULATOR.md](../Decisions/SIMULATOR.md)). **Don't switch its billing mode or change its capacity:**
either can add partitions and change every `GET /products` read cost, and with it the read-cost features `v1` was
built on. The batch runner checks before each batch that one `Scan` still costs 0.5 RCU.

**Two constraints set the capacity**, and they pull in opposite directions.

1. **A traffic spike must not throttle by itself**, or `TRAFFIC_SPIKE` runs carry throttling symptoms. The read load
   is ~7.5 RCU/s at 20 rps (`GET /products` and `GET /products/{id}` cost 0.5 each), so a 10× spike reads ~75 RCU/s,
   38% of 200. Even every request a `GET /products` at 10× (100 RCU/s), or a 20× spike (150 RCU/s), stays
   below capacity.
2. **The top load ratio must be drivable.** 5.5× at 200 RCU is 1,100 reads/s, 44 calls a second.

The standing capacity costs about **$0.70 a day** (us-east-2 list price); reads up to it cost nothing extra, and
throttled reads are not billed, so a throttling run itself is free.

## Burst capacity, and when the incident starts

DynamoDB banks up to **300 seconds** of unused capacity as burst, on a best-effort basis. A load above capacity
only throttles once that bank is spent, which at ratio `r` takes `300 / (r - 1)` seconds, **whatever the capacity**:
without help, the lower training band (1.5–2.5×) would barely throttle in a 5-minute window.

So the window opens with the **surge**: 10× capacity spends a full bank in about 33 s. It ends on DynamoDB's own
answer, not on a prediction, so it works whether the bank is full, partly spent, or used by AWS for maintenance:
when the injector's reads DynamoDB served over the last 10 s average no more than 1.5× capacity, which is all a
spent bank serves. From then on the throttle rate reflects the band's ratio.

The surge needs the 16 clients. From inside the region one client sends every call over one to three connections, and
over those DynamoDB spent burst at about half the surge's rate, in a seesaw of fully served and refused seconds; a
rule judged over one second then sees a spent bank too early. Over 16 clients the bank runs out in 33 s, as it does
from a laptop's slower round trips.

**Burst can come back.** In one 10× probe through the simulator, a second full bank (~60,000 RCU) was served about 3
minutes into the window, a minute after the first ran out. The cause is unknown; `steady_peak_served_per_s` shows it,
and the batch reruns such a run.

**Labeling: a `DATABASE_THROTTLING` window starts at `observed.label_from`, not at `active_from`.** That is
5 s after the surge saw the bank spent. When the bank runs out, the application meets the surge's throttling for
the up to 10 s the surge takes to see it, before the load drops to the band's ratio, and its retries take up to
3.15 s. The stretch from `active_from` to `label_from`, which holds the surge and that moment, is excluded from
training, as recovery is, so neither the surge's consumed-capacity spike nor those failures reach the features
([LABELING.md](LABELING.md)). A run whose surge ended on its time limit (`surge_end: "time_limit"`,
`label_from: null`) never saw the bank spent, and the batch reruns it.

## How the application sees it

Throttling shows as **latency, not errors**. At 500 RCU, before the table moved, Product's p95 rose from ~15 ms to
807 ms at 3.0× and 3,202 ms at 5.5×, while its p50 stayed near 12 ms and no request failed: boto3 retried each
throttled read. Those retries wait 0.05 s, then 0.1, 0.2, ... (legacy mode, 7 attempts in all,
[APPLICATION.md](APPLICATION.md)), so a p95 of 3.2 s is six retries, and a longer streak becomes a 500 with telemetry.
On the 200 RCU table Product's p95 sits on one of those steps, 1.59 s (five retries) or 3.19 s (six), whatever the
ratio, while the throttle counts rise with it ([EVALUATION_INTEGRITY.md](EVALUATION_INTEGRITY.md), "Throttling bands
and latency").

## Teardown

- **Per run:** `stop()` ends the load. The injector changes **nothing persistent** (no capacity change, no
  fault-config row, no items written), so there is nothing to restore after a run. If the simulator crashes, the
  threads die with the process and the load simply stops. The framework also calls `stop()` on any failure or
  interruption.
- **After the course:** the injector's only lasting cost was the provisioned Products table. It went with the shared
  stack on 2026-12-08, `SimulatorRole`'s `simulator-db-throttling` policy included
  ([DEMO_RUNBOOK.md](DEMO_RUNBOOK.md), "Teardown after the course").

## Permissions

`SimulatorRole` in `template.yaml` gets the policy `simulator-db-throttling`: `dynamodb:DescribeTable`, `Scan` and
`BatchGetItem` on the Products table, and `cloudwatch:GetMetricStatistics` and `ListMetrics` (on `*`, because
CloudWatch metric reads cannot be scoped to a resource). SSM reads are already covered by `simulator-discovery`.
The metrics extractor's role also gets `cloudwatch:ListMetrics`, to find the operations `ThrottledRequests` is
published under.

## Running it

```bash
cd AnomalyPulse
# No AWS: prints the manifest a run would start with.
python -m simulator start-incident --type db-throttling --intensity 0.8 --band 1.5 2.5 --duration 300 --seed 7 --dry-run
# Tests (no AWS):
cd simulator && python -m pytest test_db_throttling.py -q
```

A real run goes through the runner host, as every live run does ([SIMULATOR_INTERFACE.md](SIMULATOR_INTERFACE.md),
"Running an experiment"). Don't curl the API or run smoke tests while it goes: telemetry is tied to an experiment by
time alone.

## Evidence

- 2026-10-15, on the 200 RCU table from a laptop at 20 rps: one `GET /products` scan cost 0.5 RCU, and a 10× traffic
  spike read 73.6–75.1 RCU/s (38% of capacity) with no throttling on any operation (`exp-20261015T165252Z-cd32`).
- 2026-10-15: at 1.75×, 3.0×, 5.5× and 8.0× the application's `GetItem` and `Scan` were throttled in every run, the
  steady throttle rate came within a point of `1 − 1/offered_ratio` (44.9%, 67.9%, 82.4%, 87.6%), and every 5xx the
  client saw had a telemetry record (`exp-20261015T170156Z-0031`, `…171702Z-c4c8`, `…173208Z-a378`, `…174713Z-7f32`).
- 2026-10-16, from the runner with 16 clients: at 1.5×, 2.0×, 4.0× and 4.5× every run was accepted at its first attempt;
  labeling started 47–48 s into the window, the steady throttle rate was within a point of `1 − 1/ratio`, and Product's
  p95 went from 6 ms to 1.6 or 3.2 s (`batch-20261016T223858Z-ea22`).
- Every throttling run in dataset `v1` passed these checks: all 1,070 slots were accepted and none was left
  exhausted ([TRAINING_SET.md](TRAINING_SET.md), [TEST_SET.md](TEST_SET.md)).
