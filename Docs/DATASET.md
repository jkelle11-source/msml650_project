# Dataset v1: batches, registry, S3 layout and the runner host

Dataset `v1`'s 1,070 experiments were generated in **batches** on one EC2 instance, the runner host, and each was
registered as it was accepted. This page is how a batch runs, what a run must pass to be accepted, where everything
lands in S3, and how to run the instance. What `v1` holds is in [TRAINING_SET.md](TRAINING_SET.md) and
[TEST_SET.md](TEST_SET.md); the simulator itself (injectors, manifests, one run) is in
[SIMULATOR_INTERFACE.md](SIMULATOR_INTERFACE.md); why it was generated this way is in
[Decisions/DATASET.md](../Decisions/DATASET.md).

| Artifact | Path |
|---|---|
| Batch runner, queue format, run checks | `AnomalyPulse/simulator/batch.py` |
| S3 layout and the registry | `AnomalyPulse/simulator/dataset.py` |
| Export into the layout | `AnomalyPulse/simulator/export.py` |
| Frozen-configuration check | `AnomalyPulse/simulator/stack_config.py` |
| Queues | `AnomalyPulse/simulator/queues/` |
| Runner host stack, setup, tmux helper, `drive.sh` | `AnomalyPulse/infra/runner/` |

## The run shape

**Every run is 10 minutes: 3 minutes of baseline, a 5-minute fault, 2 minutes of recovery**, at 20 rps.

- The fault keeps five one-minute windows. A `db-throttling` fault is labeled from `observed.label_from`, about 47 s
  in, which leaves four.
- Dropping each run's first minute ([LABELING.md](LABELING.md)) leaves two NORMAL windows of baseline per run.
- Recovery windows are excluded from training (plan §3). Two minutes lets the system settle, and the next run's
  dropped first minute adds a third.

A cascade fits the same 10 minutes (`baseline_s` 180, `cascade_s` 300, `recovery_s` 120). The test set's
varied-duration experiments (2- and 12-minute faults) change only `duration_s`.

## Queue files

A queue is a JSON file naming the dataset and listing experiments in the order to run them:

```json
{
  "dataset": "v1",
  "experiments": [
    {"slot": 1, "phase": "train", "seed": 4101,
     "incident": {"injector": "noop", "baseline_s": 180, "duration_s": 300, "recovery_s": 120}},
    {"slot": 2, "phase": "train", "seed": 4102,
     "incident": {"injector": "traffic-spike", "intensity": 0.5,
                  "band": {"parameter": "multiplier", "low": 2, "high": 4},
                  "baseline_s": 180, "duration_s": 300, "recovery_s": 120}},
    {"slot": 641, "phase": "val", "seed": 4641,
     "cascade": {"baseline_s": 180, "cascade_s": 300, "recovery_s": 120, "stages": ["..."]}},
    {"slot": 905, "phase": "test", "seed": 4905, "mix": [40, 25, 15, 10, 10],
     "plan": {"incident_type": "TRAFFIC_SPIKE", "recovery_s": 120, "faults": [
       {"injector": "traffic-spike", "offset_s": 180, "duration_s": 300, "intensity": 0.5,
        "band": {"parameter": "multiplier", "low": 4, "high": 6}},
       {"injector": "lambda-degradation", "target": "order-service", "offset_s": 180, "duration_s": 300,
        "intensity": 0.5, "band": {"parameter": "added_latency_ms", "low": 500, "high": 800}}]}}
  ]
}
```

