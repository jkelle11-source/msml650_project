# Decisions: the evaluation

How the test set was scored and reported. What it found is in [TEST_SET_RESULTS.md](../Docs/TEST_SET_RESULTS.md),
[BASELINE_AND_INTEGRITY.md](../Docs/BASELINE_AND_INTEGRITY.md), [GENAI_EVALUATION.md](../Docs/GENAI_EVALUATION.md),
[COST_AND_PERFORMANCE.md](../Docs/COST_AND_PERFORMANCE.md) and [LATENCY_AND_FIGURES.md](../Docs/LATENCY_AND_FIGURES.md).
How the test set itself was built and kept unseen is in [DATASET.md](DATASET.md).

## 2026-11-18 · The headline leaves out confounders; intervals come from whole runs

**Decided:** The headline metrics cover the 320 test runs without confounders, with all 350 beside them; the stress
slice is a section of its own. Every interval is a 95% bootstrap interval over whole runs.
**Why:** A confounder's overlap has no clean single label, so it is scored as its own probe ([DATASET.md](DATASET.md),
2026-10-17). More extreme incidents are easier to detect, so folding the stress slice in would flatter the result, and
its traffic mix differs from the test set's too. The windows of one run are not independent.
**Where:** M9-2 (#34), PR #111; [TEST_SET_RESULTS.md](../Docs/TEST_SET_RESULTS.md).

## 2026-11-18 · Nothing changes after the test set is scored

**Decided:** No model, cut-off or feature was changed after the test set was scored, and the one result that picked a
cut-off from test windows (recall at 1% of healthy windows flagged) was removed.
**Why:** A choice made on test numbers would turn the test set into a second validation set. Any new cut-off or model
now needs fresh data and a new held-out set.
**Where:** M9-2 (#34), PR #111; [TEST_SET_RESULTS.md](../Docs/TEST_SET_RESULTS.md).

## 2026-11-24 · Model 0 beside every model, with paired margins and healthy false alarms

**Decided:** The threshold baseline is scored on the same runs and windows as every model, and each margin over it is
paired over runs, with its own interval. False alarms on healthy windows are reported beside recall. The margin over
the baseline (multivariate learning) and the train/test gap (overfitting) are reported as two separate signals.
**Why:** The plan's floor (§8) means something only on the same data. A paired margin is tighter and more honest than
the gap between two bars' intervals. An operator sees the healthy-window false alarms, and those are where the
classifier pays for its recall.
**Where:** M9-3 (#35), PR #116; [BASELINE_AND_INTEGRITY.md](../Docs/BASELINE_AND_INTEGRITY.md).

## 2026-11-19 · Bedrock is scored on fidelity, not on naming the root cause

**Decided:** The GenAI headline is evidence fidelity (the share of claims the input supports), with hallucination and
completeness beside it, scored over every stored test-set diagnosis with today's self-check. Actionability is rated by
people, blind. Root-cause correctness is not the headline.
**Why:** Bedrock is handed the classifier's type, so a root cause "matching the incident" restates the classifier: 26
of the 29 throttling diagnoses whose input had no database metric still named throttling, and all 29 would count as
correct. The console didn't show every stored diagnosis, so the stored ones are what is scored, with one rule set.
**Where:** M9-5 (#37), PR #112; [GENAI_EVALUATION.md](../Docs/GENAI_EVALUATION.md).

## 2026-11-23 · Costs at list price, measured from the bill

**Decided:** Every cost is at list price, with the always-free allowances shown as one separate line, from CloudWatch's
usage and the bill by day, checked against each other.
**Why:** The free allowances belong to the account, not to the architecture, and some ran out partway through the
test set's batches. Measured usage matched the bill's quantities (API requests within 0.001%).
**Where:** M9-4 (#36), PR #117; [COST_AND_PERFORMANCE.md](../Docs/COST_AND_PERFORMANCE.md).

## 2026-11-25 · Latency matched by time, reported with runbooks off, and no 15-second windows

**Decided:** Incidents are matched to runs by the run that holds their first minute, not by the stored
`experiment_id`. Latency is reported for the test set's runs only, all with runbooks off. The 15-second-window stretch
experiment was not run.
**Why:** The store reads `experiment_id` about 4 minutes after an incident's first minute, so 4 of the test set's
incidents carry the next run's id. Every test-set run predates the runbooks deploy, so later diagnosis timings are
kept apart. Shorter windows would need a new window builder, retrained models and new live runs, and would shave only
the 52 s window step, not the 169 s wait for CloudWatch.
**Where:** M9-6 (#38), PR #118; [LATENCY_AND_FIGURES.md](../Docs/LATENCY_AND_FIGURES.md); what could shorten the wait is
in [FUTURE_WORK.md](../Docs/FUTURE_WORK.md).

## 2026-11-25 · Figures drawn from the result files by one script

**Decided:** Every report figure is drawn by `report/make_figures.py` from the result files, with matplotlib pinned,
and tests check each figure against the data.
**Why:** No number in a figure is typed by hand, and a rerun writes the same bytes.
**Where:** M9-6 (#38), PR #118; [LATENCY_AND_FIGURES.md](../Docs/LATENCY_AND_FIGURES.md), "How to reproduce".
