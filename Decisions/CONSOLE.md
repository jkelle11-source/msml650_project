# Decisions: the dashboard read API and the console

What is true now is in [DASHBOARD_CONTRACT.md](../Docs/DASHBOARD_CONTRACT.md) and the console's
[README](../AnomalyPulse/console/README.md).

## 2026-10-30 · A service's status is what the models concluded

**Decided:** A service shows `DEGRADED` when it is in the incident's `affected_services`, `IDLE` with no requests, and
`HEALTHY` otherwise. The read API applies no threshold of its own.
**Why:** The console should show the system's conclusion, with the service's own numbers beside it, rather than a
second, unexplained rule.
**Where:** M7-2 (#27); [DASHBOARD_CONTRACT.md](../Docs/DASHBOARD_CONTRACT.md), "Fields".

## 2026-10-31 · The read API is a stack of its own, with a source switch

**Decided:** `GET /dashboard` is one Lambda behind its own HTTP API, in the `anomalypulse-dashboard` stack. Each source
(mock or live) hands over raw inputs, and one builder applies every rule. Anything but a known source answers 503,
never mock data.
**Why:** The shared stack wasn't deployed while dataset `v1` was generated ([DATASET.md](DATASET.md)). Going live
became a setting, not a rewrite, and a misconfigured API can never show mock data as if it were live.
**Where:** M7-2 (#27), PR #84; [DASHBOARD_CONTRACT.md](../Docs/DASHBOARD_CONTRACT.md), "Where each value comes from".

## 2026-10-31 · `NO_DATA` beats everything after 3 minutes

**Decided:** When the latest window is more than 3 minutes old, the reply's status is `NO_DATA` and every number is
`null`.
**Why:** A stopped pipeline must never read as healthy, and a stale window's numbers must never be shown as current.
**Later:** Extended to minutes when telemetry is late ([LIVE_PATH.md](LIVE_PATH.md), 2026-11-05).
**Where:** M7-2 (#27), PR #84; [DASHBOARD_CONTRACT.md](../Docs/DASHBOARD_CONTRACT.md).

## 2026-10-31 · System numbers count Product, Cart and Order, and the system p95 comes from the requests

**Decided:** The system's request count, error rate and p95 cover Product, Cart and Order, not Payment, and the
system p95 is computed from the request records, not from the services' p95s.
**Why:** Payment is reached only through Order, so counting it would count each checkout twice. Percentiles don't
combine.
**Where:** M7-2 (#27), PR #84; [DASHBOARD_CONTRACT.md](../Docs/DASHBOARD_CONTRACT.md), "`health`".

## 2026-10-31 · Prediction, diagnosis and ground truth never borrow from each other

**Decided:** `prediction` and `diagnosis` hold only what the models and Bedrock produced, and nothing from
`ground_truth` fills them. Each fault's `active_now` uses the labeling policy's 30-second threshold.
**Why:** Showing the model's answer beside the injected truth, unaided, is the point of the console. With the same
threshold as the labels, a cascade's early minutes can show the model right about the first fault.
**Where:** M7-2 (#27), PR #84; [DASHBOARD_CONTRACT.md](../Docs/DASHBOARD_CONTRACT.md).

## 2026-10-31 · The console is static files, served from the presenting laptop

**Decided:** Agreed with Linu on #27: plain HTML, CSS and JavaScript modules, with no framework and no build step,
served from the presenting laptop at `http://127.0.0.1:4173`, not hosted in AWS. It polls every 15 s and keeps the
last good reply when a poll fails.
**Why:** Nothing to install, build or host. The console lives apart from the read API's code, because that folder is
packaged whole into the API's Lambda.
**Where:** M7-1 (#26), PR #85; [console README](../AnomalyPulse/console/README.md).

## 2026-11-02 · Five pages, laid out for the projector

**Decided:** The console splits §14's single screen into five pages (Overview, Incident, AI diagnosis, Ground truth,
Timeline), stepped through with ← and →. On a 1280×720 screen the Overview fits without scrolling, no text is under
13px, each colour means one thing, and every colour is a contrast-checked token, with a light theme for bright rooms.
**Why:** A presenter tells the story one step at a time, from the back of a room, on a projector whose blacks are
grey. Jake signed off the layout against §14.
**Where:** M7-1 (#26), PR #85; [console README](../AnomalyPulse/console/README.md).

## 2026-11-11 · The live source reads only open incidents; errors name no AWS details

**Decided:** The live source passes only an `OPEN` incident record, through `to_incident`, to the builder, and CORS
allows only the console's two addresses. From the review: a failed live read's 503 carries the error's type and AWS
error code, never its message, and the pending panel says "no diagnosis is ready to show yet".
**Why:** The builder shows any incident it is given as active, and `to_incident` is what holds back a diagnosis that
mustn't be shown. An AWS error message names the role's ARN and the account ID, on a public API whose reason the
console shows on screen. "Waiting for Bedrock" wasn't true once a retry had come back held too.
**Where:** M8-5 (#32), PR #104 and its review; [DASHBOARD_CONTRACT.md](../Docs/DASHBOARD_CONTRACT.md), "The call".
