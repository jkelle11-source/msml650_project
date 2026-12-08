# Decisions: dataset v1

How dataset `v1` was generated, labeled and featurized, and the leakage controls around it. What is true now is in
[DATASET.md](../Docs/DATASET.md), [TRAINING_SET.md](../Docs/TRAINING_SET.md), [TEST_SET.md](../Docs/TEST_SET.md),
[EVALUATION_INTEGRITY.md](../Docs/EVALUATION_INTEGRITY.md), [LABELING.md](../Docs/LABELING.md) and
[FEATURE_MATRIX.md](../Docs/FEATURE_MATRIX.md).

## 2026-10-15 · Every experiment runs from one EC2 instance in the stack's region

**Decided:** All of `v1`'s batches, training and test, run on one non-burstable EC2 instance (`c7g.large`) in
us-east-2, reached through Session Manager, never on a laptop.
**Why:** Generation takes days of continuous running. A laptop that sleeps fails the run in progress, and one that
drops its network can record a `COMPLETED` run with a gap in its traffic. In the region, the simulator is milliseconds
from the application, which the throttling injector needs for its higher read rates. One client for every experiment
keeps the client out of the train/test difference: a change partway through would track the split. A burstable
instance would run short of CPU credits over days of load.
**Later:** From 2026-11-07 every live run's traffic came from it too ([ML.md](ML.md)). An idle stop was added on
2026-11-12, after the runner sat idle for about 64 hours (about $5).
**Where:** PR #69, then M4-1 (#16), PR #72; [DATASET.md](../Docs/DATASET.md), "The runner host".

## 2026-10-15 · 20 rps for every run, the test set included

**Decided:** Every experiment sends its baseline traffic at 20 rps, the CLI's default.
**Why:** Request rate is a feature. A rate that changed partway through would put a shift in `request_rate` that
tracks the generation date, which is the temporal split's variable.
**Where:** M3-2's validation; [SIMULATOR_INTERFACE.md](../Docs/SIMULATOR_INTERFACE.md).

## 2026-10-15 · Every run is 10 minutes: 3 of baseline, 5 of fault, 2 of recovery

**Decided:** Each run is 180 s of baseline, a 300 s fault (or cascade) and 120 s of recovery.
**Why:** 700 serial runs take about 117 hours instead of the CLI default's 175. The fault still keeps five one-minute
windows; dropping each run's first minute leaves two NORMAL baseline windows; recovery is excluded from training
anyway.
**Where:** M4 (milestone notes); [DATASET.md](../Docs/DATASET.md), "The run shape".

## 2026-10-16 · A dataset is pinned to one stack configuration and one runner

