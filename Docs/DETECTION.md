# Anomaly detection

**Code:** `AnomalyPulse/ml/job/` (`train_iforest.py`, `train_binary.py`, `detection.py`),
`AnomalyPulse/ml/compare_detectors.py`

Two detectors answer NORMAL vs ANOMALY for one window (plan §8); every incident label counts as ANOMALY.
The **Isolation Forest** models production, where nobody labels incidents. The **supervised binary
detector** (logistic regression) shows what labels buy. Both train through the launcher and are
packaged for the Diagnosis Lambda ([ML_INFERENCE.md](ML_INFERENCE.md)): the forest as a detector
(`task: anomaly_iforest`, `threshold` on `score_samples`), the supervised one as a classifier
(`task: anomaly_binary`, classes `[ANOMALY, NORMAL]`). The forest is the one served live, ahead of the classifier
([LIVE_DIAGNOSIS.md](LIVE_DIAGNOSIS.md)); the supervised detector is a comparison point. Why the forest's cut-off is
set as it is: [Decisions/ML.md](../Decisions/ML.md).

```bash
cd AnomalyPulse
python -m ml.launch train --script ml/job/train_iforest.py   # --set fit_on=all, threshold_rule=offset, ...
python -m ml.launch train --script ml/job/train_binary.py    # --set estimator=xgboost
aws s3 cp <S3ModelArtifacts> iforest.tar.gz --profile dev    # each job's package (the launcher prints it)
python -m ml.compare_detectors iforest.tar.gz binary.tar.gz  # the tables below, and the M4-5 guard
```

Neither script can go through `ml.launch tune`: the tuning job maximizes `validation:macro_f1`, which
they don't print.

## Healthy and fault-start windows

The labeling policy gives a window a fault's label only when the fault is active for at least 30 s of it
([`LABELING.md`](LABELING.md)). So NORMAL windows come in two kinds, told apart by the labels' `fault_ms`:

| Kind | What it is | Validation windows |
|---|---|---|
| healthy | NORMAL, no fault active at all | 336 |
| fault-start | NORMAL, a fault active for under 30 s of it. On v1 always the minute a fault starts in, followed by the fault's first labeled window | 39 |

A detector that flags a fault-start window has caught a real fault early, but the labels count it as a
false positive. On validation, every false alarm the supervised detector raised, and every one the forest
raised at its first cut-off, was a fault-start window. So each package reports three numbers where one
would hide this:

- `fpr`: flagged NORMAL windows of either kind, as the labels say;
- `fpr_healthy`: flagged healthy windows, the false alarms an operator would see;
- `fault_start_flagged`: flagged fault-start windows, faults caught early.

DB throttling has no fault-start windows: its first minutes are excluded as onset.

## The Isolation Forest's cut-off

The forest scores each window; the cut-off is the one choice that needs any labels. `threshold_rule`:

- **`fpr`** (packaged): flag `target_fpr` (1%) of validation's healthy windows, the cut a team could set
  from a period it knows was quiet.
- `offset`: scikit-learn's own (−0.5), no labels at all.
- `f1`: the best F1 on validation. Picked on the same labels it's scored on, so the optimistic case.

The forest fits on the NORMAL training windows (`fit_on=normal`: "a quiet baseline week"), fault-start
ones included. Fitting on healthy windows only did worse (recall 0.88 at 1% of healthy windows flagged).
The fully label-free fit (`fit_on=all`) scores the same as the packaged forest at the 1% cut (recall
1.000, 4 healthy windows flagged; ROC AUC 0.960 against 0.955).

## Validation results

Measured 2026-10-31 on jobs `anomalypulse-train-iforest-20261031T224214Z` and `anomalypulse-train-binary-20261031T224214Z`
(119 s and 114 s billed): both Completed, every launcher check PASS. Validation is 140 runs, 885
windows: 510 incident, 336 healthy, 39 fault-start.

