# Incident simulator: interface, manifest and teardown

The simulator creates known failures against the live shop, so every experiment comes with its ground truth. This is
its reference: running an experiment, the injector interface, the experiment manifest, and teardown. Batches and
datasets are in [DATASET.md](DATASET.md); why it is built this way is in
[Decisions/SIMULATOR.md](../Decisions/SIMULATOR.md). Manifest schema version 1.0.

## Canonical sources (don't copy from this page into code)

| Artifact | Path | Role |
|---|---|---|
| **Injector interface** | `AnomalyPulse/simulator/injectors/base.py` | `Injector`, `ControlPlaneInjector`, `Activation`, `Context`. The docstrings are the contract. |
| **Registry** | `AnomalyPulse/simulator/injectors/__init__.py` | `@register`, `get(name)`, `names()`. |
| **Smallest example** | `AnomalyPulse/simulator/injectors/noop.py` | The no-op injector, used for NORMAL runs. |
| **Manifest schema** (enforced) | `AnomalyPulse/simulator/manifest_schema.json` | Validates every manifest before it is written. |
| **Manifest code** | `AnomalyPulse/simulator/manifest.py` | Build, validate, write; the checks the schema cannot express. |
| **Fault control plane** | `AnomalyPulse/simulator/control_plane.py` (writer), `AnomalyPulse/layers/telemetry/python/fault_config.py` (reader in every Lambda) | How a fault reaches a handler. |
| **Runner / CLI** | `AnomalyPulse/simulator/runner.py`, `cli.py` | One run from lock to final manifest. |
| **Workload** | `AnomalyPulse/simulator/workload.py` | The baseline traffic every CLI run sends. |
| **Telemetry report** | `AnomalyPulse/simulator/telemetry_report.py` | One run's effect in landed telemetry, phase by phase. |

## Running an experiment

**Every live run's traffic comes from the runner host, never a laptop.** From a laptop,
`bash AnomalyPulse/infra/runner/drive.sh run <session> <arguments>` starts the simulator there with the arguments
below ([DATASET.md](DATASET.md), "The runner host"). With laptop traffic the Isolation Forest flagged about half of
the healthy live minutes ([DETECTION.md](DETECTION.md), "Where live traffic comes from"), and a laptop that sleeps
stops the run.

```bash
python -m simulator start-incident --type noop --duration 60                      # a NORMAL run
python -m simulator start-incident --type <injector> --intensity 0.8 \
    --duration 300 --band <low> <high> [--target <service>]
python -m simulator start-incident ... --dry-run          # no AWS at all; check a command first
python -m simulator cleanup                               # after a run that died
```

The simulator runs from `AnomalyPulse/` ("No module named simulator" means the wrong directory), as `--profile sim`.
Keep the default 20 rps: dataset `v1` used it for every run, and request rate is a feature. About two minutes after a
run ends, check it with `python -m simulator.telemetry_report <experiment_id> --profile <your-profile>` (below).

| Option | Meaning |
|---|---|
| `--type` | An injector's registry name (`noop`, `payment-failure`, …). The run's label comes from the injector. |
| `--intensity` | 0–1, the position within the band. Not for `noop`. |
| `--band LOW HIGH` | The band, in the injector's own parameter (`timeout_ms`, `multiplier`, …). Required for every injector except `noop`; there are no default bands. |
| `--duration` | How long the fault is active, in **seconds**. |
| `--baseline`, `--recovery` | Seconds before and after the fault. Default 300 each. |
| `--target` | The service to aim at, for an injector that supports more than one. |
| `--seed` | RNG seed. Default: a random one, recorded in the manifest. The workload's request sequence uses it too. |
| `--rps` | Baseline traffic, in requests per second, sent for the whole run. Default `20`, the plan's normal rate. Every CLI run sends traffic: a run without it would have no telemetry. |
| `--users` | How many simulated users the traffic is spread over. Default `50`. |
| `--mix W W W W W` | Endpoint weights, in the order `GET /products`, `GET /products/{id}`, `POST /cart`, `GET /orders/{id}`, `POST /orders`. Default `60 15 10 10 5` (plan §7). |
| `--created-by` | Recorded in the manifest. Default: your username. |
| `--dry-run` | Print the manifest the run would start with. Opens no AWS session. |
| `--profile`, `--region` | Default `sim` and `us-east-2`. |

