# Decisions: the shop and its telemetry

The monitored application, its shared stack and its telemetry. What is true now is in
[APPLICATION.md](../Docs/APPLICATION.md) and [TELEMETRY_CONTRACT.md](../Docs/TELEMETRY_CONTRACT.md).

## 2026-09-24 · One shared stack and a fixed interface

**Decided:** The API, every route, the tables, the roles and all four service functions live in one SAM stack,
`anomalypulse-shared`, which only Jake deploys. Each teammate writes their service's handler and merges it by pull
request. Routes, function names (`anomalypulse-<service>`) and the `{data, error}` response envelope are fixed in that
template, and changing one is a team decision.
**Why:** One deploy path and one owner of the interface keep five people's code compatible. The fixed envelope let
Order stub its Payment call before Payment existed.
**Where:** M1-1 (#1), PRs #45 and #47; [APPLICATION.md](../Docs/APPLICATION.md).

## 2026-09-30 · A closed record schema, split into Tier-1 and Tier-2

**Decided:** The field list agreed at M1's kickoff became an enforced JSON Schema. Every field is correlation, Tier-1
(observable: may be a feature) or Tier-2 (ground truth: never a feature). The record schema holds no Tier-2 field and
rejects unknown ones, so a leak is caught where it would be emitted. DB throttling's observable signal is CloudWatch's
`ThrottledRequests` count, never a synthesized `db_throttled` flag.
**Why:** The plan's Feature/Label Boundary (§3): a near-label in the features solves the classifier by construction
and makes its accuracy meaningless. Catching it at emit time is earlier than the feature matrix's own guard.
**Where:** M2-1 (#6), PR #56; [TELEMETRY_CONTRACT.md](../Docs/TELEMETRY_CONTRACT.md).

## 2026-09-30 · Handlers only print; a shipper moves records to S3

**Decided:** A handler prints one JSON line per request. A subscription filter on each service's log group passes the
telemetry lines to a shipper Lambda, which writes them under `raw/service=<svc>/dt=<date>/`. Every record carries a
millisecond UTC timestamp and the upstream `request_id`.
**Why:** S3 writes and their failures stay off the request path, and the `raw/` layout is the durable interface, so
whatever reads it can change without touching a service. Shared ids and timestamps give the order of symptoms across
services without X-Ray, which the plan left as a stretch goal.
**Where:** M2-1 (#6), PRs #56 and #61; [TELEMETRY_CONTRACT.md](../Docs/TELEMETRY_CONTRACT.md).

## 2026-10-04 · CloudWatch metrics collected beside the records

**Decided:** A metrics extractor reads each service's table and function metrics from CloudWatch every minute and
writes them under `metrics/`.
**Why:** A DynamoDB read throttled inside the SDK's retries, or an invocation Lambda rejected, never appears in a
handler's own record.
**Where:** M2-5 (#10), PR #58; [TELEMETRY_CONTRACT.md](../Docs/TELEMETRY_CONTRACT.md), "CloudWatch metrics".

## 2026-10-12 · Order calls Payment once, with a 6 s read timeout

**Decided:** The Payment invoke makes one attempt (`total_max_attempts=1`), with a 2 s connect and 6 s read timeout.
**Why:** The call runs inside Order's own 10 s timeout, which leaves no room for a retry, and a retry would mask the
dependency signal the classifier keys on. A 6 s read timeout turns a hung Payment into a clean 502 with dependency
telemetry instead of a hard 10 s kill with none, and sits above the payment-failure bands (up to 4.5 s).
**Where:** PR #62; [APPLICATION.md](../Docs/APPLICATION.md).

## 2026-10-14 · The account's Lambda concurrency raised from 10 to 1,000

**Decided:** The account limit on concurrent Lambda executions was raised from 10 to 1,000.
**Why:** At 10, a cold 20 rps run lost 110 requests in its first minute and a 3× spike about 0.3% of its window. A
throttled invocation leaves no telemetry record, and a throttled Order-to-Payment call reads like a dependency failure.
**Where:** M3-2's validation; [SIMULATOR_INTERFACE.md](../Docs/SIMULATOR_INTERFACE.md), "Capacity".

## 2026-10-15 · Every function at 1,769 MB, with its table built at module load

**Decided:** Every function runs at 1,769 MB, one full vCPU. Product builds its DynamoDB table while the module loads,
as Cart and Order already did.
**Why:** At the 128 MB default a function measured about 6% of a vCPU: CPU-bound work ran about 16× slower than its
CPU time, a Lambda-degradation fault of +X ms took about 16X of wall time (timing out above ~620 ms), and every request
held its concurrency slot about 3× longer than its telemetry showed. Building the table on the first request made each
new execution environment's first request take about 5.6 s.
**Where:** M3-2's validation, PR #67; [APPLICATION.md](../Docs/APPLICATION.md).

## 2026-10-15 · DynamoDB retries stated: legacy mode, 7 attempts

**Decided:** Product, Cart and Order set their DynamoDB retries explicitly instead of taking the runtime's default.
**Why:** The default tries 10 times, waiting up to 25.5 s in all, past the 10 s timeout, and a request that times out
leaves no telemetry. Seven attempts keep the behaviour M3-3 measured (up to six retries, 3.15 s of waiting) and turn a
longer streak into a 500 that has a record.
**Where:** M3-3 (#13), PR #70; [DB_THROTTLING_INJECTOR.md](../Docs/DB_THROTTLING_INJECTOR.md), "How the application sees it".

## 2026-10-16 · The runtime pinned and the telemetry layer made reproducible

**Decided:** The Lambda runtime is pinned to one version (`UpdateRuntimeOn: Manual` and a `RuntimeVersionArn`). The
layer's requirements are pinned and its build drops bytecode, so it builds the same bytes every time.
**Why:** Until then every `sam build` published a new layer version (an unpinned `jsonschema`, bytecode stamped with
the build time), 17 of them by M4-1. A new layer version updates every function, and an updated function moved to the
newest Python runtime and its bundled boto3, whose retry behaviour is part of what throttling looks like.
**Where:** M4-1 (#16), PR #72; [APPLICATION.md](../Docs/APPLICATION.md).

## 2026-11-17 · The shipper's and the services' grants narrowed

**Decided:** The shipper may be invoked only for the four service log groups, and the shipper, the four services and
the metrics extractor each write logs only to their own log group.
**Why:** M8-1's IAM review found these grants broader than the code needs. They were left until dataset `v1` was
complete, because the shared stack was not deployed while `v1` was generated ([DATASET.md](DATASET.md)).
**Where:** PRs #109 and #110; [PIPELINE.md](../Docs/PIPELINE.md), "IAM at each hop".