| validation | Isolation Forest | supervised |
|---|---|---|
| recall | 1.000 | 0.986 |
| healthy windows flagged (`fpr_healthy`) | 4 of 336 (0.012) | 0 of 336 |
| fault-start windows flagged | 38 of 39 | 4 of 39 |
| FPR, against the labels | 0.112 | 0.011 |
| precision, against the labels | 0.924 | 0.992 |
| F1, against the labels | 0.960 | 0.989 |
| ROC AUC, against the labels | 0.955 | 0.999 |
| recall at 1% of healthy windows flagged | 1.000 | 1.000 |

**The cost of going unsupervised is close to nothing here.** Every incident window scores above every
healthy window, for both detectors: each could catch all 510 before a single healthy alarm. They differ
on the fault-start minute. The forest flags it (38 of 39); the supervised detector learned the labels'
30-second rule and mostly doesn't (4 of 39). That's why the forest trails on every number measured
against the labels, and why those numbers undersell it. The forest's 1.2% of healthy windows flagged is
its target by construction, the cut having been set on those windows; on the train split the same cut
flags 2.5% (34 of 1,344) and still catches every incident window. All of this is validation, drawn
from the training bands. The test set's held-out bands, confounders, 2- and 12-minute faults and
shifted traffic mix (plan §6b) are where a gap can open; M9 reports it.

Share of windows flagged, by label: the forest 1.00 for every incident type; the supervised detector
1.00 cascading and DB throttling, 0.99 dependency failure and Lambda degradation, 0.97 traffic spike.

Isolation Forest cut-off rules on validation:

| rule | threshold | recall | F1 | FPR (labels) | healthy flagged | fault-start flagged |
|---|---|---|---|---|---|---|
| `fpr`, 1% of healthy (packaged) | −0.3695 | 1.000 | 0.960 | 0.112 | 4 of 336 | 38 of 39 |
| `offset` | −0.5000 | 0.678 | 0.786 | 0.064 | 0 | 24 of 39 |
| `f1` | −0.3926 | 1.000 | 0.964 | 0.101 | 0 | 38 of 39 |

**The Feature/Label Boundary guard** passes on both packages' 106 columns.

### Detection latency

From the fault's start (the labels' `fault_ms`; DB throttling's `label_from`) to the end of the first
flagged incident window, per run. Only labeled incident windows count, so a flag in the fault-start minute
isn't credited.

| | Isolation Forest | supervised |
|---|---|---|
| runs detected | 112 of 112 | 112 of 112 |
| median | 77.5 s | 81.3 s |
| p90 | 105.0 s | 108.2 s |
| max | 119.3 s | 119.3 s |
| caught in the run's first incident window | 100% | 93.8% |

Latency is set by the one-minute window (plan §16), not the detector. A window is scored when its minute
closes, and inference takes milliseconds. A fault that starts *s* seconds into a minute is first
scorable at that minute's end (60 − *s* s) if it ran at least 30 s of it, or else at the next minute's
end (120 − *s* s). DB throttling's clock starts at `label_from`, and that minute is excluded as onset,
so its runs take 60–120 s (median 97.2 s for both).

## On the test set

The test set is scored the same way: `fpr` against the labels with `fpr_healthy` and `fault_start_flagged` beside it,
and detection timed from labeled incident windows only, so a DB-throttling onset minute is never scored. The forest's
cut-off is this package's `threshold`, set on validation and never changed. **It didn't survive the test set's shifted
endpoint mix:** the forest flagged all 2,280 test windows, while the default-mix stress runs from the same days had 0
of 20 healthy windows flagged ([TEST_SET_RESULTS.md](TEST_SET_RESULTS.md)). Live, a window counts only when the
classifier also names a fault, so the deployed rule still caught 99.9% of the test set's fault windows, with false
alarms on 2.4% of its healthy ones.

## On the live path

Live windows are built as training's were, but with no labels their temporal columns look back over every
earlier minute, and the live path scores minutes no label covers. Measured on validation
([`PIPELINE.md`](PIPELINE.md)): the forest's recall stays 510/510, and its healthy false alarms go from 4 to 5
of 336 (the first NORMAL minute after idle time). It also flags every minute whose look-back still holds a fault,
for about 3 minutes after a fault ends, and the first full minute after idle time. None of those minutes is
labeled, so no metric above counts them.