Exit codes: `0` completed · `1` refused (bad request, lock held, stack unreachable), or the run fell behind schedule
(recorded as `FAILED`) · `130` interrupted. Any other failure *during* a run shows its traceback.

**One experiment at a time.** Telemetry is tied to an experiment by time alone, so two runs
that overlap contaminate each other's labels. A lock in the `anomalypulse-experiments` table
enforces this between simulator runs: a second run is refused with the name of whoever holds
it. The lock cannot see anything else, so **don't curl the API or run smoke tests while
someone's experiment is running.**

**Runs with several faults.** A cascade runs with `start-cascade` ([CASCADE.md](CASCADE.md)), and a batch runs any
plan a queue holds ([DATASET.md](DATASET.md), "Queue files"). Any other plan can be built in Python:

```python
import boto3

from simulator.runner import Fault, Plan, run
from simulator.stack import Stack
from simulator.workload import Workload, api_base_url

plan = Plan(
    incident_type="CASCADING_FAILURE", recovery_s=300, seed=7, created_by="melisa",
    faults=(
        Fault("traffic-spike", offset_s=300, duration_s=420, intensity=0.6,
              band={"parameter": "multiplier", "low": 2, "high": 4}),
        Fault("db-throttling", offset_s=360, duration_s=360, intensity=0.6,
              band={"parameter": "load_ratio", "low": 1.5, "high": 2.5}),
    ),
)
session = boto3.Session(profile_name="sim", region_name="us-east-2")
load = Workload(rps=20, seed=plan.seed, base_url=api_base_url(session))
manifest = run(plan, Stack.connect(session), workload=load)
```

`offset_s` is from the start of the run to that fault's window opening. Each fault gets its own
RNG, derived from the seed and its position in the list, so adding a fault never changes what
another one resolves. `runner.preview(plan, workload=load)` returns the starting manifest without
touching AWS.

**Pass a workload.** Unlike the CLI, `run()` sends no traffic unless it is given a `workload`, and
it refuses a plan containing an injector with `needs_workload` (the traffic spike) when none is
given. Give the workload the plan's seed so its request sequence repeats with the run.

### Checking a run in landed telemetry

```bash
python -m simulator.telemetry_report <experiment_id> --profile <your-profile>   # not sim
```

It prints request rate, p50/p95 latency and 4xx and 5xx share per service for each phase, plus
client-facing requests per minute. Phases are cut wherever a fault starts or stops, so an overlap
of faults in a cascade is its own phase. A run still at `RUNNING` is refused: it has no end time.
Wait about two minutes after the run ends, because the shipper lands records in batches. It needs
a profile that can read `raw/`, which the simulator role cannot.

**Check the per-minute counts.** In a healthy run they hold steady through each phase and rise by the spike's
multiplier in its window. Minutes of zeros mean the client stopped sending.

### What one run does

1. Resolves the plan into activations and builds the starting manifest. **Everything that can be
   wrong is refused here, before anything is touched:** bad intensity or band, a missing target,
   a label that contradicts the faults, too little baseline for a fault's lead time, a traffic
   spike with no workload.
2. Takes the lock, or stops with "experiment X is already running, started by Y".
3. Writes the manifest with `status: RUNNING`; starts the workload.
4. Calls each injector's `start()` and `stop()` on schedule. A step that comes more than 10 s late
   (`runner.MAX_LATE_MS`) fails the run with `FellBehind`: the machine slept or stalled, and the windows in
   the manifest are no longer what happened.
5. Waits out the recovery period (the same lateness check applies); calls each `observe()`; stops
   the workload.
6. Rewrites the manifest as `COMPLETED`, with real times and what was observed; releases the lock.

If anything fails after the lock is taken, or the run is interrupted, the same wind-down still runs: every injector is
stopped, the workload is stopped, the experiment's fault-config items are deleted (whatever any `stop()` did or didn't
do), the manifest is rewritten as `FAILED` or `ABORTED`, and the lock is released. On the runner, stop a run with
`drive.sh abort`, never Ctrl-C in its tmux window ([DATASET.md](DATASET.md), "The runner host").

---

## The injector interface

An injector is **one file** in `AnomalyPulse/simulator/injectors/` containing a subclass of
`Injector` under `@register`. No shared file is edited: the registry imports every module in
that package the first time a name is looked up. Put tests beside the package as
`AnomalyPulse/simulator/test_<name>.py`, never inside `injectors/`.

