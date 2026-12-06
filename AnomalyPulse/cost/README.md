# Cost: measured, and the estimate made before the test set

Two pieces of work on what AnomalyPulse costs on AWS:

- **Measured** (the results): `collect_m9.py` gathers the test set's usage, bill and operational metrics from AWS,
  read-only, into `inputs/m9/`; `measured.py` turns them into `results/` without AWS. What they found is in
  [Docs/COST_AND_PERFORMANCE.md](../../Docs/COST_AND_PERFORMANCE.md): the test set cost $103.97 at list price, $0.28 a
  run.
- **Estimated** (before the test set, 2026-11-12): `estimate.py` priced the rest of the plan run by run from October's
  measured usage, from the inputs `collect.py` wrote to `inputs/`. It expected about $127 for November with tax (range
  $106–$173). Its expected case had $30.25 of API Gateway for 390 runs; the 371 test-set runs measured $29.09.

```bash
cd AnomalyPulse
python3 -m cost.measured                    # the measured results, from cost/inputs/m9/ (no AWS)
python3 -m cost.estimate                    # the estimate's breakdown, from cost/inputs/ (no AWS)
python3 -m pytest cost -q                   # the estimate's tests and the measured results' (no AWS)
python3 -m cost.collect_m9 --profile dev    # collect the measured inputs again (read-only, about $0.12)
```

## How the estimate is built

The expected case had 390 runs on the runner for the test set (350 test, 20 stress, 16 validation, 4 reruns), 326
incidents and 594 Bedrock calls.

1. **Usage per run, measured.** Every October run's API requests, each service Lambda's GB-seconds and
   invocations, and its log bytes, from CloudWatch's 5-minute metrics over that run's own window
   (`inputs/attempts.jsonl`), averaged by kind and band over v1's 700 accepted runs (`inputs/kinds.json`). It
   reproduces October's bill: 14.01M API requests by CloudWatch against 14.07M billed, the requests inside run
   windows within 0.3% of the workloads' own `sent` counts, and 2.95M service GB-seconds against 3.0M billed.
2. **The test set, run by run** (`test_set`, from `simulator/integrity.py`): 60 normal runs, 60 spikes, 60 DB
   throttling, 45 Lambda degradation, 45 payment failures, 30 cascades, 30 confounders and 20 varied-duration
   runs, plus the 20-run stress slice and a validation dataset of the new kinds first (M9-1).
   - **Bands:** each fault type's usage is fitted on its two training bands, then evaluated at the test and
     stress bands' midpoints (intensity is drawn uniformly inside a band).
   - **Endpoint mix:** the test mix (40/25/15/10/10) changes each function's share of invocations. Payment, which
     only POST /orders reaches, doubles, and so does a payment failure's cost.
   - **The rest:** a 2- or 12-minute fault scales the fault's usage by its length; a confounder is the sum of its
     two faults; a cascade scales its measured template by its stages' test/train ratios.
3. **Priced at the bill's own lines** (`check_prices` compares them). November's free allowances (400k Lambda
   GB-seconds, 1M Lambda requests, 5 GB of logs, 1M SQS and 1M CloudWatch API requests) are subtracted once, net
   of what November has used so far and the idle days left. The pipeline's per-run cost (forwarder, aggregator,
   Diagnosis and incident Lambdas, S3, SQS, EventBridge) and Bedrock's ($0.029 a call) come from Nov 11's live
   batch, net of an idle day.
4. **Low, expected, high** (`SCENARIOS`) vary what isn't known yet:
   - the size of M9-5's runbook comparison: 30 incidents up to all 315, the largest swing;
   - Bedrock calls per incident (live so far: 1.43 for a single fault, 2.5 for a cascade) and per call;
   - the test mix's effect on Product's cost (between all of it in GET /products scans and none);
   - ±15% on usage for the bands no run has used yet;
   - validation runs, reruns, M10 sessions and the runner's idle tails.

**Checked:** the model predicts Nov 11's seven live runs, which it wasn't fitted on, at 0.96× their API requests
and 1.00× their GB-seconds. The tests fail on each of eight deliberate errors (a fit's slope, the mix factors,
scaling training-band cascades, a negative free allowance, the varied-duration split, the API price, incidents on
normal runs).

## What it leaves out

- Regenerating the test set if a batch has to be thrown away (about $70 a time).
- Experiments outside the plan (the 15-second-window stretch, retraining) and ad hoc use. This month that's $0.13
  of Claude Opus 4.6 and an hour each of a NAT gateway and a t3.micro.
- Tax beyond November's effective rate so far.

## The estimate's inputs (`inputs/`)

| File | What | From |
|---|---|---|
| `attempts.jsonl` | Each registry attempt's spec, requests sent, run window and the usage inside it | S3 registry + CloudWatch, Oct 15–26 |
| `kinds.json` | Mean usage per kind and band, v1's accepted runs | `attempts.jsonl` |
| `ce.json` | Usage cost and quantity by service and usage type: October, November so far, Nov 11, Nov 12 | Cost Explorer |
| `record_types.json` | November so far by record type (Usage, Tax) | Cost Explorer |
| `lambda.json` | Each Lambda's memory, and its invocations and GB-seconds on Nov 11 and Nov 12 | Lambda + CloudWatch |

CloudWatch keeps 5-minute points for 63 days, so October's attribution can't be collected again after about
2026-12-17; `attempts.jsonl` keeps it.
