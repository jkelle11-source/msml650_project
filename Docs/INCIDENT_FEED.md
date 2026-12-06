# The incident feed

**Code:** `AnomalyPulse/incidents/record.py` (`to_incident`), `AnomalyPulse/incidents/feed.py` (the check)

How a diagnosis stored by the incident store ([INCIDENT_STORE.md](INCIDENT_STORE.md)) reaches the dashboard contract
([DASHBOARD_CONTRACT.md](DASHBOARD_CONTRACT.md)), which diagnoses are held back from the console, and how the
hand-off is checked. Why diagnoses are held back: [Decisions/LIVE_PATH.md](../Decisions/LIVE_PATH.md).

## The mapping

The incident store keeps Bedrock's `diagnosis` already in the dashboard's shape, so nothing is renamed or rewritten.
`incidents.record.to_incident(record)` is the whole mapping, and the live source passes its result to
`build_dashboard`:

| Dashboard field | From the stored record |
|---|---|
| `incident.incident_id` | `incident_id` |
| `incident.prediction` | `prediction`, as stored |
| `incident.diagnosis.severity` | `diagnosis.severity` (the rubric's) |
| `incident.diagnosis.summary` | `diagnosis.summary` |
| `incident.diagnosis.root_cause` | `diagnosis.root_cause` |
| `incident.diagnosis.evidence` | `diagnosis.evidence`, the bullets in order |
| `incident.diagnosis.recommended_actions` | `diagnosis.recommended_actions`, in the order to try them |
| `incident.diagnosis` = `null` | No diagnosis stored yet (the first call is in flight, or failed), or the stored one is **held back** or was made for **another type** (below) |

**Not shown:** `evidence_metrics`, `self_check`, `runbook`, `diagnosis_for_type` and `diagnosis_input` stay in the
record. The console shows each bullet's text, which already names its metric. Traceability is held when Bedrock
answers (the schema lets a bullet cite only the input's metrics, and one citing none is held back, below) and checked
again here, so the dashboard contract stays at version 1. The evaluation reads them from the record.

## What is held back

A stored diagnosis whose self-check found **causal or ordering wording** (`kind` `wording`) or **a bullet that cites
no input metric** (`citation`) is not shown: `to_incident` gives `diagnosis: null`, and the console shows "Severity
pending" (`record.HOLD_KINDS`, `record.held_back`). Showing it would render an observed sequence as causation, or a
bullet that traces to no input metric. Bedrock's output schema lets a bullet cite only the input's metrics, but it
can't require one, so the citation finding Bedrock can produce is a bullet citing none
(`evidence[i] cites no input metric`).

- **Usually for about a minute.** The store asks Bedrock again on the next counted minute, with the findings to fix.
  An answer without wording or citation findings replaces the held one, and the feed shows it (`record.retry_kept`):
  a clean one, or one with only findings the feed shows, such as a number rounded too far.
- **If the retry is held too** (wording or a citation again; one retry per type), the console stays on "Severity
  pending" until a call for a new type gives a showable answer, or the incident closes.
- **Every other finding is shown:** a number rounded too far, a claim with no metric of its kind, a severity
  disagreement. The evaluation scores them ([GENAI_EVALUATION.md](GENAI_EVALUATION.md)).

A diagnosis made for **another type** than the incident's current one is not shown either
(`record.for_another_type`). When an incident changes type, the store writes the record with the new type first and
calls Bedrock second, so until the new type's diagnosis is stored, the earlier type's would sit under the new
prediction (a traffic-spike diagnosis under "Cascading failure detected"). That lasts while the call is in flight
(tens of seconds), after it fails until the next counted minute's call, or for the rest of the incident once its 5
calls are used. The record keeps the earlier diagnosis (`diagnosis_for_type` says whose it is); the console shows
"Severity pending" until the new one arrives.

The console's pending panel says "Diagnosis pending: no diagnosis is ready to show yet", which is true in every case,
a retry that came back held included.

## How the dashboard reads it

The live source (`dashboard/live_source.py`) calls `incidents.record.from_dynamodb`, then `to_incident`, on the newest
record, and only while it is `OPEN`. It never reads `diagnosis` itself, which is what keeps a held-back diagnosis, or
one made for the incident's earlier type, off the console. `record.py` imports `incidents.builder` and
`genai.self_check`, so the dashboard Lambda is built by `dashboard/Makefile`, which bundles `incidents/record.py` and
`builder.py` with `genai/contract.py`, `affected.py` and `self_check.py`. `incidents/test_bundle.py` checks that each
Lambda's Makefile copies every module its code imports; a new module the live source runs is one more entry in its
`BUILDS` row.

## The check

`incidents.feed.check(record, shown)` takes a stored record and the dashboard's `incident` object for it (after the
read API's JSON round trip) and returns problems and notes:

1. **All sections intact:** the five sections exactly as stored (text, bullet order, action order), and
   nothing else in the diagnosis; the prediction unchanged; a held-back diagnosis, or one made for another
   type, never shown.
2. **No ordering claim rendered as causation:** the shown text, checked again by `genai.self_check` against
   the input it was made from (`diagnosis_input`), has no `wording` finding.
3. **Every evidence bullet traces to an input metric:** one `evidence_metrics` entry per bullet, none empty,
   each a metric of `diagnosis_input`, and no `citation` finding.

A record stored before inputs were kept (before 2026-11-09: no `diagnosis_input`, no `retried_for`) is checked on
items 2 and 3 only as far as it can be without the input (one citation entry per bullet, none empty), and the rest is
a note, not a failure, as `live_check.py` allows those records.

```bash
cd AnomalyPulse
python3 -m pytest incidents/test_feed.py                 # offline: each way the hand-off could break fails a test
python3 -m incidents.feed --profile <profile>            # live, read-only: the 10 newest records; --limit N for more
```

## Evidence

- **Offline:** all 15 saved Sonnet diagnoses (`genai/samples/results/`) stored with their inputs, through DynamoDB's
  Decimal round trip, `to_incident`, `build_dashboard` and JSON: 14 reach the feed intact, and one (an ordering claim
  with no observed sequence) is held back. The same 15 replies passed the console's own `checkReply` and `viewModel`.
- **Validation's replay with each type's first answer flagged for causal wording:** every one of the 112 incidents was
  held back and then shown, 99 after one minute and 13 after two (the ones that changed type), and none was still held
  at close.
- **Live, 2026-11-09** (`exp-20261109T025523Z-bbf1`, a traffic spike from the runner): the feed check passed on its
  record, every section intact and each of the 6 bullets citing input metrics. The first answer was flagged (a claim
  with no metric of its kind, so it was shown); the retry came back clean and replaced it, the first live retry.
- **Live, 2026-11-11:** during the cascade's two type changes, the console showed "Diagnosis pending" until each new
  type's diagnosis arrived, so no diagnosis was shown under another type's prediction
  ([DASHBOARD_CONTRACT.md](DASHBOARD_CONTRACT.md), "The live run").