One injector instance handles **one activation**: one fault, on one target, for one time window.
A cascade is several activations with staggered windows, each with its own instance. No
injector wraps another.

### Class attributes

| Attribute | Meaning |
|---|---|
| `name` | Registry name, lowercase with hyphens (`payment-failure`). Also what the manifest and the fault-config item record as `injector`. |
| `incident_type` | The label a run of this injector alone gets: one of the six in the project plan. An injector whose type is `NORMAL` injects nothing and is left out of the manifest. |
| `parameter` | The native parameter its band is expressed in (`timeout_ms`, `multiplier`, …). A band for a different parameter is rejected. `None` only for `NORMAL`. |
| `targets` | The services it can be aimed at. `()` when there is no single service (a traffic spike → `target: null`). With one target it is used automatically; with several, the run must name one. |
| `lead_ms` | How long before the window opens `start()` must be called. `0` (the default) means "as the window opens". |
| `needs_workload` | `True` when the fault is applied through `self.ctx.workload`, as the traffic spike's is. A run with such an injector and no workload is refused before anything is touched. Default `False`. |

`@register` checks all of this **when the file is imported** and raises there, so a mistake
shows up before any experiment runs. A file that fails to import fails *every* lookup, so a
batch can never quietly run without one of its injectors.

### The steps

| Step | When the framework calls it | What it must do |
|---|---|---|
| `configure(cls, intensity, band, rng)` | Before the run, with no AWS involved | Return the native params as a plain dict. **Pure:** no AWS calls, no clock, no randomness except `rng`. Same arguments and same seed must give the same dict. `cls.native_value(intensity, band)` gives the linear position in the band. |
| `start()` | `lead_ms` (plus 5 s slack) before the window opens; at the window's opening when `lead_ms` is 0 | Begin injecting for `self.activation`'s window. Return the epoch ms the fault *really* became active if that differs from the plan, else `None`. |
| `stop()` | When the window closes, **and** on any failure or interruption | Stop and undo. Can be called before `start()` ran, after it raised, or twice: it must be safe every time. Return the real end time if it differed, else `None`. |
| `observe()` *(optional)* | Once, after the recovery period | Return what was measured (e.g. a throttle count) as a plain dict. Recorded as `observed`. |

Inside an instance: `self.activation` (`experiment_id`, `fault_id`, `target`, `intensity`, `band`,
`params`, `active_from_ms`, `active_until_ms`) and `self.ctx` (`experiment_id`, `session` — a
boto3 session under the simulator role, `control_plane`, `workload`).

### Rules every injector follows

- **Never hardcode a magnitude.** The value comes from the band, so training and test bands stay apart
  ([EVALUATION_INTEGRITY.md](EVALUATION_INTEGRITY.md)).
- **Resolved and measured values go in the manifest only.** They are Tier-2. Never put them in a
  telemetry record, and never have a handler log the fault it read.
- **Don't change persistent infrastructure settings** (table capacity, Lambda configuration). Nothing would restore
  them if the simulator crashed, and none of the injectors needs to.
- **`start()` and `stop()` return quickly.** Work that lasts the whole window runs in a thread the
  injector starts in `start()` and ends in `stop()`.
- **An AWS permission the simulator role lacks** is added, exactly that permission, to `SimulatorRole` in the shared
  template.

### Control-plane injectors (faults a handler applies to itself)

For "make this Lambda slow or fail", subclass `ControlPlaneInjector`. It already implements
`start()` and `stop()`, so the injector is the class attributes plus `configure()`:

```python
from simulator.injectors import ControlPlaneInjector, register


@register
class PaymentFailure(ControlPlaneInjector):
    name = "payment-failure"
    incident_type = "DEPENDENCY_FAILURE"
    parameter = "timeout_ms"
    targets = ("payment-service",)

    @classmethod
    def configure(cls, intensity, band, rng):
        return {"timeout_ms": round(cls.native_value(intensity, band))}
```

`start()` writes one item to the `anomalypulse-fault-config` table; `stop()` deletes it. The
target's handler picks it up through the reader that ships in the telemetry layer:

```python
from fault_config import active_faults

for fault in active_faults("payment-service"):
    if fault["injector"] == "payment-failure":
        ...  # act on fault["params"]
```

