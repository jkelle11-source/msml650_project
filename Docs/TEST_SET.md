# Dataset v1: the test set and the stress slice

**Generator:** `AnomalyPulse/simulator/build_queues.py` (test seed `20261112`) · **Queues:**
`AnomalyPulse/simulator/queues/v1-test-1..3.json`, `v1-stress.json`, and `m9-1-validation.json`, which ran first ·
**Tests:** `AnomalyPulse/simulator/test_build_test_queues.py`, `AnomalyPulse/ml/test_train_guard.py`

Experiments 701–1050 of dataset `v1` (the test set) and 1051–1070 (the stress slice), generated on the runner host
after training, from the test and stress bands with the diversity protocol
([EVALUATION_INTEGRITY.md](EVALUATION_INTEGRITY.md)). Training and validation are in [TRAINING_SET.md](TRAINING_SET.md);
how batches, the registry and the export work is in [DATASET.md](DATASET.md).

## The queues

| Slots | Phase | Queue file | Blocks | Runs |
|---|---|---|---|---|
| 701–840 | `test` | `v1-test-1.json` | 2 of 70 | ~23.6 h |
| 841–980 | `test` | `v1-test-2.json` | 2 of 70 | ~23.6 h |
| 981–1050 | `test` | `v1-test-3.json` | 1 of 70 | ~11.8 h |
| 1051–1070 | `stress` | `v1-stress.json` | 1 of 20 | ~3.3 h |

The test set follows training's rules ("Building a queue") with its own seed, so the training queues are unchanged
(`build_queues --check` rebuilds all nine files):

- **Blocks of 70** holding exactly `integrity.TEST_BLOCK`: 12 NORMAL, 12 traffic spike, 12 DB throttling,
  9 Lambda degradation, 9 payment failure, 6 cascades, 6 confounders, 4 varied-duration runs, shuffled.
- **Every test run in the shifted endpoint mix** `[40, 25, 15, 10, 10]`. The stress slice keeps the default.
- **Test bands half and half:** 30/30 for spikes and throttling; Lambda 23/22 and payment 22/23 (the extra
  run in opposite bands). Lambda's four targets take turns within each band (11 or 12 each).
- **Cascades** cycle the four templates (8/8/7/7), each going through its stages' band combinations, so each
  stage is within one run of half and half.
- **Confounders** cycle the four pairs (8/8/7/7), each labeled as its first fault, never `CASCADING_FAILURE`.
  Every pair goes through all four band combinations of its two faults.
- **Varied durations:** 5 each of traffic spike, throttling, Lambda degradation and payment failure; 10 of
  2 minutes and 10 of 12, 10 in each band; every injector has each duration in each band.
- **The stress slice:** 5 runs of each injector in its stress band (spike 10–12×, Lambda +1,500–2,000 ms,
  throttling 6–8×, payment 5,000–5,500 ms), one shuffled block, Lambda targets in turn.

| Class | Test (701–1050) |
|---|---|
| NORMAL | 60 |
| TRAFFIC_SPIKE | 60 (+5 varied, +16 confounders as first fault) |
| DATABASE_THROTTLING | 60 (+5 varied, +7 confounders) |
| LAMBDA_DEGRADATION | 45 (+5 varied, +7 confounders) |
| DEPENDENCY_FAILURE | 45 (+5 varied) |
| CASCADING_FAILURE | 30 |
| Confounders | 30 |
| Varied duration | 20 |
| **Total** | **350** |

## How the test set was kept unseen

1. **No training job can read a test run.** `ml/job/train.py`'s `load_runs`, which every job script uses, refuses any
   run whose id is dated after training's last day (`LAST_TRAINING_DAY`, 2026-10-25): a run's id starts with its UTC
   start time, and the batch refuses a test run on a training day, so every run from slot 701 on is later.
   `ml/evaluate.py` opts out (`load_runs(..., allow_test=True)`), since the test set is scored with it;
   `ml/test_train_guard.py` checks that all five job scripts refuse a test run and the evaluation script loads one.
2. **The system was the one training ran on.** Before the first test batch (2026-11-12), `anomalypulse-shared`'s
   `LastUpdatedTime` still read `2026-10-16T03:17:23Z`, from before `v1` was pinned, and the simulator's code had
   changed since training's commit (`0557121`) only in the test set's queue generator, its tests and queue files.
   After the validation batch, `batch.py` changed too, but only to set when a 2-minute throttling run starts (below),
   not what it sends or measures. The batch's own pin check covered the service functions, the metrics extractor and
   the Products table.
