# Cascading failures

A cascade is one run with several faults whose windows start one after another and overlap.
It is a `runner.Plan`, so the lock, the manifest and the teardown are the framework's
([SIMULATOR_INTERFACE.md](SIMULATOR_INTERFACE.md)). The four cascade templates dataset `v1` uses, and their bands,
are in [EVALUATION_INTEGRITY.md](EVALUATION_INTEGRITY.md), "Cascade templates".

```bash
cd AnomalyPulse
python -m simulator start-cascade --spec simulator/cascades/example.json --seed 7 --dry-run    # no AWS
bash infra/runner/drive.sh run cascade start-cascade --spec simulator/cascades/example.json   # a real run, on the runner
```

`--dry-run` prints the manifest the run would start with and the planned concurrency. The same `--seed` gives the
same params and the same onset jitter.

Like `start-incident`, it sends baseline traffic for the whole run: 20 rps in the plan's mix by default. `--rps`,
`--users` and `--mix` change it. The traffic spike and retry amplification act through that traffic, so a cascade
with either needs it. The example spec runs 20 minutes (300 s baseline, 600 s cascade, 300 s recovery): a traffic
spike, then DB throttling, a slowdown of Order, and retry amplification.

## Spec

`baseline_s`, `cascade_s` (first onset to last window closing), `recovery_s`, and `stages` in the
order they begin. A stage: `injector`, `intensity`, `band`, `target`, `onset_delay_s` (after the
previous stage begins), `onset_jitter_s` (seeded, +/-), `duration_s` (default: until the cascade
ends). Unknown keys are errors. Magnitudes come from bands in the spec, never from code.

## Retry amplification

`retry-amplification` (parameter `retries_per_failure`) switches on retries in the workload
(`Workload.set_retry_policy()`) for its window:

- A **failure** is a 5xx or no response at all (a timeout, a reset). A 4xx is never retried.
- Each failed request gets `retries_per_failure` retries on average: 2.5 means two, and a third
  half of the time. Each goes out one second (`retry_delay_s`) after the attempt before it
  failed, and a success ends them.
- Retries are extra arrivals on top of the open-loop rate, so the slower the services get, the
  more traffic there is. They count as sent requests, and they draw from their own RNG, so the
  baseline request sequence does not change.
- When the window closes, retries still waiting are cancelled.
- `observed` is `retry_stats()`: `requests_retried`, `retries_sent`, `retries_dropped` (over
  `max_in_flight`), `retries_cancelled`.

Its label is `CASCADING_FAILURE`, and a `CASCADING_FAILURE` manifest needs two or more faults
active at once, so a run of `retry-amplification` alone is refused. Its bands are in
[EVALUATION_INTEGRITY.md](EVALUATION_INTEGRITY.md).

### It needs failures to amplify

Retries answer to failures, so `retry-amplification` does nothing unless a stage active at the same
time makes requests fail. In the validation run below, 2.1× DB throttling and a 380 ms Order
slowdown failed only 19 of 50,490 requests, so the stage retried **1** request and its phase looks
like the one before it. Throttling degrades as latency first (Product's retries absorb it):

| `db-throttling` ratio | Product 5xx (200 RCU) |
|---|---|
| 1.75×, 3.0× | 0 |
| 5.5× | ~1% |
| 8.0× (stress) | ~8–11% |

So **a spec that uses `retry-amplification` must overlap it with a stage that fails requests**:

- **`payment-failure`**, which fails every `POST /orders` in its window at any band. This is the
  only choice for **training** cascades: they must use training bands, and DB throttling's
  training bands stop at 4.5×, where Product barely fails.
- **`db-throttling` at 5.5× or above** fails ~1% of Product requests and more beyond; usable in
  test-band and stress-slice cascades only.

## Which windows are multi-fault

The manifest's `activations` already hold every window, so nothing extra is stored. Derive it:

```python
from simulator import cascade
cascade.concurrency_timeline(manifest)   # segments with count, faults, injectors
cascade.multi_fault_windows(manifest)    # only the stretches with 2+ active
cascade.multi_fault_windows(manifest, exclude_injectors=("retry-amplification",))
```

Use only `COMPLETED` manifests. Windows before the second fault begins have one fault active and are labeled by it.
Retry amplification does not count as a fault for "two or more faults active": it adds load and fails nothing itself,
so the labeler passes `exclude_injectors=("retry-amplification",)` ([LABELING.md](LABELING.md)).

## Cost and teardown

- `build_plan` refuses a run longer than 30 minutes (baseline + cascade + recovery); `--max-run`
  raises it on purpose. The workload sends traffic the whole run, so length is cost.
- An interruption or a failure: the runner stops every injector (retries go back to 0), deletes the
  experiment's fault-config items, writes FAILED/ABORTED and releases the lock.
- A killed process: `python -m simulator cleanup` (add `--force` only if the run is dead).

## Evidence

- 2026-10-15: the example spec (`exp-20261015T181216Z-ab5c`, seed 301, 20 rps) ran `COMPLETED`, released its lock and
  left no fault items. Its landed telemetry showed correlated symptoms across services: every service carried the
  spike's 3.2×, Product's p95 rose with the throttling (to 782 ms) and Order's p50 with the slowdown (4 to 454 ms), and
  all of it recovered. The manifest's activations, the CLI's printout and the telemetry report cut its phases at the
  same boundaries.
- Dataset `v1` holds 100 cascades (70 training and validation, 30 test), every one accepted
  ([TRAINING_SET.md](TRAINING_SET.md), [TEST_SET.md](TEST_SET.md)).
