# Telemetry contract

What every request's telemetry record holds, how it reaches S3, and the CloudWatch metrics collected beside it.
Record schema version 1.0. Why it is built this way: [Decisions/SHOP_AND_TELEMETRY.md](../Decisions/SHOP_AND_TELEMETRY.md).

## Canonical sources (don't copy field lists by hand)

| Artifact | Path | Role |
|---|---|---|
| **Record schema** (enforced) | `AnomalyPulse/layers/telemetry/python/telemetry_schema.json` | Validates every emitted line. `additionalProperties: false`. |
| **Validator** | `AnomalyPulse/layers/telemetry/python/schema_validator.py` | `validate(record) -> (ok, errors)`; `validate_or_raise(record)`. |
| **Field catalog** (all tiers) | `AnomalyPulse/infra/shared/field_catalog.json` | Registry of every field incl. Tier-2. The only home for Tier-2 definitions. |

The schema and the validator ship in the **`anomalypulse-telemetry` Lambda layer**, attached to every function.

## Emitting a record

1. A handler `print()`s **one JSON object per request** to stdout. The shipper collects it from CloudWatch Logs,
   off the request path; no handler writes to S3.
2. **Every record has all 14 fields.** A field that doesn't apply to the service is `null`, never omitted. The schema
   rejects unknown fields, so a stray or misspelled field gets the whole record rejected.
3. **`timestamp`** is UTC with millisecond precision, ending in `Z` (`2026-09-30T22:12:42.081Z`), enforced by the
   regex `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$`.
4. **`request_id`** is passed on to any downstream call (Order passes its own to Payment), so one request can be
   followed across services by correlation. That is what lets the system describe the observed order of symptoms
   without distributed tracing.

## Fields & tiers

**Correlation** — identity & timing. Emitted by every service. Used for window aggregation and
ordering **only — never a model feature.**

| Field | Type | Notes |
|---|---|---|
| `timestamp` | string | ms-precision UTC, `...Z` |
| `request_id` | string | propagated across service hops |
| `service` | string | `product-service` \| `cart-service` \| `order-service` \| `payment-service` |
| `endpoint` | string | e.g. `/products` |
| `http_method` | string | `GET` \| `POST` \| `DELETE` |

**Tier-1 observable** — what a real monitor could see without knowing the cause. **May become
ML features.** Emit on every event; `null` when not applicable.

| Field | Type | Notes |
|---|---|---|
| `status_code` | integer | 100–599 |
| `latency_ms` | number | end-to-end wall-clock as seen by the handler |
| `lambda_duration_ms` | number | compute time of the Lambda body itself |
| `cold_start` | boolean | true if this invocation paid a cold-start penalty |
| `db_latency_ms` | number \| null | DynamoDB call time; `null` for services with no DB call (Payment) |
| `db_consumed_capacity` | number \| null | consumed capacity units; `null` when no DB call |
| `dependency` | string \| null | downstream service called; `null` when none (Product, Cart, Payment) |
| `dependency_latency_ms` | number \| null | measured call time to the dependency; `null` when none |
| `dependency_error` | boolean \| null | true if the dependency call failed or timed out |

**Tier-2 ground-truth / diagnostic** — encodes or reveals the injected cause. **NEVER emitted on
the request path.** Used only for labeling and evaluation. The feature matrix's guard
([FEATURE_MATRIX.md](FEATURE_MATRIX.md)) fails the build if any Tier-2 name reaches it.

| Field | Type | Notes |
|---|---|---|
| `error_type` | string | encodes the cause (e.g. `DynamoDBThrottle`) — diagnostic only |
| `db_throttled` | boolean | **distinct** from the observable CloudWatch `ThrottledRequests` **count** (a legitimate Tier-1 aggregate) |
| `incident_type` | string | the classification label (`NORMAL`, `TRAFFIC_SPIKE`, `DATABASE_THROTTLING`, `LAMBDA_DEGRADATION`, `DEPENDENCY_FAILURE`, `CASCADING_FAILURE`) |
| `severity` | string | `LOW` \| `MEDIUM` \| `HIGH` |
| `fault_injection_params` | object | exact simulator knobs for the experiment |

