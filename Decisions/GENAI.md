# Decisions: the Bedrock diagnosis

Bedrock's diagnosis, its self-check and the runbooks. What is true now is in
[DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md) and [GENAI_EVALUATION.md](../Docs/GENAI_EVALUATION.md); when the
incident store calls Bedrock is in [LIVE_PATH.md](LIVE_PATH.md).

## 2026-11-01 · Claude Sonnet 4.6, adaptive thinking at medium effort

**Decided:** The diagnosis comes from Claude Sonnet 4.6 on Bedrock (a global cross-region inference profile), with
adaptive thinking at effort `medium`, through Anthropic's Python SDK 1.x.
**Why:** The account can call Opus 4.6 and Sonnet 4.6; Claude 4.7 and later are enabled but have a Bedrock quota of
0 tokens per minute. On the five samples with the first prompt, Opus 4.6 had 7 real self-check findings and Sonnet
4.6 had 3, at about the same cost per diagnosis. SDK 2.x sends an API version Bedrock accepts only for Claude 4.7 and
later.
**Where:** M6-1 (#24), PR #86; [DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md), "Running it".

## 2026-11-02 · The answer is held to a schema built for each request

**Decided:** Bedrock answers through structured outputs, with a schema built per request in which each evidence
bullet can cite only that input's metrics.
**Why:** No bullet can then cite a metric the input lacks, and each bullet's numbers can be checked against the
metrics it cites.
**Where:** M6-1 (#24), PR #86; [DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md), "Output".

## 2026-11-02 · Severity from a fixed rubric, and the diagnosis reports the rubric's

**Decided:** Severity follows a fixed rubric stated in the prompt and recomputed by the self-check. From 2026-11-08 the
diagnosis carries the rubric's severity, not Bedrock's; Bedrock's own is still checked, and a mismatch is a
self-check finding.
**Why:** On the first live traffic spike Sonnet said `MEDIUM` where the rubric gives `LOW` (traffic about 8×, no
errors, no rise in latency), so the console would have shown a severity the rubric contradicts. Keeping Bedrock's own
as a finding lets the evaluation count how often it disagrees.
**Later:** Bedrock disagreed with the rubric on 35 of the 296 test-set diagnoses; none reached the console.
**Where:** M6-1 (#24), PRs #86 and #99; [DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md).

## 2026-11-02 · A cascade's faults are named as concurrent, never as causes of each other

**Decided:** A cascade's root cause names the faults the evidence shows as concurrent, links none of them causally,
and orders them only by the observed sequence.
**Why:** The simulator injects each fault on its own, and the demo narrates a cascade as an observed sequence. The
first prompt let Sonnet write that "the increased order volume put payment-service under load, ... which in turn
produced a flood of dependency errors": no metric shows Payment's load, and the payment fault was injected.
**Where:** M6-1's review; [DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md), "The wording rules".

## 2026-11-02 · Affected services come from the windows, by a fixed rule

**Decided:** `affected_services` is decided from the feature windows by a fixed rule (`genai/affected.py`), not by
Bedrock or the manifest. The same list is the dashboard's.
**Why:** The classifier answers with a label and probabilities only. Calibrated on `v1`'s training and validation
runs, the rule lists no service in any of 980 NORMAL minutes and lists the faulted service in every throttling,
dependency-failure, Lambda-degradation and cascade minute.
**Later:** Extended on 2026-12-05 for database throttling (below).
**Where:** M6-1's review; [DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md), "`affected_services`".

## 2026-11-02 · Each number is held to the precision it is written in

**Decided:** The self-check holds every number in a bullet to the metrics that bullet cites, and every number to the
precision it is written in ("2950" must be 2945–2955).
**Why:** With the first version's flat 6% tolerance and no per-bullet check, a number picked at random passed 7–56% of
the time on the samples; now 2–4.5% in a summary and under 3% in a bullet.
**Where:** M6-1's review; [DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md), "The wording rules".

## 2026-11-02 · Runbooks picked by type, not a Bedrock Knowledge Base

**Decided:** Jake's scope for the RAG stretch goal: five runbooks, one per incident type, picked by the classified
type, feeding `recommended_actions` only, behind a switch that is off by default. No Bedrock Knowledge Base. What is
measured is actionability with and without runbooks, blind.
**Why:** With five types the pick is a lookup, so a vector store would add a service and a standing cost without
changing which runbook is chosen. A runbook is wrong exactly when the classification is, so "retrieval quality" would
only restate the classifier's accuracy.
**Where:** M6-2 (#25), PR #89; [DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md), "Runbooks".

## 2026-11-06 · A hedged number may be cut off instead of rounded

**Decided:** After a hedge or a bound ("roughly 15x", "more than 15x"), a number gets one written unit on the side the
word gives. "Followed at roughly the same scale" orders nothing.
**Why:** These were the only false positives among the self-check's findings on 24 distinct answers; the change
cleared four findings and added none. The cost: a wrong number behind "roughly" passes about twice as often (4–9.5%).
**Where:** PR #92; [DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md), "The wording rules".

## 2026-11-08 · A flagged answer can be revised

**Decided:** The explanation Lambda's event may carry `revise`: an earlier answer to the same input and its self-check
findings, which go to Bedrock as the next two turns of the conversation.
**Why:** Built for the incident store's retry of a flagged diagnosis, one of Josh's two requests for the incident feed
(the other: store each diagnosis's input). On the three saved Opus answers with findings (13 in all), Sonnet 4.6's
revisions had none, in 5 to 10 s each.
**Where:** PR #102; [DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md), "Revising an answer".

## 2026-11-22 · Runbooks on for the demo

**Decided:** `ANOMALYPULSE_RUNBOOKS` is on in the deployed explanation Lambda.
**Why:** On 30 test incidents scored blind by two raters, both preferred the lists made with runbooks on 17 (on 8 more,
one did and the other called a tie), and both preferred the lists without on 1. Actions that are wrong about this
stack (X-Ray, which it doesn't run; capacity on its on-demand tables) fell from 15 lists to 2. One runbook-only fact
reached a claim, in 211.
**Later:** Deployed 2026-11-23 05:49 UTC; a live traffic spike stored the `traffic_spike` runbook with every claim
supported.
**Where:** M9-5 (#37), PRs #112, #113 and #115; [GENAI_EVALUATION.md](../Docs/GENAI_EVALUATION.md).

## 2026-11-26 · boto3 and botocore pinned in the explanation Lambda

**Decided:** `genai/requirements.txt` pins boto3 and botocore at 1.44.9, the versions in the deployed Lambda.
**Why:** The Anthropic SDK accepts any boto3 below 2, so a build takes the newest on build day (1.44.12 by
2026-11-25), and the same commit would build a different package from the one deployed and checked.
**Where:** M10-1 (#39), PR #120.

## 2026-12-05 · A throttled table counts as affected

**Decided:** For a database-throttling incident, a service also counts as affected when its table's consumed read or
write capacity, or its DynamoDB p95, is at least twice its baseline.
**Why:** The incident usually opens on the fault's first partial minute, when the Products table's consumed reads have
jumped about 100× but no throttle count has landed yet. On 2 of the 5 live takes before this (2026-12-01 and 12-05),
nothing crossed the old lines, so Bedrock got only Cart's or Payment's metrics and named throttling with none of its
own. The incident store's re-ask on new evidence, decided the same day, covers the rest ([LIVE_PATH.md](LIVE_PATH.md)).
**Later:** On demo day, 2026-12-07, each of the seven takes' incidents named Product alone.
**Where:** M10-4 (#42), PR #124 (Josh); [DIAGNOSIS_CONTRACT.md](../Docs/DIAGNOSIS_CONTRACT.md), "`affected_services`".