| Item attribute | Meaning |
|---|---|
| `service` (hash key) | Which Lambda applies it. Same values as telemetry's `service`. |
| `fault_id` (range key) | `<experiment_id>#<n>`. Matches the manifest entry. |
| `injector` | The injector's `name`. The handler decides what to do from this. |
| `params` | What `configure()` returned. |
| `active_from_ms`, `active_until_ms` | Epoch **milliseconds**. The fault applies while `active_from_ms <= now < active_until_ms`. |
| `expires_at` | Epoch **seconds**. DynamoDB TTL, for garbage collection only. |

Faults are **scheduled, not switched on**. Each Lambda execution environment caches its items
for 5 seconds, so the item is written at least 10 seconds before the window opens; by then it
is in every cache and the fault begins everywhere at the same instant. That is why a
control-plane fault needs at least 15 seconds of baseline, and why `schedule()` refuses a fault
that starts sooner. The window also closes on its own, so a crashed simulator cannot leave a
service broken.

`active_faults()` never raises, costs the same whether or not a fault exists (so its overhead
is not a fingerprint of incident runs), and returns plain numbers.

The two control-plane injectors are `payment-failure` (each payment call waits `timeout_ms`, then answers 503; Order
records a 502 with `dependency_error`) and `lambda-degradation` (the target handler adds `added_latency_ms` of CPU
work). The other two act from outside: `traffic-spike` through the workload, `db-throttling` by reading the Products
table itself ([DB_THROTTLING_INJECTOR.md](DB_THROTTLING_INJECTOR.md)).

### The workload

