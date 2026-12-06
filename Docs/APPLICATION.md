# The monitored application

AnomalyPulse watches a deliberately small serverless shop: four services behind one REST API, backed by DynamoDB,
all in one SAM stack, `anomalypulse-shared` ([`AnomalyPulse/infra/shared/template.yaml`](../AnomalyPulse/infra/shared/template.yaml)),
in us-east-2. The shop exists to produce realistic telemetry and to fail on purpose. Its telemetry is described in
[TELEMETRY_CONTRACT.md](TELEMETRY_CONTRACT.md), deploying it in [OPERATIONS.md](OPERATIONS.md), and the decisions
behind it in [Decisions/SHOP_AND_TELEMETRY.md](../Decisions/SHOP_AND_TELEMETRY.md).

## Services and routes

| Service | Routes | Function | What it does |
|---|---|---|---|
| Product | `GET /products`, `GET /products/{id}` | `anomalypulse-product` | Reads Products: `GET /products` scans the table, `GET /products/{id}` reads one item |
| Cart | `POST /cart`, `GET /cart/{user}`, `DELETE /cart/{user}/{item}` | `anomalypulse-cart` | Reads and writes Carts |
| Order | `POST /orders`, `GET /orders/{id}` | `anomalypulse-order` | Writes Orders, and calls Payment synchronously on every `POST /orders` |
| Payment | `POST /payments` | `anomalypulse-payment` | Stands in for a payment processor; it has no table, and exists so faults can be injected into it |

Any other path answers `501 Not Implemented` (`anomalypulse-stub-501`, on `/{proxy+}`). The API is API Gateway REST,
stage `dev`; its URL is published at `/anomalypulse/api/base-url`. Each service's code is
`AnomalyPulse/services/<service>/handler.py`, with its tests beside it.

Every endpoint answers with the same envelope, and errors are structured, never stack traces:

```json
{ "data": <payload>, "error": null }
{ "data": null, "error": { "code": "<ERROR_CODE>", "message": "<readable message>" } }
```

The dashboard read API is the one exception: it returns the dashboard object itself
([DASHBOARD_CONTRACT.md](DASHBOARD_CONTRACT.md)).

## Tables

Only the key attributes are fixed; everything else is schemaless.

| Table | Key | Capacity | Used by |
|---|---|---|---|
| `anomalypulse-products-v2` | `id` | Provisioned, 200 RCU / 5 WCU | Product. Provisioned so the DB-throttling injector can produce real throttling ([DB_THROTTLING_INJECTOR.md](DB_THROTTLING_INJECTOR.md)); a `GET /products` scan costs 0.5 RCU |
| `anomalypulse-carts` | `user_id` + `item_id` | On-demand | Cart: one Query per cart, one delete per item |
| `anomalypulse-orders` | `order_id` | On-demand | Order |
| `anomalypulse-experiments` | `pk` | On-demand | The simulator's experiment lock (`pk = "LOCK"`) |
| `anomalypulse-fault-config` | `service` + `fault_id` | On-demand, TTL on `expires_at` | The simulator's fault control plane; each service reads its own partition ([SIMULATOR_INTERFACE.md](SIMULATOR_INTERFACE.md)) |
| `anomalypulse-incidents` | `pk` + `sk` | On-demand | The live path's health item and incident records ([INCIDENT_STORE.md](INCIDENT_STORE.md)); it belongs to the `anomalypulse-pipeline` stack and is kept if that stack is deleted |

## Functions

- **Every function** runs Python 3.13 on arm64 at **1,769 MB**, one full vCPU, with the `anomalypulse-telemetry`
  layer attached. The four services time out at **10 s**.
- **The Lambda runtime is pinned** to one version (`UpdateRuntimeOn: Manual` with a `RuntimeVersionArn`), so Python
  and the bundled boto3 change only when that ARN does. The telemetry layer builds the same bytes every time, so a
  deploy that doesn't change it doesn't update every function.
- **Product, Cart and Order retry DynamoDB calls in the SDK:** legacy mode, 7 attempts in all, up to 3.15 s of
  waiting. Throttling therefore shows as tail latency, and as a 500 only when the retries run out.
- **Order calls Payment** with a Lambda invoke: 2 s connect timeout, 6 s read timeout, no retries. A failed or
  timed-out call is answered with a 502 and recorded with `dependency_error: true`.
- **The account allows 1,000 concurrent Lambda executions**, shared by every function. A throttled invocation never
  reaches its handler, so it leaves no telemetry record.

The stack has two more functions, the telemetry shipper (`anomalypulse-telemetry-shipper`) and the CloudWatch
metrics extractor (`anomalypulse-metrics-extractor`), both in [TELEMETRY_CONTRACT.md](TELEMETRY_CONTRACT.md).

Memory, capacity, retries and the runtime are what dataset `v1` was generated on. Changing any of them moves every
latency, duration or read-cost feature, so live traffic afterwards is no longer what the models learned from.