## Where live traffic comes from

The first live runs (the live-path checks of 2026-11-06 and 07) sent their traffic from laptops, and the forest
flagged about half of their healthy minutes. A 90-minute NORMAL run from the runner host, which sent all of `v1`'s
traffic, brought it back to `v1`'s rate (measured 2026-11-07):

| Healthy minutes | Traffic from | Minutes | Flagged | Median score |
|---|---|---|---|---|
| `v1`, slots 1–700 (2026-10-20 to 25) | the runner | 1,680 | 38 (2.3%) | −0.336 |
| `exp-20261107T221455Z-febb`, NORMAL, 90 minutes | the runner | 88 | 2 (2.3%) | −0.344 |
| The six live-path checks of 2026-11-06 and 07 | laptops | 33 | 16 (48.5%) | −0.367 |
| `exp-20261123T070939Z-ac0c`, NORMAL, 23 minutes (the demo's healthy check) | the runner | 21 | 15 (71.4%) | −0.376 |
| `exp-20261123T211018Z-7dbe`, NORMAL, 23 minutes (the same check, repeated) | the runner | 21 | 1 (4.8%) | −0.357 |

"Healthy" is the table above's rule: for a live run, from the manifest, its full minutes after the startup minute
and before the fault starts. A live window scores the same in the Diagnosis Lambda as here.

- **The runner doesn't guarantee the 2.3%.** Two healthy checks on 2026-11-23 ran from the runner in the default mix,
  14 hours apart. At 07:09 UTC the forest flagged 15 of 21 healthy minutes, 10 of them among the 16 after the 6-minute
  warm-up. At 21:10 UTC it flagged 1 of 21, and none of those 16. The classifier called every minute `NORMAL` in both,
  so no incident opened. After the warm-up, Product's mean Lambda duration was 2.90 ms in the first run and 2.42 in the
  second (validation 2.23), and Order's mean DynamoDB latency 4.35 and 3.97 ms (3.48). Why it varies isn't known: no
  service's code has changed since 2026-10-16, and two runs can't separate time of day from other causes. The demo's
  eight later healthy checks, to 2026-12-07, flagged none of those 16 minutes in six, 2 on 12-04 and 3 on 12-05; none
  opened an incident ([DEMO_RUNBOOK.md](DEMO_RUNBOOK.md), "Evidence").
- **What differs is the services' tail latency.** With laptop traffic, Product's p95 latency was 7.4 ms (runner
  6.2, `v1` 6.1), Order's p50 4.0 ms (runner and `v1` 3.3), and Order's DynamoDB latency and both Lambdas' p95
  duration were higher. These are measured inside the services, so the client changes what they see; why is not
  known. Validation's healthy windows score in a narrow band (−0.384 to −0.328) just above the cut-off
  (−0.3695), so a small shift flags many minutes.
- **The stack is a little slower than in October,** and the forest doesn't mind. On the runner run, Product's and
  Cart's mean Lambda duration were 0.3–0.4 ms above `v1`'s (Product 2.61 ms, `v1` 2.18), all 90 minutes.
- **`v1`'s days were steady:** each column's daily median barely moved from day to day (Product's mean Lambda
  duration 2.15–2.21 ms). The one exception is `v1`'s first hour, 2026-10-20 00:33Z: 50% of its healthy minutes
  flagged, then normal from the second hour on. The runner run, also its first hour after a start and after idle
  time, didn't repeat it, so that hour stays unexplained.
- **The classifier was unaffected:** it called every flagged healthy minute NORMAL, so none opened an incident
  ([`LIVE_DIAGNOSIS.md`](LIVE_DIAGNOSIS.md)).

So every live run's traffic comes from the runner ([DATASET.md](DATASET.md), "The runner host"), as the test set's
did. The first healthy minute after idle time is still flagged; the demo's 6-minute warm-up covers it.
