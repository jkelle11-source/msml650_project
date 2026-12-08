# The live demo runbook

How to drive the live demo from a presenter's laptop: the checks before it, the one command that runs the injected
incident, what the console shows minute by minute, how to stop or repeat a take, and what to do when something goes
wrong. Written so a presenter who didn't build the system can drive it with the `dev` profile. Every command and time
below was run and measured on the deployed stack, last on demo day, 2026-12-07, when the take ran live as planned
("Evidence"). The deployment was deleted the next day (§7). Why the demo has this shape:
[Decisions/DEMO.md](../Decisions/DEMO.md).

The live part is one injected incident, **database throttling** ([the plan](PROJECT_PLAN.md), §15 Part 2), with an
8-minute fault. A **cascading failure** (§15 Part 4) opens about 28 minutes after its take starts, so it is shown from
a recording of the same system: Rachel's screen recording of a full take (linked from GitHub issue #40), made with the
recording take below. The traffic comes from the runner host, an EC2 instance in AWS; the laptop only sends it
commands through `AnomalyPulse/infra/runner/drive.sh` and shows the console.

## Rules that always hold

| Rule | Why |
|---|---|
| **All traffic from the runner, through `drive.sh`.** Never run the simulator on a laptop. | With laptop traffic the detector flagged about half of the healthy minutes ([`DETECTION.md`](DETECTION.md), "Where live traffic comes from"). |
| **Never pass `--mix`.** | In another endpoint mix the detector flagged every healthy minute ([`TEST_SET_RESULTS.md`](TEST_SET_RESULTS.md)). |
| **Never press Ctrl-C in a run's tmux session.** Stop a run with `bash drive.sh abort <session>`. | Ctrl-C leaves the experiment lock held, and the next run is refused ("Stopping a take early"). |
| **One run at a time.** | The experiment lock refuses a second run while one is going. |
| **Traffic at least 6 minutes before the healthy segment, and about 6 minutes after a fault before calling the system healthy.** | The detector looks back over earlier minutes, so for a few minutes it still sees the idle time or the fault ([`PIPELINE.md`](PIPELINE.md), "On the minutes only the live path scores"). The console doesn't show the detector's flags, and no warm-up minute opened an incident in any rehearsal (2026-11-26 to 12-07). |
| **Keep each run's 5 minutes of recovery traffic** (the default; don't pass a shorter `--recovery`). | An incident closes only when later minutes arrive. With no traffic, it stays on screen ([`INCIDENT_STORE.md`](INCIDENT_STORE.md), "When an incident closes"). |
| **No deploy between the last passing dry run and the demo, and never deploy or update the `anomalypulse-runner` stack.** | A deploy changes the system the dry run checked. A runner update would replace the instance every experiment ran on ([`DATASET.md`](DATASET.md), "The runner host"). Deploying is in [`OPERATIONS.md`](OPERATIONS.md). |
| **Stop the runner when you're done.** | It costs money while it runs. |

## 1. Laptop setup (once per laptop)

1. **AWS CLI v2 and the `dev` profile** (`AnomalyPulseDeveloper`, us-east-2). Check it:

   ```bash
   aws sts get-caller-identity --profile dev     # the Arn names AWSReservedSSO_AnomalyPulseDeveloper
   ```

   If it says the token has expired: `aws sso login --profile dev`. A login lasts about 8 hours.
2. **Python 3** (`python3 --version`). `drive.sh` uses it, and it serves the console.
3. **The repository on `main`:** `git clone https://github.com/jkelle11-source/msml650_project.git`, or `git pull`
   on `main` if you already have it.
4. **The console.** `cd AnomalyPulse/console && npm start` (without Node:
   `python3 -m http.server 4173 --bind 127.0.0.1`), then open <http://127.0.0.1:4173>. Only that address and
   port can read the API. With nothing running it reads **System healthy** with 0 active incidents.
   The offline fallback is <http://127.0.0.1:4173/?source=mock>: it needs no network and has a Scenario picker
   ([`console/README.md`](../AnomalyPulse/console/README.md)). The other fallback is the recording.
5. **Try `drive.sh`:**

   ```bash
   cd AnomalyPulse/infra/runner
   export AWS_PROFILE=dev            # drive.sh uses $AWS_PROFILE, and dev when it's unset
   bash drive.sh status              # runner: i-... stopped, lock: free
   ```