3. **The untried kinds ran first, apart.** The validation queue (`m9-1-validation`, never `v1`) ran the test-set kinds
   that had never run on the runner, each at its heaviest: a 12-minute fault of each injector, a 2-minute throttling
   fault, the four confounder pairs and each injector's stress band.

Only counts were read until the test set was scored: no feature values and no scores.

**A 2-minute throttling run waits up to 45 s before it starts**, so its fault opens at :35–:50 of a minute and always
leaves a labeled window ([LABELING.md](LABELING.md), "Windows per run"). Without the wait, a fault opening at :12–:29
leaves none, and a rerun opens at the same second, since every run lasts whole minutes and starts as the one before
ends: the validation batch's slot 705 opened at :23.964, :26.969 and :27.356 (`batch.SHORT_THROTTLE_OPENS_S`).

## Status

| Queue | Batch | Started (UTC) | Accepted | Exhausted | Spot check | Labels + features |
|---|---|---|---|---|---|---|
| m9-1-validation | `batch-20261113T154822Z-a5c3` | 2026-11-13 15:48 (finished 18:37) | 12 of 13, in 15 runs (2 reruns) | 1: slot 705, the 2-minute throttling fault, opened at :23.964, :26.969 and :27.356, so no labeled window (fixed since by the start wait) | Passed | — |
| m9-1-throttle-check | `batch-20261113T184934Z-0f91` | 2026-11-13 18:49 (finished 19:06) | 1 of 1, in 1 run: the fault opened at :35.080, so it didn't need to wait | 0 | Passed | — |
| v1-test-1 | `batch-20261113T224227Z-83c9` | 2026-11-13 22:42 (finished 11-14 22:24) | 140 of 140, in 140 runs (0 reruns); slot 829 waited 26.943 s, its fault opened at :35.001, and it has its labeled throttling window | 0 | Passed | Done: all 840 v1 runs labeled and built, 0 test runs with a feature error or a missing snapshot |
| v1-test-2 | `batch-20261114T231040Z-9394` | 2026-11-14 23:10 (finished 11-15 22:52) | 140 of 140, in 140 runs (0 reruns); slot 945 waited about 22 s, its fault opened at :35.000, and it was accepted first time with its labeled throttling window | 0 | Passed | Done: all 980 v1 runs labeled and built, 0 test runs with a feature error or a missing snapshot |
| v1-test-3 | `batch-20261116T012700Z-da71` | 2026-11-16 01:27 (finished 13:20) | 70 of 70, in 70 runs (0 reruns) | 0 | Passed | Done: all 1,070 v1 runs labeled and built, 0 test runs with a feature error or a missing snapshot |
| v1-stress | `batch-20261116T133158Z-7dc6` | 2026-11-16 13:31 (finished 17:07) | 20 of 20, in 21 runs (1 rerun: slot 1069's first window ran on burst capacity) | 0 | Passed | Done, with v1-test-3's |

## Evidence

- **Generated on separate days:** every test and stress run's `generation_date` in `tier2/experiments.jsonl` is
  2026-11-13 to 11-16, after training's last day, 2026-10-25, and `integrity.temporal_split` accepts the whole registry
  (560 train, 140 val, 350 test, 20 stress).
- **Held-out bands, no overlap:** every test entry's bands are `BANDS[...]["test"]`, which `check_bands` proves
  interleave with training's; `run-batch` refuses a `v1` entry that breaks it.
- **The extreme slice tagged separately:** slots 1051–1070, phase `stress`, in their own queue and batch.
- **Confounders and varied durations present and correctly labeled:** 30 confounders labeled as their first fault,
  none with a `CASCADING_FAILURE` window, and 20 varied-duration runs, all labeled without errors.
- **The scored models predate the test set:** `incident_type` was promoted 2026-10-29 18:21 UTC
  (`anomalypulse-hpo-261028173159-003-28af89d1`) and `anomaly_iforest` 2026-11-06 19:34 UTC
  (`anomalypulse-train-iforest-20261031T224214Z`), both read 2026-11-12. If either is promoted again, it must be from
  training's runs only, which the guard enforces.