## Roles

Each function has its own role, allowing only what its code calls:

| Role | Allows |
|---|---|
| Product | Reading Products (`GetItem`, `Query`, `Scan`, `BatchGetItem`) |
| Cart | Reading and writing Carts |
| Order | Reading and writing Orders; invoking `anomalypulse-payment` |
| Payment | Nothing beyond its own logs |
| Shipper | Writing under `raw/` and `errors/` in the telemetry bucket |
| Metrics extractor | Reading CloudWatch metrics; writing under `metrics/` |
| Simulator (`anomalypulse-simulator`) | The experiment lock, the fault-config table, SSM reads under `/anomalypulse/`, and the bucket prefixes the simulator and batch runner use. Assumed by the runner host and the `sim` profile, never by a Lambda |

Each service role can also `Query` the fault-config table, to read the faults aimed at it. The services, the
shipper and the metrics extractor write logs only to their own log groups. The stacks built on top of this one document their own roles: the pipeline
([PIPELINE.md](PIPELINE.md), "IAM at each hop"), the Diagnosis Lambda ([ML_INFERENCE.md](ML_INFERENCE.md)), the
incident store ([INCIDENT_STORE.md](INCIDENT_STORE.md)) and the dashboard
([DASHBOARD_CONTRACT.md](DASHBOARD_CONTRACT.md)).

## Published parameters

Tools and the other stacks look values up in SSM Parameter Store instead of hardcoding anything a redeploy can change.
List them with `aws ssm get-parameters-by-path --path /anomalypulse --recursive --query "Parameters[].Name"`.

| Parameter | Value | Published by |
|---|---|---|
| `/anomalypulse/api/base-url`, `/anomalypulse/api/rest-api-id` | The API's invoke URL and id | `anomalypulse-shared` |
| `/anomalypulse/telemetry/bucket/name` | The telemetry bucket | `anomalypulse-shared` |
| `/anomalypulse/tables/<name>/name` | The `products`, `carts`, `orders`, `experiments` and `fault-config` table names | `anomalypulse-shared` |
| `/anomalypulse/simulator/role-arn` | The simulator role, the `sim` profile's `role_arn` | `anomalypulse-shared` |
| `/anomalypulse/tables/incidents/name` | The Incidents table | `anomalypulse-pipeline` |
| `/anomalypulse/ml/...` | The model bucket, the training roles and image, and the promoted models' pointers | `anomalypulse-ml`, `python -m ml.launch promote` |
| `/anomalypulse/genai/explain-function` | The explanation Lambda | `anomalypulse-genai` |
| `/anomalypulse/dashboard/url` | The dashboard read API | `anomalypulse-dashboard` |

## Stack facts the runbooks use

The runbooks Bedrock is given ([DIAGNOSIS_CONTRACT.md](DIAGNOSIS_CONTRACT.md), "Runbooks") may state only true facts
about this stack, because the self-check accepts their numbers in every recommended action. These are those facts,
verified against the template and the handlers on 2026-11-02 and again on 2026-12-05. `genai/test_runbooks.py` pins
the numbers.

| Fact | Where it is set |
|---|---|
| The four service functions: Python 3.13 on arm64, 1,769 MB (one full vCPU), 10 s timeout | Template, `Globals` and each function |
| 1,000 concurrent Lambda executions for the account, shared by every function; a throttled invocation shows in `lambda_throttle_count` and never reaches the handler | Account quota; [FEATURE_MATRIX.md](FEATURE_MATRIX.md) |
| Products (`anomalypulse-products-v2`) is provisioned at 200 RCU / 5 WCU; `GET /products` scans it, so its reads grow with traffic; `GET /products/{id}` is one `get_item`. DynamoDB saves up to 5 minutes of unused capacity as burst | Template; `services/product/handler.py` |
| Carts and Orders are on-demand: there is no provisioned capacity to raise | Template |
| Payment has no table | Template |
| Product, Cart and Order retry DynamoDB calls in the SDK, legacy mode, 7 attempts in all; the retries are inside `db_latency_ms`, so throttling shows as tail latency, and as 5xx only when they run out | `services/*/handler.py` |
| Order calls Payment synchronously on every `POST /orders`: 2 s connect timeout, 6 s read timeout, no retries; a failed or timed-out call is a 5xx counted in `dependency_error_count`, and its time is in `dependency_latency_ms` | `services/order/handler.py` |
| `lambda_duration_ms` is the handler body's CPU time, not wall-clock time: a slow dependency raises `latency_ms` but not `lambda_duration_ms`; a slow handler raises both | [FEATURE_MATRIX.md](FEATURE_MATRIX.md); `services/order/handler.py` |
| API Gateway REST, stage `dev`, fronts all four services | Template; `/anomalypulse/api/base-url` |
