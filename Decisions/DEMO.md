# Decisions: the live demo

The demo environment, its guardrails, the take and the plan for a 15-minute slot. What is true now is in
[DEMO_RUNBOOK.md](../Docs/DEMO_RUNBOOK.md); what the healthy check may not change in the models is in [ML.md](ML.md).

## 2026-11-01 · Traffic starts 6 minutes before the healthy segment

**Decided:** A live run starts its traffic at least 6 minutes before the system is shown as healthy, and allows about
6 minutes after an injected fault ends before calling it healthy again.
**Why:** The detector was fit on windows whose look-back held only healthy minutes, so it flags a minute whose
look-back still holds a fault (for about 3 minutes after it ends) or idle time (the first minutes of traffic). A
minute's full window is also ready only almost 3 minutes after it ends.
**Where:** M8-1 (#28), PR #90, written for M10; [PIPELINE.md](../Docs/PIPELINE.md), "On the minutes only the live path
scores".

## 2026-11-23 · A healthy check before every dry run and the demo

**Decided:** Before each dry run and before the demo, the runner sends a 6-minute warm-up and 15 minutes of healthy
traffic in the default mix. The check passes only if no incident opens; if one does, the demo isn't presented live.
**Why:** The detector's behaviour varies from day to day even in the default mix from the runner: two checks on
2026-11-23 had it flagging 10 of 16 healthy minutes, then 0 of 16. The check tests the rule the console depends on,
the detector and the classifier together. The detector's cut-off stays as evaluated, and each check records its
flagged share ([ML.md](ML.md), 2026-11-23).
**Later:** Ten checks, from 2026-11-23 to demo day, all passed. Three flagged more than 10% of their minutes: 62.5%,
12.5% and 19%.
**Where:** M10-6 (#44), PR #111, and PR #114 for the flagged share; [DEMO_RUNBOOK.md](../Docs/DEMO_RUNBOOK.md),
"The healthy check".

## 2026-11-23 · Demo traffic in the default mix only

**Decided:** No demo run passes `--mix`: every one sends the simulator's default endpoint mix, from the runner host.
**Why:** In the test set's shifted mix the detector flagged every healthy window, and the default mix from the runner
is the closest match to training. Traffic from the runner rather than a laptop was decided earlier ([ML.md](ML.md),
2026-11-07).
**Where:** M10-1 (#39), PR #111; [TEST_SET_RESULTS.md](../Docs/TEST_SET_RESULTS.md).

## 2026-11-25 · The healthy baseline is measured, not tuned to the plan

**Decided:** The demo's healthy view (§15 Part 1) shows the system's own numbers. Nothing is tuned to reach the plan's
example of 0.4% errors and a 170 ms p95.
**Why:** Tuning the shop would change the system the test set evaluated.
**Later:** Measured on 2026-11-26: 0% errors and a p95 of 13.4 ms.
**Where:** M10-1 (#39); [DEMO_RUNBOOK.md](../Docs/DEMO_RUNBOOK.md), "Evidence".

## 2026-11-25 · Redeploy main onto the running stacks

**Decided:** The demo environment is the running system, redeployed from `main` onto its existing stacks and checked
against `main`. Nothing is deleted and recreated.
**Why:** The runner must never be updated: CloudFormation would resolve its AMI again and replace the instance every
experiment ran on. The shared stack owns dataset `v1`'s bucket, and the Incidents table holds M9's records.
**Later:** On 2026-11-26, `main` at `5fac754` redeployed with only `genai` changing (its boto3 pin,
[GENAI.md](GENAI.md)), and every template and parameter matched `main`.
**Where:** M10-1 (#39), PR #120; [OPERATIONS.md](../Docs/OPERATIONS.md), "Deploying".

## 2026-11-25 · No capacity caps; every run is bounded before it starts

**Decided:** No capacity caps are added to the shop. A take's cost is bounded before it starts: fixed run lengths,
one run at a time under the experiment lock, a cascade cut off at 30 minutes, 1 to 5 Bedrock calls per incident with
the incident store at concurrency 1, and the runner's idle stop. A daily cost budget, `anomalypulse-daily` at $5,
was added the next day as a tripwire.
**Why:** A cap would change the system the test set evaluated. Budget alerts come hours after the spend, because AWS
reports costs late, so they catch a forgotten runner or a runaway day, not a take.
**Where:** M10-1 (#39), PR #121; [DEMO_RUNBOOK.md](../Docs/DEMO_RUNBOOK.md), "Cost guardrails".

## 2026-11-26 · The Diagnosis image isn't rebuilt

**Decided:** Redeploys leave the `ml` stack alone.
**Why:** Its image builds on `public.ecr.aws/lambda/python:3.13`, which AWS rebuilt on 2026-11-24, after ours was
pushed (2026-11-06). A rebuild would change the image the test set evaluated.
**Where:** M10-1 (#39), Jake's call during the redeploy; [OPERATIONS.md](../Docs/OPERATIONS.md), "Deploying".

## 2026-11-26 · Stop a take with `drive.sh abort`, never Ctrl-C

**Decided:** A run is stopped only with `bash drive.sh abort <session>`, which interrupts the simulator alone. Ctrl-C
in the run's tmux session is ruled out.
**Why:** Ctrl-C reaches the whole pipeline, the `tee` writing the run's log included. The simulator then fails on its
next message while winding down, before it cancels its faults and releases the lock, and every new run is refused
until 5 minutes after the stopped run's planned end (reproduced on moto). The simulator itself was left as it is.
**Later:** `abort` stopped live takes cleanly on 2026-11-26 and 2026-12-07.
**Where:** M10-1 (#39), PR #121; [DEMO_RUNBOOK.md](../Docs/DEMO_RUNBOOK.md), "Stopping a take early";
`AnomalyPulse/infra/runner/drive.sh`.

## 2026-12-03 · A 15-minute slot: throttling live, the cascade recorded

**Decided:** The slot is 15 minutes for the slides and the demo together, strictly. The live part is one
database-throttling take with an 8-minute fault (`--duration 480 --baseline 360`), started before the slot, so that
the incident is on screen for the second half of it. The cascade is shown from a screen recording of a chained take,
which is also the fallback: if the live incident isn't up in time, the team switches to the recording rather than wait
(T+12 in the runbook). The narration says only what the console shows.
**Why:** A live cascade opens about 28 minutes after its take starts, after the slot would end, and two takes can't run
at once. The recording, made in a dry run, shows the same system. The cascade's retry stage barely adds traffic (7
retries in 38,497 requests on 2026-11-26), so the plan's "retries → more traffic" is left out.
**Later:** The cascade clip was then cut down to a still (2026-12-07).
**Where:** M10-2 (#40): Josh's proposal, agreed by Rachel and Jake; PR #123;
[DEMO_RUNBOOK.md](../Docs/DEMO_RUNBOOK.md), "The take".

## 2026-12-05 · Enter 3 minutes before the slot, at :00–:15

**Decided:** The take's Enter is pressed 3 minutes before the slot starts, when the clock's seconds read :00 to :15.
**Why:** The fault starts 6 minutes after Enter, at the same second, and the injector first spends the table's burst
capacity, about 30 seconds. Pressed at about :20 to :40, the fault's first minute counted without any throttled reads,
and the first diagnosis was weak (2026-12-01 and 12-05); at :45 or later it didn't count, and everything came a minute
later. Three minutes ahead put the healthy tour and the incident tour where the console showed them.
**Later:** On demo day the takes started at :19 to :58 past the minute, and the demo's at 23:08:24 UTC, about two
minutes before the presentation began. With the re-ask and the throttled table counted as affected, both decided the
same day ([LIVE_PATH.md](LIVE_PATH.md), [GENAI.md](GENAI.md)), every take named Product, and those started at :24 to
:43 were asked again once the throttled reads showed. The runbook now accepts any second.
**Where:** M10-6 (#44), PR #126; [DEMO_RUNBOOK.md](../Docs/DEMO_RUNBOOK.md), "When to press Enter".

## 2026-12-07 · A still for the cascade, not the clip

**Decided:** The cascade is shown for about 15 seconds as one two-panel still from the recording: "Cascading failure
detected" on the Overview, and the observed-order note on the AI diagnosis page.
**Why:** With the slides' lengths settled, the live incident tour, the cascade and the last two slides had to share
the last 6½ to 7 minutes of the slot. The spoken line doesn't claim the console names a cascade at once: it first
reads one as a traffic spike.
**Where:** M10-5 (#43) and M10-6 (#44): Linu's call, in a comment on #44.
