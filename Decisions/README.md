# Decisions

Why AnomalyPulse is built the way it is. The documents in [Docs/](../Docs/) say what is true now; the files here
record the decisions behind it: what was decided, when, why, and what was weighed against it. There is one file per
area of the system, each a log kept oldest first.

| File | Covers |
|---|---|
| [SHOP_AND_TELEMETRY.md](SHOP_AND_TELEMETRY.md) | The monitored application, its shared stack and its telemetry |
| [SIMULATOR.md](SIMULATOR.md) | The incident simulator, its workload and its injectors |
| [DATASET.md](DATASET.md) | Dataset `v1`: how it was generated, the runner host, labels, features and the leakage controls |
| [ML.md](ML.md) | Training and inference, the detectors, the classifier and the Model 0 baseline |
| [GENAI.md](GENAI.md) | Bedrock's diagnosis, its self-check and the runbooks |
| [LIVE_PATH.md](LIVE_PATH.md) | The live pipeline, the Diagnosis Lambda's rule, the incident store and the feed |
| [CONSOLE.md](CONSOLE.md) | The dashboard read API and the SRE console |
| [EVALUATION.md](EVALUATION.md) | How the test set was scored and reported |
| [DEMO.md](DEMO.md) | The live demo: its environment, its guardrails, the take and the slot |

## Entry format

```markdown
## YYYY-MM-DD · What was decided, in a few words

**Decided:** the decision, in a sentence or two.
**Why:** the reason, with the numbers that settled it.
**Later:** what happened afterwards, when it changed the picture (optional).
**Where:** the ticket, the pull request, and the document that holds the rule now.
```

Dates are UTC, taken from the milestone records, pull requests and documents of the time. Ticket IDs such as
`M8-3` are explained in [PROJECT_HISTORY.md](../Docs/PROJECT_HISTORY.md).