6. **A Python environment with `boto3`,** to check each run afterwards (§5):

   ```bash
   python3 -m venv ~/ap-venv && ~/ap-venv/bin/pip install boto3
   ```

## 2. Before a take

Start about an hour before the incident should be on screen: the healthy check, and the 5 minutes before it can be
checked, end before the take starts, and the incident appears about 9½ minutes into the take. Open two terminals.
**Terminal 1** runs every `drive.sh` and `aws` command, from `AnomalyPulse/infra/runner` after
`export AWS_PROFILE=dev`. **Terminal 2** serves the console.

| Step | Command | Expect |
|---|---|---|
| 1. Log in (1 min) | `aws sso login --profile dev` | The browser says you're logged in. Log in again if the take starts more than 8 hours later |
| 2. Nothing else is running (seconds) | `bash drive.sh status` | `stopped` and `lock: free`. If the lock is held, someone's run is going: find out whose before starting anything |
| 3. The models are M9's (seconds) | `aws ssm get-parameter --name /anomalypulse/ml/models/incident_type --query Parameter.Version --output text` and the same for `/anomalypulse/ml/models/anomaly_iforest` | `2`, then `1`. Anything else means a model was promoted since M9, which changes predictions without any deploy: stop and tell Jake |
| 4. The console (1 min) | In terminal 2: `cd AnomalyPulse/console && npm start` (without Node: `python3 -m http.server 4173 --bind 127.0.0.1`), then open <http://127.0.0.1:4173>, with no `?source=mock` in the address | **System healthy**, 0 active incidents |
| 5. The budget | Jake: no `anomalypulse-daily` alert email today | If one came, talk to Jake before running anything |
| 6. Start the runner (1–2 min) | `bash drive.sh start` | `running, and taking commands` |
| 7. Check out `main` there (1 min) | `bash drive.sh setup main` | Ends with `checkout: <commit> (main)`. If the simulator changed on `main` since the last dry run, tell Jake |
| 8. Healthy check (23 min, then 5 to check it) | below | Passes |
| 9. Just before the take (seconds) | `bash drive.sh status` | `running`. If it says `stopped` (the idle stop turns it off after an hour without traffic), run `bash drive.sh start`: it comes back as the same instance |
| 10. The take (§3) | Press Enter on §3's command about 10 minutes before the incident should be on screen | `started tmux session demo` |

**The healthy check** sends 6 minutes of warm-up, 15 minutes of healthy traffic and 2 of recovery:

```bash
bash drive.sh run health start-incident --type noop --duration 900 --baseline 360 --recovery 120 \
    --created-by m10-health-check
bash drive.sh log health        # at the end: "<experiment_id> COMPLETED", then "exit 0"
```