| Key | Meaning |
|---|---|
| `slot` | The experiment's number: 1–700 training and validation, 701–1050 the test set, 1051 on the stress slice (plan §17). One number is one experiment: its spec can't change once it is registered. |
| `phase` | `train` for 1–560, `val` for 561–700, `test` or `stress` (the extreme-extrapolation slice) from 701; in `v1`, `test` for 701–1050 and `stress` from 1051. Anything else is refused. |
| `seed` | The run's seed. A rerun uses it again, so a rerun is the same experiment. |
| `incident` | One fault, as `start-incident` takes it: `injector`, `intensity`, `band`, `target`, `baseline_s`, `duration_s`, `recovery_s`. |
| `cascade` | A cascade spec, as `start-cascade` takes it ([CASCADE.md](CASCADE.md)). |
| `plan` | Any other plan: `incident_type`, `faults` (each `injector`, `offset_s`, `duration_s`, `intensity`, `band`, `target`) and `recovery_s`. A confounder is this: two faults, labeled with one type. |
| `mix` | Optional endpoint weights (the test set's shifted mix). |

There is no `rps`: every run is sent at 20 rps. `v1`'s queues are built by `simulator/build_queues.py` from the
integrity controls ([EVALUATION_INTEGRITY.md](EVALUATION_INTEGRITY.md), "Building a queue"); the queue file is the
record of what was asked for. `run-batch --dry-run` checks a queue without AWS: each entry is resolved exactly as its
run would be.

**A `v1` queue must also pass the integrity guard** (`integrity.check_entry`): the phase its slot says; every band one
of that phase's bands, every intensity from 0.05 to 0.95; the run shape above; the default mix, except
`[40, 25, 15, 10, 10]` throughout the test set; 2- and 12-minute faults and confounders in the test set only; cascades
from the templates, never in the stress slice. A validation dataset is not guarded, so it can probe band edges on
purpose.

## Running a batch

On the runner host, as `ec2-user` (setup below):

```bash
bash ~/msml650_project/AnomalyPulse/infra/runner/in-tmux.sh batch \
    run-batch --queue simulator/queues/<queue>.json
tmux attach -t batch            # Ctrl-b d to detach; the batch keeps running
```

Anywhere with the code:

```bash
cd AnomalyPulse
python -m simulator run-batch --queue simulator/queues/<queue>.json --dry-run   # no AWS
python -m simulator check-stack                    # the frozen-configuration check alone
python -m simulator dataset-status --dataset v1    # what the registry holds
```

**Resume by running the same command again.** Accepted experiments are skipped; a run still waiting for its
CloudWatch check is finished first; the rest run in queue order.

### Before the first run, the batch refuses to start unless

- **The stack is the frozen configuration:** all four service functions at 1,769 MB, Products provisioned
  at 200 RCU, and one `Scan` of Products costing 0.5 RCU. A partition change would raise that cost, and with
  it every `GET /products`' read cost.
- **The stack and the runner are the ones the dataset is pinned to.** A dataset's first batch records the
  stack's configuration (every function's code hash, layers, runtime version, memory and timeout; the
  table's capacity) and the runner's instance id in `pins.json`. A later batch that sees any difference
  (someone deployed, or the batch is on a laptop) is refused with the list of differences. `--repin` accepts
  them, and the batch record says it did. Use it only for a change you meant.
- **No experiment holds the lock.**
- **The queue's slots are new, or registered with the same spec.**
- **Training comes before the test set, on different days.** A batch is either train/val or test/stress, never
  both. A train/val batch is refused once any test experiment is accepted. A test/stress batch is refused
  on any UTC day on or before the last training run's day (plan §6b, Control 2).
- **`v1`'s training and validation run in slot order.** A `v1` train/val batch is refused until every slot
  before its queue's first is `ACCEPTED` or `EXHAUSTED`, so the daily queues go one after another and
  validation comes last. A validation dataset isn't held to it.

### Every run is judged before it is accepted

| Check | Rejected when |
|---|---|
| The run | It didn't end `COMPLETED` (a `FAILED` run includes `FellBehind`), or wasn't at 20 rps. |
| The client (`Workload.outcomes()`) | Any request was dropped, or more than 0.1% got no response (`error`). A manifest records the workload's settings, not what it sent, so a network drop would otherwise leave a `COMPLETED` run with a gap. The client keeps up to 512 requests open (`batch.MAX_IN_FLIGHT`) and drops new ones past that. |
| `db-throttling` | `observed.achieved_fraction` below 0.97; `observed.label_from` null (the bank was never seen spent); a steady throttle rate more than 0.1 below `1 − 1/offered_ratio` (the window ran on burst capacity; above it is the app's own extra reads, such as a spike in the same cascade, so the check is one-sided); `observed.steady_peak_served_per_s` above 1.25× capacity (DynamoDB served more than a spent bank over a minute after `label_from`: burst came back); or under 30 s of the fault left past the minute holding `label_from`, so the run has no window to label ([LABELING.md](LABELING.md), "Windows per run"; a 2-minute throttling run waits to start so its fault opens at :35–:50, which avoids it). |
| Products throttling (CloudWatch) | Any `ThrottledRequests` (summed over operations) or `ReadThrottleEvents` on Products in the run's minutes, except minutes that overlap a `db-throttling` window. |

The CloudWatch check waits 5 minutes after a run ends, for the metrics to settle. It doesn't hold the
batch up: it is done during the next run, and the batch waits only after its last run.

A rejected run is **rerun with the same seed**, at the end of the queue, up to 3 times in all
(`--max-attempts`); then the slot is `EXHAUSTED` and the batch carries on. **Three rejected runs in a row
stop the batch**: that is a setup problem, not three bad runs. A held lock (someone else's run) and an interruption
also stop it. Exit code 0 means every slot in the queue was accepted.

When the batch ends it waits for the shipper (10 minutes after the last run) and exports the dataset
(below). `--no-export` skips that.

## The registry

The registry is in S3, beside the data: one JSON record per slot, written as the batch goes.

| Field | Meaning |
|---|---|
| `slot`, `phase`, `incident_type`, `spec` | What the queue asked for. |
| `status` | `PENDING`, `CHECKING` (its last run waits for CloudWatch), `ACCEPTED` or `EXHAUSTED`. |
| `experiment_id` | The accepted run. Its manifest is the ground truth. |
| `generated_at`, `generation_date` | When the accepted run started, and its UTC date. **The temporal split keys off `generation_date`.** |
| `ended_at`, `batch_id` | When it ended; the batch that accepted it. |
| `attempts` | Every run of the slot: `experiment_id`, `batch_id`, `status`, `verdict` (`accepted`, `rejected`, `checking`), `reasons`, `client` (the outcomes), `products_throttling`. |

Each batch also writes a record under `registry/batches/`: the queue file's hash, the stack configuration,
the runner (hostname, Python, EC2 instance id, type and AMI), the git commit and whether the simulator's
files differed from it, and which slots ended in which status.

**The registry holds only experiments a batch launched.** Nothing else reads as part of the dataset: not validation
runs, not capacity checks, not live runs from the CLI.

## The S3 layout

Everything is under `datasets/<name>/` in the telemetry bucket. The main dataset is `v1`. That prefix has no
lifecycle rule; `raw/` and `metrics/` expire after 90 days, so the export below is what keeps the data.

```text
datasets/<name>/
  tier1/                                   observable: may feed features
    requests/experiment_id=<id>/requests.jsonl
    metrics/experiment_id=<id>/metrics.jsonl
    features/experiment_id=<id>/features.jsonl   one row per complete one-minute window
    features/feature_log.jsonl             one line per experiment
  tier2/                                   ground truth: never a feature
    experiments.jsonl                      one line per accepted experiment
    manifests/experiment_id=<id>/manifest.json
    labels/                                window labels
    registry/slots/<slot>.json
    registry/batches/<batch_id>.json
    registry/pins.json
```

**Tier-1 and Tier-2 are separate trees**, so code (or an IAM policy) can be given one and not the other.
Within an experiment, a window is keyed by **(`experiment_id`, window start)**: features under `tier1/` and
labels under `tier2/` join on that key. The slot number, phase and every band and parameter are Tier-2 and
stay in `tier2/`. `experiment_id` is a key for joining, never a column of the feature matrix.

### The export

`python -m simulator export --dataset <name>` (run-batch runs it when it ends) writes, for each accepted
experiment not yet exported:

| File | Contents |
|---|---|
| `requests.jsonl` | Every request record of the run, from `raw/`: `started_at <= timestamp < ended_at`, **deduplicated** by `(service, request_id)` (the shipper delivers at least once), sorted by time. Exactly the telemetry contract's fields. |
| `metrics.jsonl` | The metrics extractor's CloudWatch snapshots whose minute overlaps the run, one per line. A snapshot stamped `T` covers `[T − 1 min, T)`. |
| `manifest.json` (tier2) | The run's manifest, copied from `experiments/`. Written last, so an export cut short is redone. |
| `experiments.jsonl` (tier2) | Rewritten every export: `slot`, `phase`, `incident_type`, `experiment_id`, `generation_date`, `generated_at`, `ended_at`, `batch_id`, `seed`. |

**The export refuses a raw record holding any field the field catalog doesn't mark correlation or Tier-1**
(`infra/shared/field_catalog.json`), so `tier1/` can't hold a near-label even if a service emitted one.
It is idempotent: `--force` re-exports. Don't export by hand while a batch runs on the same host: it competes
with the workload for the CPU.

Labeling and features read `requests.jsonl` and `metrics.jsonl` for the time series, and the manifest for the labels.
Use only experiments in `experiments.jsonl`: every one is `COMPLETED` and passed the checks above. After a dataset's
export, label it and then build its features, in that order: `python -m labels` ([LABELING.md](LABELING.md)), then
`python -m features` ([FEATURE_MATRIX.md](FEATURE_MATRIX.md)). Only `v1`'s labels and features are stored in S3.

## The runner host

One `c7g.large` in us-east-2 (Amazon Linux 2023, arm64), stack `anomalypulse-runner`
(`infra/runner/template.yaml`). It ran every batch, training and test: a change of client partway through would track
the train/test split. **It also sends every live run's traffic** (checks, rehearsals, the demo), never a laptop: with
laptop traffic, the Isolation Forest flagged about half of the healthy live minutes ([DETECTION.md](DETECTION.md),
"Where live traffic comes from"). It has no inbound port; it is reached through Session Manager. Its role can only
assume `anomalypulse-simulator`, which trusts it by name (`infra/shared/template.yaml`). On the instance the simulator
runs as `--profile sim`, but the credentials come from the instance and renew themselves: no SSO session to expire
mid-batch.

**Who can drive it:** anyone with the `AnomalyPulseDeveloper` permission set (`--profile dev`, the whole team). Its
`PowerUserAccess` covers starting and stopping the instance, Session Manager sessions and `ssm send-command`. Only
creating or deleting the stack needs `admin`, because the stack makes an IAM role. One person drives at a time; the
experiment lock refuses a second run.

| Step | Command |
|---|---|
| Create (once; the shared stack must already trust `anomalypulse-runner`) | `aws cloudformation deploy --stack-name anomalypulse-runner --template-file AnomalyPulse/infra/runner/template.yaml --capabilities CAPABILITY_NAMED_IAM --profile admin` |
| Instance id | `aws cloudformation describe-stacks --stack-name anomalypulse-runner --query "Stacks[0].Outputs" --profile dev` |
| Connect | `aws ssm start-session --target <instance-id> --profile dev` (needs the Session Manager plugin: `brew install --cask session-manager-plugin`), or EC2 console → Connect → Session Manager. Then `sudo -iu ec2-user`. |
| Set up, or move to another commit | `bash ~/msml650_project/AnomalyPulse/infra/runner/setup.sh <commit or branch>`. The first time: `git clone https://github.com/jkelle11-source/msml650_project.git ~/msml650_project` first. |
| Run | `bash ~/msml650_project/AnomalyPulse/infra/runner/in-tmux.sh <session> <simulator arguments>`; logs in `~/logs/`. |
| Stop a run early | `bash drive.sh abort <session>` from the laptop. Never Ctrl-C in the run's tmux session: it stops the log's `tee` too, and the simulator's wind-down then fails before it releases the experiment lock (`drive.sh`, "Why `abort`") |
| Stop between sessions | `aws ec2 stop-instances --instance-ids <id> --profile dev` (`start-instances` to resume; the instance id stays, so the dataset's pin holds). The idle stop, below, also stops it after an hour without traffic |
| Idle stop (once) | `aws cloudformation deploy --stack-name anomalypulse-runner-idle-stop --template-file AnomalyPulse/infra/runner/idle-stop.yaml --profile admin` |
| After the course | Both runner stacks were deleted first in the teardown, on 2026-12-08 ([DEMO_RUNBOOK.md](DEMO_RUNBOOK.md), "Teardown after the course") |

Run every batch from a commit, not from files you are editing: setup.sh checks out a commit detached, and
each batch records it.

**Never update the `anomalypulse-runner` stack.** Its `ImageId` parameter is the SSM path to the newest Amazon
Linux 2023 AMI, and CloudFormation resolves it again on every update, not only when the stack is created. Since AWS
has published a newer AMI than the runner's, any update would replace the instance, and `pins.json` would then refuse
its batches. Anything to add beside the runner goes in a stack of its own, as the idle stop does.

**The idle stop** (stack `anomalypulse-runner-idle-stop`, `infra/runner/idle-stop.yaml`). A CloudWatch alarm stops the
runner after an hour in which it sent fewer than 2,000 packets in every 5 minutes. A run sends at least 11,822 packets
per 5 minutes and the idle runner at most 358 (CPU can't tell them apart), and no 5-minute period inside any of the
dataset's batches fell under 2,000, so **it can't stop a batch or a run**. An interactive session with no run for an
hour gets it stopped too: `drive.sh start` brings it back with the same instance id.

**A live run from a laptop, through the runner.** `infra/runner/drive.sh` wraps the steps above in
`ssm send-command`, so nothing needs a Session Manager session, and the laptop only sends commands:

```bash
cd AnomalyPulse/infra/runner
bash drive.sh status                    # the instance, the experiment lock, any tmux session
bash drive.sh start                     # about a minute, until it takes commands
bash drive.sh setup main                # the commit or branch to run
bash drive.sh run spike start-incident --type traffic-spike --intensity 0.7 --band 6 8 \
    --duration 300 --baseline 360 --created-by "$USER"
bash drive.sh log spike                 # the end of the run's log; it ends "<experiment_id> COMPLETED"
bash drive.sh stop                      # refuses while a run is going
```

Live runs and batches share the runner, one at a time. A run from the CLI is not part of any dataset: the
registry holds only the experiments a batch launched. The experiment lock refuses a second run while one is
going, and a batch's setup checks out its own commit, so a live run's `setup` doesn't change what a batch runs.
Stop the runner after each session; if it is left on, the idle stop stops it an hour after the traffic ends.

**Cost:** about $0.07 an hour for the instance, $0.005 an hour for its public IPv4 address while running, and about
$1.30 a month for its 16 GB volume. The runs themselves cost what [SIMULATOR_INTERFACE.md](SIMULATOR_INTERFACE.md)
says ("Teardown and cost").

## Evidence

- 2026-10-16: the runner host repeated the 20 rps capacity check: a 10-minute NORMAL run landed 19.81 rps, per-minute
  CV 0.018, nothing dropped and no 5xx (`exp-20261016T025315Z-0096`); a 10× spike reached `achieved_rps` 200.5 with
  nothing dropped (`exp-20261016T030316Z-60d9`).
- 2026-10-16: an 11-run batch of every injector ran unattended and every run was accepted at its first attempt
  (`batch-20261016T031953Z-120b`, dataset `m4-1-validation`). Tier-1 and Tier-2 landed in separate trees, every field
  was in the catalog, and 94 records the shipper delivered twice were dropped. Its two throttling runs exposed the
  burst-capacity problem fixed with 16 clients ([Decisions/SIMULATOR.md](../Decisions/SIMULATOR.md)).
- 2026-10-20 to 11-16: all 1,070 slots of `v1` accepted, none exhausted ([TRAINING_SET.md](TRAINING_SET.md),
  [TEST_SET.md](TEST_SET.md)).
- 2026-11-09 to 11-11: the idle stop's thresholds were measured from the runner's own traffic. Replayed over the
  runner's history, the alarm never fires inside any of the ten M4 batches (121.3 hours); it would have stopped the
  runner in the 9 idle stretches after them.