The runner calls three methods on the workload object: `describe()` (a plain dict, recorded as
the manifest's `workload`), `start()` and `stop()` (safe to repeat). Everything else on the
object is between the workload and the injectors, which receive it as `self.ctx.workload`.
`runner.NoWorkload` is the stand-in that sends nothing; `run()` uses it when it is given no
workload.

The real one is `simulator.workload.Workload`, and every `start-incident` run gets one.
It sends requests to the deployed API (URL from SSM, `/anomalypulse/api/base-url`) as an
**open-loop Poisson process**: arrivals keep coming at the configured rate whether or not earlier
requests have finished, so a slow service gets the same offered load, not less. The request
sequence (routes, users, items) comes from an RNG seeded with the plan's seed. If more than
`max_in_flight` requests are outstanding (256 by default; batches use 512), new arrivals are dropped and counted, not
queued.

| On the workload | For |
|---|---|
| `describe()` | `generator`, `request_rate_rps`, `users`, `mix` (normalized to fractions), `max_in_flight` |
| `set_rate_multiplier(m)` | Injectors: scale the arrival rate; `1` is baseline. The traffic spike uses it. |
| `outcomes()` | Injectors: what the client has seen so far, `{"sent", "dropped", "responses": {"2xx": …, "5xx": …, "error": …}}`. A response counts when it comes back; `error` is no HTTP response at all. The traffic spike records the difference across its window. |
| `requests_sent()`, `current_rps` | Injectors: how much has been sent, and the rate right now |
| `set_retry_policy(r)`, `retry_stats()` | Injectors: resend failed requests (5xx or no response) `r` times on average, a second apart, until one succeeds; `0` turns retries off. Retry amplification uses them ([CASCADE.md](CASCADE.md)). |

`GET /orders/{id}` reads back orders the run created. Until the first one exists (about a second
into a run) it gets a 404, as a stale link would. Which order a read picks is the one thing in
the sequence that depends on the API's answers.

A traffic spike's `observed` is the client's view of its window: `requests_sent`,
`achieved_rps`, `requests_dropped`, and `responses` by class.

---

## The manifest

One JSON object per experiment at `experiments/<experiment_id>/manifest.json` in the telemetry
bucket. **Every field is Tier-2:** nothing in a manifest may reach the feature matrix.

```json
{
  "schema_version": "1.0",
  "experiment_id": "exp-20261012T041500Z-3f9a",
  "status": "COMPLETED",
  "incident_type": "DEPENDENCY_FAILURE",
  "severity": "HIGH",
  "seed": 20261012,
  "created_by": "jake",
  "started_at": "2026-10-12T04:15:00.000Z",
  "ended_at": "2026-10-12T04:30:00.000Z",
  "workload": { "request_rate_rps": 20 },
  "activations": [
    {
      "fault_id": "exp-20261012T041500Z-3f9a#0",
      "injector": "payment-failure",
      "target": "payment-service",
      "intensity": 0.8,
      "band": { "parameter": "timeout_ms", "low": 2500, "high": 3500 },
      "params": { "timeout_ms": 3300 },
      "observed": {},
      "active_from": "2026-10-12T04:20:00.000Z",
      "active_until": "2026-10-12T04:25:00.000Z"
    }
  ],
  "telemetry": {
    "bucket": "anomalypulse-telemetry-<account>-us-east-2",
    "prefixes": ["raw/", "metrics/"]
  }
}
```

| Field | Notes |
|---|---|
| `experiment_id` | `exp-<UTC start>-<4 hex>`. Not a sequence number; a dataset's registry assigns those. |
| `status` | `RUNNING` when the run starts, then `COMPLETED`, `FAILED` (the runner hit an error) or `ABORTED` (interrupted). **A manifest still at `RUNNING` after its run is a run that died.** |
| `incident_type` | The **intended** experiment-level label. See "Reading a manifest" below. |
| `severity` | `LOW` / `MEDIUM` / `HIGH` from the highest activation intensity, by thirds; `null` for `NORMAL`. |
| `seed` | 0 to 2³²−1. Same plan and same seed resolve the same `params`. |
| `started_at`, `ended_at` | Telemetry's timestamp format (UTC, millisecond precision, `Z`). `ended_at` is `null` while `RUNNING`. |
| `workload` | Open object: whatever the workload's `describe()` returned. |
| `activations` | One entry per injected fault; empty for `NORMAL`. |
| `activations[].band` | The band the intensity was mapped onto, so the manifest alone proves which bands a run used. |
| `activations[].params` | Open object: what was **asked for**. Repeats from the seed. |
| `activations[].observed` | Open object: what the injector **measured**. Does not repeat. Empty until the run ends. |
| `activations[].active_from`, `active_until` | The fault's window; start inclusive, end exclusive. |
| `telemetry` | Where the run's telemetry is: everything under those prefixes between `started_at` and `ended_at`. |

The schema is closed (`additionalProperties: false`) everywhere except `workload`, `params` and
`observed`, and every key is required (nullable keys are present with `null`). On top of the
schema, `manifest.validate()` checks: the run ends after it starts; each window has a positive
length and does not open before the run; a `COMPLETED` run's windows end inside it; each
`fault_id` belongs to this experiment and is unique; `band.low <= band.high`; `severity`
matches the intensities; a `CASCADING_FAILURE` run has two or more faults active at the same
time; every timestamp is a real date; and the whole thing is JSON-serializable
(a `Decimal` straight from DynamoDB, or NaN, is a validation error rather than a crash mid-write).

### Reading a manifest

- **Slice telemetry by time.** Requests are not tagged with `experiment_id`: the telemetry schema
  is frozen, and the id maps 1:1 to the label, so it would be a leak.
- **Label windows from `activations`, but read `incident_type` first.** A cascade and a
  confounder (project plan §6b, Control 3) both have two or more overlapping activations. They
  differ only in the top-level label: a cascade is `CASCADING_FAILURE`; a confounder is a
  single-fault type with two activations. Apply "two or more concurrent faults →
  `CASCADING_FAILURE`" only when `incident_type` is `CASCADING_FAILURE`.
- **Use only `COMPLETED` runs.** A `FAILED` or `ABORTED` manifest keeps the windows it had
  *planned*, which may run past `ended_at`.
- **Use only runs a dataset's registry holds:** the experiments in `datasets/<name>/tier2/experiments.jsonl`
  ([DATASET.md](DATASET.md)), which also has each run's records already sliced and deduplicated. Validation, test and
  live runs made outside a batch belong to no dataset.
- **Deduplicate records by `(service, request_id)`.** The shipper delivers at least once.
- **A run's first minute differs from the rest of its baseline.** For the first second or so,
  `GET /orders/{id}` gets 404s (no order exists yet). After an idle gap, the run also starts on
  cold functions: at 20 rps the first minute had 9 Product cold starts and peaked at 18
  concurrent executions, against 5–9 later. Back-to-back runs start warm. The labeler drops each run's first minute
  ([LABELING.md](LABELING.md)), so every run's baseline is alike.
- **A `db-throttling` fault starts at `observed.label_from`**, not at `active_from`: 5 s after the
  injector saw DynamoDB's burst bank spent. Until then burst capacity absorbs the load and the
  injector's surge settles; exclude the stretch before it, as recovery is excluded
  ([DB_THROTTLING_INJECTOR.md](DB_THROTTLING_INJECTOR.md)).
- **`severity` is relative to the band**, not to the native value: 0.9 in a 2×–4× band is `HIGH`,
  0.1 in a 6×–8× band is `LOW`. To compare magnitudes across bands, read `params`.
- **A `NORMAL` run has no activations**, including a run of the `noop` injector.

---

## Teardown and cost

The simulator creates **no infrastructure**. It uses two small on-demand tables and one S3
prefix that the shared stack already owns.

| What a run writes | What happens to it |
|---|---|
| The manifest, `experiments/<id>/manifest.json` | **Kept on purpose.** It is the ground truth, it is tiny, and the `experiments/` prefix has no lifecycle rule. |
| The lock item | Deleted at the end of every run, including failed and aborted ones. |
| Fault-config items | Deleted at the end of every run, including failed and aborted ones. |

So after a run that ended on its own, in any status, **there is nothing to tear down.**

If the process was killed outright (`kill -9`, a stopped instance):

- Fault-config items stop applying when their window ends, and DynamoDB's TTL removes them
  later. No service stays broken.
- The lock expires 5 minutes after the run's planned end; until then new runs are refused.
- The manifest stays at `RUNNING`, which marks the run as dead. Don't use its telemetry.

To clear both immediately:

```bash
python -m simulator cleanup
```

It deletes every fault-config item and releases the dead run's lock. It **refuses while a lock
is still live**, because that run may be going and deleting its faults would silently ruin its
labels. `--force` overrides that; only use it when you know the run is dead.

**Cost.** The simulator itself costs a handful of DynamoDB and S3 requests per run. An experiment's cost is the traffic
its workload sends and whatever its injector drives: measured on the test set, $0.28 per experiment at list price, most
of it the shop's own requests ([COST_AND_PERFORMANCE.md](COST_AND_PERFORMANCE.md)). A traffic spike multiplies the
traffic in its window. Nothing keeps sending after a run ends: the workload lives in the simulator process.

### Capacity

**The account allows 1,000 concurrent Lambda executions**, shared by every function, the shipper included. The 20 rps
capacity check (`exp-20261015T000130Z-85b4`, a 10× spike to 200 rps) had no throttles anywhere: peak concurrency was 55
during the spike and 5–9 at baseline, the client sent 200.04 rps and 200.01 rps landed, with nothing dropped and no
errors. The stress slice's spikes, up to 12× (240 rps), ran from the runner with nothing dropped
([TEST_SET.md](TEST_SET.md)). The heaviest cascades held up to about 700 functions running at once, still within the
limit ([EVALUATION_INTEGRITY.md](EVALUATION_INTEGRITY.md), "Evidence").

**What throttling looks like, if it ever comes back.** A client request that Lambda throttles
never reaches its handler, so it leaves **no telemetry record**. Only the client's 5xx count
sees it, in a spike's `observed.responses`. A throttled Order-to-Payment invoke is worse for
labels: Order records a 502 with `dependency_error: true`, which reads like a dependency
failure.

---

## Tests

```bash
cd AnomalyPulse/simulator
pip install -r requirements-dev.txt
python -m pytest -q
```

No test reaches AWS or needs credentials. `test_injectors.py` includes contract tests that run
against **every registered injector** (same seed → same params; params are plain JSON; the
activation fits the manifest), so a new injector file is checked as soon as it exists.

## Evidence

- 2026-10-12: a no-op run went end to end through the CLI and wrote a valid manifest (`exp-20261012T054951Z-ec18`).
- 2026-10-15: the baseline workload held steady for 15 minutes at 20 rps, 0% errors, per-minute CV 0.027
  (`exp-20261015T040828Z-0382`); a 10× spike landed 199.96 rps with no errors (`exp-20261015T165252Z-cd32`).
- 2026-10-15: a payment failure turned all 302 `POST /orders` in its window into 502s with `dependency_error`
  (`exp-20261015T143135Z-19bc`); a +950 ms Lambda degradation moved Product's `lambda_duration_ms` from 2.7 to 953 ms,
  on schedule (`exp-20261015T144039Z-4344`).
- Every injector passes the contract tests above, so the same seed always records the same configuration.