> **The one rule that matters most:** a Tier-2 field in an emitted record is a data leak. The
> record schema has no Tier-2 fields and rejects unknowns, so the leak is caught at emit time —
> keep it that way. In particular, never synthesize a `db_throttled` boolean into telemetry;
> the observable signal is the CloudWatch `ThrottledRequests` **count**, collected separately.

## Where it lands (S3)

The telemetry bucket, `anomalypulse-telemetry-<account>-<region>` (published at `/anomalypulse/telemetry/bucket/name`):

```text
raw/service=<svc>/dt=<YYYY-MM-DD>/part-<request_id>.json      request records, NDJSON, one object per shipper batch
errors/service=<svc>/dt=<YYYY-MM-DD>/part-<request_id>.json   lines the shipper could not parse
metrics/service=<svc>/dt=<YYYY-MM-DD>/metrics-<time>.json     the metrics extractor's snapshots (below)
experiments/<experiment_id>/manifest.json                     each simulator run's manifest, its ground truth
datasets/<name>/tier1/…, datasets/<name>/tier2/…              dataset v1 and the validation datasets (DATASET.md)
pipeline/…                                                    the live pipeline's records, health and windows (PIPELINE.md)
```

- **`raw/` and `metrics/` expire after 90 days**; nothing else does. The dataset export copies each run's records and
  snapshots into `datasets/`, which is what keeps them.
- `service=…/dt=…` are Hive-style key segments, so a reader can select a service and a date by prefix.
- **A record can land more than once.** CloudWatch Logs delivers to the shipper at least once, and a redelivered batch
  is written again: one validation run landed 43 records twice, byte for byte. Readers deduplicate by
  `(service, request_id)`.
- **Records carry no `experiment_id`.** A run's telemetry is everything in its time range
  ([SIMULATOR_INTERFACE.md](SIMULATOR_INTERFACE.md), "Reading a manifest").

## Pipeline (how a record gets from `print()` to S3)

```text
service Lambda  print(json)
      │
      ▼
CloudWatch Logs  /aws/lambda/anomalypulse-<svc>
      │   SubscriptionFilter  { $.request_id = "*" }   ← forwards only telemetry lines,
      ▼                                                   not START/END/REPORT noise
shipper Lambda  (anomalypulse-telemetry-shipper)
      │   gunzip + unwrap → parse each line → good ⇒ raw/, unparseable ⇒ errors/
      ▼
S3  raw/service=<svc>/dt=<date>/…
```

The live pipeline reads the same log groups through a second subscription filter ([PIPELINE.md](PIPELINE.md)). The
shipper and the `raw/` layout don't change for it.

## CloudWatch metrics

Some signals never reach a handler's log line: a DynamoDB read throttled inside the SDK's retries, or a Lambda
invocation rejected before the handler runs. The metrics extractor (`anomalypulse-metrics-extractor`,
`AnomalyPulse/infra/shared/metrics_extractor/`) collects them from CloudWatch. Once a minute, at about :29, it reads
the minute that ended 2 minutes earlier (`METRICS_LAG_MINUTES`), so CloudWatch has finished publishing it, and writes
one snapshot per service under `metrics/`:

- **for each table** (Product, Cart, Order): consumed read and write capacity, `ThrottledRequests` summed over every
  operation, and read and write throttle events;
- **for each function** (all four services): mean duration, throttles, cold starts and mean init duration.

A snapshot stamped `T` covers the minute `[T − 1 min, T)`. Its throttle counts are Tier-1, what a monitor sees,
unlike the Tier-2 `db_throttled` flag. The feature matrix takes 19 of these values: the tables' five counts and each
function's throttles ([FEATURE_MATRIX.md](FEATURE_MATRIX.md)).