- **Pass:** no incident opens at any point (the console's active incidents stays 0), the log ends `exit 0`, and
  5 minutes after the run ends, `live_check` prints `PASS` for it (§5, "Check each run").
- **Record the detector's flagged share:** in CloudWatch Logs Insights, on
  `/aws/lambda/anomalypulse-diagnosis` over the run's time range, run
  `fields window_start, anomalous, label, incident_type | filter event = "diagnosis" | sort window_start asc`, then
  count `anomalous = 1` over the 16 full minutes after the warm-up (from the first full minute after T+6 to the
  last full minute of the run). Above 10% doesn't fail the check, but the classifier is then the only safeguard
  that day: tell the team.
- **Fail** (an incident opens): don't present live. Use the fallback and tell Jake. Never change the detector's
  cut-off to get past it.

## 3. The take

**Database throttling** with 8 minutes of fault (`--duration 480`), so that the incident stays on screen for about
10 minutes:

```bash
bash drive.sh run demo start-incident --type db-throttling --intensity 0.7 --band 3.5 4.5 --duration 480 \
    --baseline 360 --created-by m10-demo
```

It prints `started tmux session demo`, then the run's experiment id (`exp-... DATABASE_THROTTLING`) and its
workload (20 requests a second, the default mix). The run takes 19 minutes: 6 of warm-up, 8 of fault, 5 of
recovery. There is nothing more to type until it ends. To see how far it has got at any time, run
`bash drive.sh log demo`: it only reads the log, so it is safe while the run goes.

**What happens, and what the console shows.** T is when you pressed Enter. Measured in the demo (2026-12-07, Enter
at :24), the 2026-12-05 dry run (Enter at :06) and Rachel's two recording takes (2026-12-04 and 05):

| Time | What happens | What the console shows |
|---|---|---|
| T+0 | Warm-up traffic starts | Healthy. The newest minute on the console is always about 2 minutes behind the clock |
| T+2 | | The first numbers: about 1,150–1,270 requests a minute, 0% errors, p95 about 10–17 ms |
| T+6:00 | Database throttling starts on the Products table | Still healthy, until about T+7:45 (the console is 2 minutes behind) |
| T+7:45 | | Product turns **Degraded**: p95 about 3.2 s, errors 0–4%. Throttled reads are retried, so most are slow rather than failed |
| T+9:05 to T+10:05 | The incident opens, at T+9:26 in the demo. The second you pressed Enter at moves it ("When to press Enter") | **Database throttling detected**, about 99–100% confidence, Product affected, AI severity pending |
| 20–50 s later | Bedrock's diagnosis is stored | AI severity, the AI diagnosis page and the ground-truth match; the console reads every 15 seconds. If the first diagnosis had no throttled reads to cite, a second one replaces it a minute later (T+10:40 in the demo) |
| T+14:00 | The throttling ends | Product healthy again on the Overview from about T+16; the incident stays open |
| T+19:00 | The run ends | |
| T+19:00 to T+19:45 | The incident closes, at T+19:26 in the demo | **No active incident** |

If no incident has opened by **T+12**, switch to the recording rather than wait.

**The detector also flags minutes the classifier calls normal:** the first minutes after idle time, the 2–3 minutes
after a fault, a fault's first partial minute, a run's last partial minute, and now and then a lone minute. They
never open an incident, because a minute counts only when the detector flags it *and* the classifier names a fault:
the classifier is the safeguard. The console doesn't show these flags.

### When to press Enter

Any second works. The fault starts exactly 6 minutes after Enter, at the same second of the minute, and the injector
first spends the table's burst capacity (about 30 seconds of fast traffic) before reads are throttled. What the
fault's first, partial minute holds moves the incident by under a minute, and decides whether the first diagnosis can
cite the throttling:

| Enter at | The fault's first minute | Measured |
|---|---|---|
| :00 to about :20 | 40 seconds or more of fault, throttled reads included. It counts, and the first diagnosis cites the throttling: 1 Bedrock call | 2026-12-05 (:06): incident at T+9:44. 2026-12-07 (:19): T+9:30 |
| About :20 to :45 | 15–40 seconds of fault, mostly the burst. It counts, but its throttled reads haven't shown yet, so the incident store asks Bedrock again a minute later, once they have: 2 calls | 2026-12-07: five takes at :24 to :43, the demo's among them; incidents at T+9:05 to T+9:26. Before #124 and #125 (2026-12-05), the first diagnosis stayed weak: 2026-11-26 (:39), 12-01 (:31) and 12-05 (:35) |
| :45 or later | Under about 15 seconds of fault. It doesn't count, so the incident waits for the next minute | 2026-12-04 (:46): T+10:03. 2026-12-07 (:58): T+9:51 |

### The recording take: both incidents

To rehearse both incidents, or to make a new recording, chain the cascade straight after the throttling: its own
warm-up is only 5 minutes, and the first run's recovery traffic covers the rest.

```bash
bash drive.sh run demo \
  start-incident --type db-throttling --intensity 0.7 --band 3.5 4.5 --duration 480 --baseline 360 --created-by m10-demo -- \
  start-cascade --spec simulator/cascades/example.json --created-by m10-demo
```

The two runs take 39 minutes. The throttling's times are the ones above, and then, measured in Rachel's two takes
(the cascade's fault start times vary by up to about 15 seconds):

| Time | What happens | What the console shows |
|---|---|---|
| T+19:00 | The throttling's run ends; the cascade's run starts, with 5 minutes of warm-up | |
| T+24:00 | The cascade starts with a traffic spike | |
| T+25:20 | Database throttling joins | |
| T+26:25 | Order slows down (200–500 ms added) | |
| T+27:20 | Retry amplification joins | |
| T+28:10 | The incident opens | **Traffic spike detected**: expected, because the spike ran alone in its first minutes |
| T+29:15 | The incident's type changes | **Cascading failure detected**, all four services affected, then its AI severity once the new diagnosis is stored (High in all four live cascades, 2026-11-26 to 12-05) |
| T+34:00 | All the cascade's faults end | |
| T+39:00 | The cascade's run ends | |
| T+40:15 to T+41:00 | The incident closes | **No active incident**, all services healthy |

About the cascade:

- **It reads "Traffic spike detected" for about a minute** before it turns into "Cascading failure detected".
  Say so, or wait for the change before showing it.
- **The minute just after the cascade's faults end can be classified as one of its faults** (database throttling,
  at 52% confidence, on 2026-12-01). That minute is healthy, but some of the models' inputs average the last
  3 minutes, which still hold the cascade. The minute joins the open incident without changing its type, so the
  console keeps showing "Cascading failure detected", and the incident closes a minute later than it otherwise
  would. The cascades on 2026-11-08 and 2026-11-26 did the same.
- **Its retry stage adds almost no traffic.** Retry amplification retries only failed requests
  ([`CASCADE.md`](CASCADE.md), "Retry amplification"), and this cascade fails few: 7 retries in 38,497 requests on
  2026-11-26, 80 in 38,639 on 2026-12-01. Don't narrate "retries → more traffic".

## 4. Between takes

**Normally there is nothing to reset.** Every run cancels its faults, releases the lock and leaves nothing
behind ([`SIMULATOR_INTERFACE.md`](SIMULATOR_INTERFACE.md), "Teardown and cost"), and its incident closes on
its own about 5 minutes after the fault, while the recovery traffic still runs. Before the next take:

```bash
bash drive.sh status            # lock: free, tmux: none
```

**Stopping a take early:**

```bash
bash drive.sh abort demo
```

It takes up to about 1½ minutes, and stops a cascade chained after it too. It ends like this:

```text
exp-20261126T171715Z-43d6 ABORTED
interrupted
exit 130
lock:    free
```

After an abort during the fault, the console keeps showing **Incident active** while the system is idle. The
incident closes within about 4 minutes of the next take's traffic starting (allow 5), recorded with its real end time,
so start the next take at least 5 minutes before you need a healthy console.

Why not Ctrl-C: in the tmux session, Ctrl-C also stops the program writing the run's log. The simulator then
fails on its first message while winding down, before it releases the lock, and every new run is refused until
5 minutes after the stopped run's planned end. `abort` interrupts only the simulator (`drive.sh`, "Why `abort`").

**Retakes.** Give each one a new session name, so its log stays separate:

- **The take again:** the same command, as `bash drive.sh run demo2 ...`.
- **Both incidents:** the recording take's command (§3).
- **Only the cascade:** put a 2-minute run with no fault in front of it, so the traffic runs 7 minutes before the
  spike. This one has been checked with `--dry-run` only: try it before relying on it.

  ```bash
  bash drive.sh run cascade \
    start-incident --type noop --duration 60 --baseline 60 --recovery 0 --created-by m10-demo -- \
    start-cascade --spec simulator/cascades/example.json --created-by m10-demo
  ```

**When something goes wrong:**

| What you see | What it means | What to do |
|---|---|---|
| `Token has expired` or another SSO error | Your login ran out | `aws sso login --profile dev`, then repeat the command. A run already going isn't affected |
| `the runner is stopped: run 'drive.sh start' first` | The idle stop, or someone, stopped it | `bash drive.sh start` |
| `the runner is running but Session Manager can't reach it yet` | It is still starting | Wait a minute, then `bash drive.sh status` |
| A run is refused because the lock is held, and `status` shows a tmux session | A run is still going | Wait for it (`bash drive.sh log <session>`), or `bash drive.sh abort <session>` |
| The lock is held, and `status` shows `tmux: none` | A run died without releasing it, for example after a Ctrl-C | `bash drive.sh run fix cleanup --force`: it deletes leftover faults and releases the lock (`deleted N fault(s)`, `released the lock of ...`). Only when no tmux session is listed: on a live run, `--force` breaks it. Otherwise the lock frees itself 5 minutes after the dead run's planned end |
| **Incident active** before any fault | An incident left open by an earlier run | It closes within about 5 minutes of traffic starting. Wait for it before the healthy segment |
| **No data**, or a stale connection chip, for more than a minute or two | The pipeline or the API is late | Press Refresh. If it stays, switch to the fallback |
| No incident by T+12 | Detection didn't fire | Switch to the recording rather than wait |
| Anything else going wrong live | | Switch to the fallback (the recording, or `?source=mock`). Let the run finish on its own: there is nothing to clean up |

## 5. After a take

```bash
bash drive.sh log demo          # wait for "exit 0", or abort the run
bash drive.sh status            # lock: free, tmux: none
bash drive.sh stop              # "stopped"
```

If the runner is left on, the idle stop stops it an hour after the traffic ends.

**Check each run** at least 5 minutes after it ends: every healthy check and every take. The runner can be stopped
already: the check only reads AWS. `bash drive.sh log demo 40` lists each run's experiment id, on the lines ending
`COMPLETED`. Then, from terminal 1, for each id:

```bash
(cd ../.. && ~/ap-venv/bin/python -m incidents.live_check <experiment_id> --profile dev)
```

It changes nothing, and its last line is `PASS` or `FAIL`. It passes a fault run with exactly one incident,
closed, of the run's type, with its diagnosis stored and 1 to 5 Bedrock calls, and a healthy check with no
incident at all ([`INCIDENT_STORE.md`](INCIDENT_STORE.md), "Checking a live run"). A `FAIL` before the demo
means the same as a failed healthy check: tell Jake.

## 6. Cost guardrails

What things cost (measured: [`COST_AND_PERFORMANCE.md`](COST_AND_PERFORMANCE.md), [`DATASET.md`](DATASET.md)):

| | Cost |
|---|---|
| The system idle, until the teardown | About $0.84 a day |
| One run's traffic | About $0.28 |
| One Bedrock diagnosis | About $0.035; 1 to 5 per incident (1 or 2 for the database throttling, "When to press Enter"; 2 for the cascade) |
| The runner while it is on | About $0.07 an hour |
| The healthy check | About $0.50 |
| A take at its worst | About $1.30 |

**What keeps a take cheap is that everything is bounded before it starts**, not the budget alerts:

- Every run has a fixed length (19 minutes for the take, 20 for a cascade), and the lock allows only one at a time.
  A cascade is cut off at 30 minutes whatever its spec says (`cascade.MAX_RUN_S`).
- Bedrock is called 1 to 5 times per incident, and the incident store handles one minute at a time (reserved
  concurrency 1), so a burst of minutes can't fan out into a burst of calls.
- The runner's idle stop stops it after an hour without traffic.
- **Budgets are a tripwire, not a cap.** `anomalypulse-daily` emails when a UTC day's actual cost passes $5, and
  the monthly `Student` budget alerts against $100. AWS reports costs hours late, so an alert comes after the
  money is spent: it catches a forgotten runner or a runaway day, not a take.
- No capacity caps were added to the shop, so the demo runs on the system M9 evaluated
  ([Decisions/DEMO.md](../Decisions/DEMO.md)).

## 7. Teardown after the course (Jake, `admin`)

**Done on 2026-12-08**, the day after the demo: nothing of AnomalyPulse is left in the account. Its data was copied
out first and checked against AWS (26 GB, kept outside the repository): the telemetry bucket, every table, the model
bucket, ten log groups, the Diagnosis image, the SSM parameters and each stack's template. The steps, in the order
that worked:

1. The runner: `anomalypulse-runner`, then `anomalypulse-runner-idle-stop`.
2. The application stacks: `anomalypulse-dashboard`, `anomalypulse-incidents`, `anomalypulse-genai`,
   `anomalypulse-ml`, then `anomalypulse-pipeline`. `ml` goes before `pipeline`: its rule
   `anomalypulse-window-ready-to-diagnosis` sits on the pipeline's event bus (the template names the bus instead of
   importing it, so CloudFormation doesn't know), and EventBridge won't delete a bus that still has rules.
3. `anomalypulse-shared`: disable the metrics extractor's every-minute rule first (it writes four snapshots a minute
   to the telemetry bucket), empty the bucket (1.75 million objects: delete 1,000 per DeleteObjects call, since
   `aws s3 rm` sends one request per object), then delete the stack.