**Decided:** A dataset's first batch records the stack's configuration (every function's code hash, layers, runtime
version, memory and timeout; the Products table's capacity) and the runner's instance id. A later batch that sees any
difference is refused unless told otherwise (`--repin`). No deploy happens during generation.
**Why:** A deploy mid-generation would change what every later run measures, and that change would track the
generation date.
**Where:** M4-1 (#16), PR #72; [DATASET.md](../Docs/DATASET.md).

## 2026-10-17 · The test set is slots 701–1050, and the stress slice follows

**Decided:** Slots 1–560 are training, 561–700 validation, 701–1050 the test set and 1051 on the stress slice.
**Why:** The plan first wrote "701–1000", but its own test set is 350 experiments (§17).
**Where:** M4-3 (#18), PR #74; [EVALUATION_INTEGRITY.md](../Docs/EVALUATION_INTEGRITY.md), "Control 2".

## 2026-10-17 · The stress slice's upper ends and the retry bands

**Decided:** The stress bands end at 12× traffic, 2,000 ms of added latency, 8× throttling and 5,500 ms of payment
failure. Retry amplification's bands split the 0.5–2.5 range of the example cascade into four interleaved pieces, with
no stress band.
**Why:** 12× is a short step past the 10× validated end to end; wider risks the client dropping requests, which the
batch rejects. 8× is the highest throttling ratio validated on the stack. 2,000 ms stays well under the services' 10 s
timeout, so a run measures a slow service, not a caller's timeout. Order stops waiting for Payment at 6 s, so a
payment band up to 6,000 ms would fail some requests as Order's timeouts instead of Payment's 503s: two failure modes
in one band. The plan's stress slice has no retry axis.
**Where:** M4-3 (#18), PR #74; [EVALUATION_INTEGRITY.md](../Docs/EVALUATION_INTEGRITY.md), "Control 1".

## 2026-10-17 · Throttling bands stay defined on the ratio

**Decided:** No further runs to explain why Product's p95 doesn't rise with the throttling ratio; the bands stay on the
ratio.
**Why:** Under throttling, Product's p95 sits on a step of the SDK's retry ladder (1.59 s or 3.19 s) whatever the
ratio, but the throttle counts, the Tier-1 signal that measures the ratio, rise with it. The test bands are therefore
still interpolation in what the model sees, and the labels are unaffected.
**Where:** M4-3 (#18), closing M4-1's open item; [EVALUATION_INTEGRITY.md](../Docs/EVALUATION_INTEGRITY.md),
"Throttling bands and latency".

## 2026-10-17 · Confounders stay a test-only probe, scored three ways

**Decided:** Confounders (two unrelated faults over the same window, labeled with the first one's type) appear only in
the test set, as the plan has them. Over their windows with both faults active, the evaluation reports the share
predicted as either fault's type, as the labeled type, and as `CASCADING_FAILURE`.
**Why:** Every training example with two faults active is a cascade, so a model that learned cascades will likely call
a confounder a cascade. A high `CASCADING_FAILURE` share is then a finding about what the model learned, not a data
error, and the three shares show it.
**Later:** On the test set the classifier called 53.1% of the confounder windows with both faults active a cascade,
and a traffic spike with a dependency failure a cascade every time ([TEST_SET_RESULTS.md](../Docs/TEST_SET_RESULTS.md)).
**Where:** M4-3 (#18), PR #74; [EVALUATION_INTEGRITY.md](../Docs/EVALUATION_INTEGRITY.md), "Confounders".

## 2026-10-17 · Queues built in shuffled blocks, with bands half and half

**Decided:** Josh's proposal, refined: every 20 training or validation slots hold exactly 4 NORMAL, 4 traffic spikes,
4 throttling runs, 3 Lambda degradations, 3 payment failures and 2 cascades, shuffled with a fixed seed. Bands are
spread half and half by index, slots are numbered after shuffling so slot order is generation order, training runs
before validation, and training goes in four daily queues of 140.
**Why:** A plain shuffle of a whole split can still bunch a class into one day, and then the time of day or that day's
AWS state goes with the label. A block of 20 runs (about 3.3 hours) can't.
**Where:** M4-2 (#17) and M4-3 (#18); [EVALUATION_INTEGRITY.md](../Docs/EVALUATION_INTEGRITY.md), "Building a queue".

## 2026-10-18 · Throttling before the spike, 512 open requests, a one-sided throttle check

**Decided:** In the `throttle-spike-slowdown` template, DB throttling starts first and the spike arrives 75 ± 10 s
later. The batch's client keeps up to 512 requests open, up from 256. The batch's steady-throttle check rejects a rate
only when it is too low.
**Why:** The spike-first template was rejected three times out of three on the runner: as the throttling surge spent
the burst bank under a 7.9× spike, nearly every Product read climbed the SDK's retry ladder, about 164 requests were
open at once, and the client dropped some. With throttling first, the heavy cascades still kept 100–150 requests open,
with bursts past 256. The cap stops at 512 because each open `POST /orders` holds an Order and a Payment Lambda, and
the account runs 1,000 at once. A spike in the same cascade adds reads the ratio doesn't count, so the throttle rate
can legitimately exceed `1 − 1/offered_ratio`; burst capacity only ever lowers it.
**Where:** M4-3 (#18), PR #74; [EVALUATION_INTEGRITY.md](../Docs/EVALUATION_INTEGRITY.md), "Cascade templates".

## 2026-10-19 · The labeling rules

**Decided:** A fault labels a window when it is active for at least 30 s of it, the plan's 50%. Retry amplification
doesn't count as a fault for "two or more faults active". A DB-throttling fault counts from `label_from`, and any
window overlapping its onset is excluded. Each run's startup minute and partial windows are excluded. Only `v1`'s
labels are stored in S3; a validation dataset is labeled from a local copy.
**Why:** Retries fail nothing themselves: they re-send what another fault failed, so payment failure with retries looks
like more payment failure. Before `label_from`, DynamoDB's burst capacity is absorbing the load and the injector's
surge is settling, which real throttling doesn't have. The startup minute carries 404s and cold starts that no other
baseline minute has. Validation datasets exist to check the code, not to train on.
**Where:** M4-4 (#19), PR #73; [LABELING.md](../Docs/LABELING.md).

## 2026-10-19 · Temporal features look back over labeled windows and the startup minute only

**Decided:** A window's rolling means, standard deviations and changes draw only on the run's labeled windows and its
startup minute.
**Why:** Looking back over every window put the throttling surge's p95 and 5xx into the first labeled throttling
window's `_roll_mean_3`: the injector's way of spending the burst bank, which real throttling doesn't have. Blanking
the features that drew on an excluded window was ruled out, because blanks would appear in training only where
throttling starts, a fingerprint of their own. Without the startup minute, every run's first labeled window, always
NORMAL, had empty temporal features.
**Where:** M4-5 (#20), PR #76, from M4-4's review; [FEATURE_MATRIX.md](../Docs/FEATURE_MATRIX.md).

## 2026-10-19 · Every band combination per template, targets in turn per band, a stricter spot check

**Decided:** A cascade template's runs go through every combination of its stages' bands. Lambda degradation's targets
take turns within each band. The spot check requires every metric field, a snapshot per service per minute, and a
record per request the client sent, for every run in the newest batch's queue.
**Why:** Stages that alternated together gave a template only two of its combinations, so a heavy stage always came
with the same band of the others. Taking turns over all Lambda runs had sent cart-service 12/9 by band in training and
5/0 in validation. The earlier spot check had missed all four kinds of missing telemetry it was tried on.
**Where:** M4-2 (#17), PR #75 (its review); [TRAINING_SET.md](../Docs/TRAINING_SET.md).

## 2026-10-25 · The shared stack frozen until the test set exists

**Decided:** `anomalypulse-shared` was not deployed while `v1` was generated. Everything M5–M8 added went into stacks
of its own, reading the shared stack's SSM parameters, and read telemetry through an EventBridge schedule or a second
subscription filter, never S3 notifications on the shared bucket. Nothing new wrote under `raw/`, `metrics/`,
`experiments/` or `datasets/`, and nothing was edited in the console.
**Why:** The test set had to come from the same system as the training set, or its scores would partly measure the
change. `v1`'s pin covers only the service functions, the metrics extractor and the Products table, but a deploy can
change far more that shapes the telemetry: `Globals`, environment variables, the shipper and its filters, API Gateway,
the other tables.
**Later:** The stack still read its 2026-10-16 03:17 UTC update after the last test batch, and the freeze ended on
2026-11-16, with `v1` complete.
**Where:** PR #78; [TEST_SET.md](../Docs/TEST_SET.md), "How the test set was kept unseen".

## 2026-11-12 · Training jobs refuse test runs, by date

**Decided:** `ml/job/train.py` refuses any run dated after 2026-10-25, training's last day; `ml/evaluate.py` opts out.
**Why:** IAM can't tell test labels from training labels, which share a prefix, so only the launcher's channel
manifests kept test runs out of a SageMaker job. A check inside the job means a launcher bug can't train on the test
set. A job's channel holds only run ids, so the check reads the date in each id.
**Where:** M9-1 (#33), from M5-1, PR #107; [TEST_SET.md](../Docs/TEST_SET.md).

## 2026-11-13 · A 2-minute throttling run waits so its fault opens at :35–:50

**Decided:** The batch delays the start of a 2-minute DB-throttling run by up to 45 s, so its fault opens at :35–:50 of
a minute. The rejection of a run with no labeled window, decided in M4-4's review on 2026-10-19, stays as a backstop.
**Why:** Such a fault is labeled for 72 s, from `label_from` to its end, which leaves no labeled window when
`label_from` falls in a minute's first 18 s: about 3 runs in 10. A rerun never helps, because it opens at the same
second (runs last whole minutes, back to back), as the validation batch found three times.
**Where:** M9-1 (#33), PR #107 (commit `c13d8ff`); [LABELING.md](../Docs/LABELING.md), "Windows per run".
