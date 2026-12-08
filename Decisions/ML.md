# Decisions: the models

Training and inference, the detectors, the classifier and the Model 0 baseline. What is true now is in
[ML_INFERENCE.md](../Docs/ML_INFERENCE.md), [DETECTION.md](../Docs/DETECTION.md) and
[CLASSIFICATION.md](../Docs/CLASSIFICATION.md); how the live path combines the models is in
[LIVE_PATH.md](LIVE_PATH.md).

## 2026-10-29 · SageMaker trains; a Lambda serves

**Decided:** Models are trained and tuned in SageMaker. The trained package goes to a versioned S3 bucket, and the
Diagnosis Lambda loads it at cold start. There is no SageMaker endpoint.
**Why:** The plan's reasoning (§9): the models are tiny, and a real-time endpoint is billed every idle hour, which
would make it the most expensive idle component of an otherwise serverless design and leave cost per inference
meaningless.
**Later:** Measured on the test set, a Diagnosis Lambda call costs $5.6 × 10⁻⁷, and nothing runs between calls. A
real-time endpoint would cost $41–$60 a month idle; SageMaker Serverless Inference would cost about as little as the
Lambda ([COST_AND_PERFORMANCE.md](../Docs/COST_AND_PERFORMANCE.md)).
**Where:** M5-1 (#21), PR #79; [ML_INFERENCE.md](../Docs/ML_INFERENCE.md).

## 2026-10-29 · Training jobs see only training data

**Decided:** Every job runs with network isolation. Its code arrives through a channel, and its data through manifest
channels that list exactly the files it may read, from `v1`'s slots 1–700. The launcher's own role can't read a
feature or a label.
**Why:** A job then cannot reach the test set, or anything else, whatever its script does.
**Later:** A date check inside the jobs was added before the test set existed ([DATASET.md](DATASET.md),
2026-11-12).
**Where:** M5-1 (#21), PRs #79 and #81; [ML_INFERENCE.md](../Docs/ML_INFERENCE.md), "Training a model".

## 2026-10-29 · Pinned libraries, a pointer in SSM, and promotion that checks the package

**Decided:** A package lists every library its model uses, and each version must equal the training image's
(`ml/requirements-image.txt`), which the Lambda installs. The served model is named by one SSM parameter holding its
job, S3 address and version id. `promote` refuses a package that fails any check.
**Why:** A `joblib` file is a pickle, which another library version can load wrongly or not at all. One parameter
changes the job and the version together, and SSM keeps every earlier value, so a promotion can be undone by
promoting the previous job.
**Where:** M5-1 (#21), PR #79; [ML_INFERENCE.md](../Docs/ML_INFERENCE.md), "Package format 1".

## 2026-10-31 · The forest's cut-off flags 1% of validation's healthy windows

**Decided:** The Isolation Forest's threshold is set so that it flags 1% of validation's healthy windows (no fault
active at all), and every detector result reports false alarms on healthy windows apart from flags in a fault's first,
partial minute. The forest fits on all NORMAL training windows. The detectors are not tuned.
**Why:** The first version set the cut at 5% of every NORMAL window. Windows in which a fault has just started score
as anomalous, as they should, so that budget went on 19 of them, and the cut sat low enough to miss every
DB-throttling window and most Lambda degradations (recall 0.549). Set on healthy windows, the forest caught every
incident window with 4 of 336 healthy ones flagged. Fitting on healthy windows only did worse (recall 0.88). The
tuner maximizes macro-F1, which the detectors don't report.
**Later:** The cut-off didn't survive the test set's shifted traffic mix: the forest flagged every test window
([TEST_SET_RESULTS.md](../Docs/TEST_SET_RESULTS.md)).
**Where:** M5-2 (#22), PR #83 and its review; [DETECTION.md](../Docs/DETECTION.md).

## 2026-10-31 · Logistic regression, not XGBoost, as the incident classifier

**Decided:** The tuned logistic regression is the classifier the system serves, although the plan named XGBoost. The
choice is not revisited on test numbers.
**Why:** It had the higher validation macro-F1 (0.9923, against 0.9871 for the tuned XGBoost), and every difference
between them was in a fault's first minute.
**Later:** On the test set the tree models fell further: macro-F1 0.61–0.70 against logistic regression's 0.869, each
calling every dependency-failure window a cascade ([BASELINE_AND_INTEGRITY.md](../Docs/BASELINE_AND_INTEGRITY.md)).
**Where:** M5-3 (#23), PR #82, Jake's decision; [CLASSIFICATION.md](../Docs/CLASSIFICATION.md).

## 2026-10-31 · Model 0's latency baseline leaves out the current window

**Decided:** Model 0 flags a window whose p95 latency is above twice a baseline, or whose 5xx rate is above 5%. The
margin is reported against its stronger baseline, the mean of the three earlier windows of the same run, excluding the
current one.
**Why:** A mean that included the current window worked out to "p95 above four times the mean of the two earlier
windows", a weaker floor that would have flattered the classifier.
**Where:** M5-3 (#23), PR #82's review; [CLASSIFICATION.md](../Docs/CLASSIFICATION.md).

## 2026-11-07 · Live traffic comes only from the runner host

**Decided:** Every live run's traffic is sent from the runner host, driven from a laptop with `drive.sh`, never from
the laptop itself.
**Why:** With laptop traffic, the forest flagged 16 of 33 healthy live minutes. The same kind of NORMAL run from the
runner, which sent all of `v1`'s traffic, flagged 2.3%, `v1`'s own rate. The services measure higher tail latencies
under a laptop's traffic, and validation's healthy windows score just above the cut-off, so a small shift flags many
minutes.
**Where:** PR #96; [DETECTION.md](../Docs/DETECTION.md), "Where live traffic comes from".

## 2026-11-23 · The forest stays as evaluated; each healthy check records its flagged share

**Decided:** The forest's cut-off is never changed to get past a failed healthy check. Each healthy check records the
share of minutes the forest flags; above 10%, the team is told that the classifier is that day's only safeguard.
**Why:** Changing the model after seeing live or test results would undo what M9 evaluated. And one clean check
doesn't predict the next: two checks on the same day flagged 10 of 16 minutes, then 0 of 16, and no incident opened in
either, because the classifier also has to name a fault.
**Where:** PR #114; [DETECTION.md](../Docs/DETECTION.md); [DEMO_RUNBOOK.md](../Docs/DEMO_RUNBOOK.md), "The healthy
check".