4. Kept when their stacks are deleted, so deleted by hand: the Incidents table (from `pipeline`), the ML model
   bucket (versioned: every version) and the training-image ECR repository (both from `ml`), and the telemetry
   layer's versions (from `shared`: SAM keeps a layer's versions by default).
5. SAM's own: the companion stack holding the Diagnosis image's repository (`resolve_image_repos`; delete its
   images first), and the `aws-sam-cli-managed-default` stack (empty its versioned bucket first).
6. What no stack owned: the model pointers (`/anomalypulse/ml/models/*` in SSM), the log groups of the shipper,
   the metrics extractor, `stub-501` and SageMaker's training jobs, and the CloudFormation console's
   `cf-templates-*` bucket.
7. The `anomalypulse-daily` budget. The monthly one stays until the last bill arrives.

## Evidence

Each run below passed `live_check`, run independently. The tables this runbook carried for each step until demo day
are in the repository at the tag `pre-docs-cleanup`.

- **The deploy (2026-11-26).** `main` at `5fac754` redeployed onto the existing stacks in order: only `genai`
  changed (the boto3 pin). All six templates and their parameters matched `main`, and the window builder still
  started at :45. The incident store was redeployed on 2026-12-05 with #125 and #124, its bundle matching `main`, and
  no code changed after that before the demo.
- **The healthy baseline** (§15 Part 1, 2026-11-26), `exp-20261126T041940Z-ec74`: no incident, the classifier
  `NORMAL` on all 23 minutes; over the 16 full minutes after the warm-up, 1,192 requests a minute (median), 0% errors,
  p95 13.4 ms. The console at 04:33 UTC matched the health file:
  [`images/m10-1/M10-1_Healthy_Baseline.png`](images/m10-1/M10-1_Healthy_Baseline.png). The plan's example was
  0.4% errors and 170 ms.
- **Ten healthy checks, 2026-11-23 to 12-07, all passed:** no incident, no Bedrock call, and the classifier `NORMAL`
  on every minute. The detector's flagged share of the 16 full minutes after the warm-up:

  | Started (UTC) | Run | Flagged |
  |---|---|---|
  | 2026-11-23 07:09 | `exp-20261123T070939Z-ac0c` | 10 of 16 (62.5%) |
  | 2026-11-23 21:10 | `exp-20261123T211018Z-7dbe` | 0 |
  | 2026-11-26 04:19 | `exp-20261126T041940Z-ec74` | 0 |
  | 2026-12-01 14:48 | `exp-20261201T144850Z-50fd` | 0 |
  | 2026-12-04 18:24 | `exp-20261204T182446Z-d7aa` | 2 of 16 (12.5%) |
  | 2026-12-04 20:48 | `exp-20261204T204849Z-d0ce` | 0 |
  | 2026-12-05 01:43 | `exp-20261205T014300Z-a16b` | 0 |
  | 2026-12-05 18:04 | `exp-20261205T180443Z-2f41` | 3 of 16 (19%) |
  | 2026-12-05 20:21 | `exp-20261205T202121Z-a889` | 0 |
  | 2026-12-07 14:50 | `exp-20261207T145057Z-293c` | 0 |

- **Stopping and repeating takes (2026-11-26).** `drive.sh abort` on a live take (`exp-20261126T171715Z-43d6`)
  ended it `ABORTED`, exit 130, with the lock free and no fault left. Its incident stayed open while the system was
  idle, and closed from the next run's first window, about 4 minutes after that run started, with its end at the
  abort's minute. The throttling and a chained cascade then ran clean (`exp-20261126T173139Z-af48`,
  `exp-20261126T174740Z-2207`).
- **A non-owner drives it (2026-12-01).** Linu drove the whole demo from this runbook alone, with `dev`: the healthy
  check, the throttling (`exp-20261201T151531Z-ca3a`) and a chained cascade (`exp-20261201T153132Z-6eb6`), within
  about a minute of the 2026-11-26 timings. What Linu found unclear or missing is folded in.
- **The recording (2026-12-04 and 05).** Rachel's chained takes with `--duration 480`:
  `exp-20261204T185546Z-638c` and `exp-20261204T191447Z-0076` (the screen recording came out black), then
  `exp-20261205T021335Z-0fa0` and `exp-20261205T023236Z-0cf4`, whose screen recording, 37:42 long, is the fallback.
- **The dry run on demo settings (2026-12-05),** after #124 and #125 were deployed: `exp-20261205T183406Z-c6c8`,
  Enter at :06. The incident was on screen from T+9:44, its diagnosis stored about 27 s later citing the read
  throttling (1 Bedrock call), and it closed at T+19:43.
- **Demo day (2026-12-07).** The healthy check at 14:50 UTC; six dry-run takes from 15:30 to 22:46 UTC, the last
  stopped with `drive.sh abort` during its recovery, after its incident had closed; then the demo,
  `exp-20261207T230824Z-4838`, Enter at 23:08:24 UTC, about two minutes before the presentation began. One
  `DATABASE_THROTTLING` incident, Product affected: on screen from T+9:26, its first diagnosis stored at T+9:49 and
  asked for again once the throttled reads showed (T+10:40; 2 Bedrock calls, self-check passed, AI severity High),
  closed at T+19:26. Every completed take that day passed `live_check`, and every take's incident named Product
  alone.
