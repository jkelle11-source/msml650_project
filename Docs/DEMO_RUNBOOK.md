# AnomalyPulse Live Demo Runbook (M10-1)

How to drive the live demo from a presenter's laptop: the checks before it, the one command that runs the
injected incident, what the console shows minute by minute, how to reset or stop a take, and what to do when
something goes wrong. Written so a presenter who didn't build the system can drive it with the `dev` profile.
Every command and time below was run and measured on the deployed stack: on 2026-11-26, by Linu driving from this
runbook alone on 2026-12-01, in Rachel's two recording takes on 2026-12-04 and 05, and in a dry run on
2026-12-05 ("Evidence", at the end).

The slot is 15 minutes for the slides and the demo together, so the demo's live part is one injected incident,
**database throttling** (§15 Part 2), started 3 minutes before the slot. The **cascading failure** (§15 Part 4)
is shown from Rachel's recording of the same system (M10-2). The traffic comes from the runner host, an EC2
instance in AWS; the laptop only sends it commands through `AnomalyPulse/infra/runner/drive.sh` and shows the
console.

## Rules that always hold

| Rule | Why |
|---|---|
| **All traffic from the runner, through `drive.sh`.** Never run the simulator on a laptop. | With laptop traffic the detector flagged about half of the healthy minutes ([`DETECTION.md`](DETECTION.md), "Where live traffic comes from"). |
| **Never pass `--mix`.** | In another endpoint mix the detector flagged every healthy minute ([`TEST_SET_RESULTS.md`](TEST_SET_RESULTS.md)). |
| **Never press Ctrl-C in a run's tmux session.** Stop a run with `bash drive.sh abort <session>`. | Ctrl-C leaves the experiment lock held, and the next run is refused ("Stopping a take early"). |
| **One run at a time.** | The experiment lock refuses a second run while one is going. |
| **Traffic at least 6 minutes before the healthy segment, and about 6 minutes after a fault before calling the system healthy.** | The detector looks back over earlier minutes, so for a few minutes it still sees the idle time or the fault ([`PIPELINE.md`](PIPELINE.md), "On the minutes only the live path scores"). The console doesn't show the detector's flags, and no warm-up minute opened an incident in any rehearsal run (2026-11-26 to 12-05), so the healthy console tour can come sooner (§3). |
| **Keep each run's 5 minutes of recovery traffic** (the default; don't pass a shorter `--recovery`). | An incident closes only when later minutes arrive. With no traffic, it stays on screen ([`INCIDENT_STORE.md`](INCIDENT_STORE.md), "When an incident closes"). |
| **Never deploy or update the `anomalypulse-runner` stack.** | It would replace the instance every experiment ran on ([`DATASET.md`](DATASET.md), "The runner host"). |
| **Stop the runner when you're done.** | It costs money while it runs. |

## 1. Before demo day (once per laptop)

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
   ([`console/README.md`](../AnomalyPulse/console/README.md)). M10-2 adds a recorded run as the other fallback.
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

## 2. Demo day: before the demo

Start about an hour before the slot: the healthy check, and the 5 minutes before it can be checked, have to end
before Enter at 3 minutes before the slot. Open two terminals. **Terminal 1** runs every `drive.sh` and `aws`
command, from `AnomalyPulse/infra/runner` after `export AWS_PROFILE=dev`. **Terminal 2** serves the console.

| Step | Command | Expect |
|---|---|---|
| 1. Log in (1 min) | `aws sso login --profile dev` | The browser says you're logged in. Log in again if the demo ends more than 8 hours later |
| 2. Nothing else is running (seconds) | `bash drive.sh status` | `stopped` and `lock: free`. If the lock is held, someone's run is going: find out whose before starting anything |
| 3. The models are M9's (seconds) | `aws ssm get-parameter --name /anomalypulse/ml/models/incident_type --query Parameter.Version --output text` and the same for `/anomalypulse/ml/models/anomaly_iforest` | `2`, then `1`. Anything else means a model was promoted since M9, which changes predictions without any deploy: stop and tell Jake |
| 4. The console (1 min) | In terminal 2: `cd AnomalyPulse/console && npm start` (without Node: `python3 -m http.server 4173 --bind 127.0.0.1`), then open <http://127.0.0.1:4173>, with no `?source=mock` in the address | **System healthy**, 0 active incidents |
| 5. The budget | Jake: no `anomalypulse-daily` alert email today | If one came, talk to Jake before running anything |
| 6. Start the runner (1–2 min) | `bash drive.sh start` | `running, and taking commands` |
| 7. Check out `main` there (1 min) | `bash drive.sh setup main` | Ends with `checkout: <commit> (main)`. If the simulator changed on `main` since the last dry run, tell Jake |
| 8. Healthy check, M10-6 (23 min, then 5 to check it) | below | Passes |
| 9. Just before the take (seconds) | `bash drive.sh status` | `running`. If it says `stopped` (the idle stop turns it off after an hour without traffic), run `bash drive.sh start`: it comes back as the same instance |
| 10. The take (§3) | At 3 minutes before the slot, with the clock's seconds at :00–:15, press Enter on §3's command | `started tmux session demo` |

**The healthy check** sends 6 minutes of warm-up, 15 minutes of healthy traffic and 2 of recovery:

```bash
bash drive.sh run health start-incident --type noop --duration 900 --baseline 360 --recovery 120 \
    --created-by m10-health-check
bash drive.sh log health        # at the end: "<experiment_id> COMPLETED", then "exit 0"
```

- **Pass:** no incident opens at any point (the console's active incidents stays 0), the log ends `exit 0`, and
  5 minutes after the run ends, `live_check` prints `PASS` for it (§5, "Check each run").
- **Record the detector's flagged share** (M10-6): in CloudWatch Logs Insights, on
  `/aws/lambda/anomalypulse-diagnosis` over the run's time range, run
  `fields window_start, anomalous, label, incident_type | filter event = "diagnosis" | sort window_start asc`, then
  count `anomalous = 1` over the 16 full minutes after the warm-up (from the first full minute after T+6 to the
  last full minute of the run). Above 10% doesn't fail the check, but the classifier is then the only safeguard
  that day: tell the team.
- **Fail** (an incident opens): don't present live. Use the fallback and tell Jake. Never change the detector's
  cut-off to get past it.

## 3. The demo take

**On demo day: database throttling only,** with 8 minutes of fault (`--duration 480`, M10-2), so that the
incident is on screen for the second half of the slot. Press Enter **3 minutes before the slot starts**, when the
clock's seconds read **:00 to :15**: for a slot at 2:00:00 pm, between **1:57:00 and 1:57:15** ("Timing to plan
the narration around" says why):

```bash
bash drive.sh run demo start-incident --type db-throttling --intensity 0.7 --band 3.5 4.5 --duration 480 \
    --baseline 360 --created-by m10-demo
```

It prints `started tmux session demo`, then the run's experiment id (`exp-... DATABASE_THROTTLING`) and its
workload (20 requests a second, the default mix). The run takes 19 minutes: 6 of warm-up, 8 of fault, 5 of
recovery. There is nothing more to type until it ends. To see how far it has got at any time, run
`bash drive.sh log demo`: it only reads the log, so it is safe while the run goes.

**What happens, what the console shows, and what to show.** T is when you pressed Enter. The slot times assume
the slot starts on the minute and Enter was pressed at :00–:15 three minutes before it: anywhere in those 15
seconds, the console's times don't move, because the pipeline works in whole clock minutes. Measured in the
2026-12-05 dry run (Enter at :06) and Rachel's two takes with `--duration 480` (2026-12-04 and 05).

| Time | Slot | What happens | What the console shows | What to show |
|---|---|---|---|---|
| T+0 | −3:00 | Warm-up traffic starts | Healthy. The newest minute on the console is always about 2 minutes behind the clock | |
| T+2 | −1:00 | | The first numbers: about 1,150–1,270 requests a minute, 0% errors, p95 about 10–17 ms | |
| T+3 | 0:00 | The slot starts | Healthy | Rachel's slides and the healthy tour (§15 Part 1), all done **by slot 4:30** |
| T+6:00 | 3:00 | Database throttling starts on the Products table | Still healthy, until about slot 4:45 (the console is 2 minutes behind) | |
| T+7:45 | 4:45 | | Product turns **Degraded**: p95 about 3.2 s, errors 0–4%. Throttled reads are retried, so most are slow rather than failed | |
| T+9:35 to T+9:50 | 6:50 | The incident opens (T+9:44 in the 2026-12-05 dry run) | **Database throttling detected**, about 99–100% confidence, Product affected, AI severity pending | Linu's live tour can start: the Overview, then the incident |
| T+10:00 to T+10:40 | 7:15 to 7:40 | Bedrock's diagnosis is stored, 25–50 s after the incident opens | AI severity, the AI diagnosis page and the ground-truth match. The console reads every 15 seconds, so all on screen by about slot 7:55 | The AI diagnosis and ground-truth pages |
| T+14:00 | 11:00 | The throttling ends | Product healthy again on the Overview from about slot 13:00 to 13:45; the incident stays open | |
| T+19:00 | 16:00 | The run ends, after the slot | | |
| T+19:35 to T+19:50 | 16:50 | The incident closes, after the slot (T+19:43 in the dry run) | **No active incident** | |

If no incident has opened by **T+12 (slot 9:00)**, switch to the recording rather than wait (M10-2's rule).

**Timing to plan the narration around:**

- **Press Enter when the clock's seconds read :00 to :15.** The fault starts exactly 6 minutes after Enter, at the
  same second of the minute, and the injector first spends the table's burst capacity (about 30 seconds of fast
  traffic) before reads are throttled. What the fault's first, partial minute holds decides what happens:

  | Enter at | The first minute | Measured |
  |---|---|---|
  | **:00 to :15** | 45 seconds or more of fault, throttled reads included. It counts, and the first diagnosis cites the throttling | 2026-12-05 dry run (:06): incident T+9:44, diagnosis citing Products' read throttling, 1 Bedrock call |
  | About :20 to :40 | 20–40 seconds of fault, mostly the burst. It counts, but without throttled reads, so the first diagnosis was weak (2026-12-01 and 05). Since #124 and #125 it names Products and is asked for again a minute later once the throttled reads show; that path hasn't run live yet | 2026-11-26 (:39), 12-01 (:31) and 12-05 (:35): incident T+9:09 to T+9:17 |
  | :45 or later | Under about 20 seconds of fault. It doesn't count, so everything is a minute later | 2026-12-04 (:46): incident T+10:03 |

- **The healthy tour (§15 Part 1)** is live from about slot −1:00 to 4:30. The fault starts at slot 3:00, during
  or just after Rachel's part, but the console shows it only from about 4:45: it shows the minute about 2 minutes
  ago, so don't say nothing is wrong right now.
- **The incident, AI diagnosis, ground-truth and timeline pages show the incident from about slot 6:50** (the
  diagnosis from about 7:40, 7:55 at the latest) **to the end of the slot**: it closes at about slot 16:50. The Overview shows Product
  healthy again from about slot 13:00, while the incident is still open.
- **The detector also flags minutes the classifier calls normal:** the first minutes after idle time, the 2–3
  minutes after a fault, a fault's first partial minute, a run's last partial minute, and now and then a lone
  minute. They never open an incident, because a minute counts only when the detector flags it *and* the
  classifier names a fault: the classifier is the safeguard. The console doesn't show these flags.

### The slot schedule

Who speaks when, against what the console shows. Fill in each part's length as it settles in rehearsal. Two
limits come from the console, not the speakers:

- **Rachel's healthy tour ends by slot 4:30.** Product turns Degraded at about 4:45.
- **Linu starts at slot 7:00 or later,** when the incident is on screen, and reaches the AI diagnosis page after
  about 7:55, the latest the diagnosis has landed. Going Overview → incident → AI diagnosis → ground truth
  follows the order things appear.

| Slot | Who | What | Length | The console then |
|---|---|---|---|---|
| 0:00–2:30 | Rachel | Slides 1–4 | 2:30 | Healthy |
| 2:30–3:30 | Rachel | The healthy console tour, every tab (the incident, AI diagnosis, ground-truth and timeline tabs show their empty states) | 1:00 | Healthy. The fault starts at 3:00, not on screen yet |
| 3:30– | Jake | Slides 5–6 | | Product turns Degraded at about 4:45 |
| | Melisa | Slides 7–8 | 2:30–3:00 | The incident opens at about 6:50 |
| | Josh | Slides 9–10 | 2:00 | The diagnosis lands at about 7:15 to 7:40 |
| | Linu | Slide 11: the live incident tour | | Incident open, diagnosis in. Start at 7:00 or later |
| | | The cascade from the recording (optional) | | |
| | | Slides 12–13 | | Product healthy again on the Overview from about 13:00 |
| 15:00 | | The slot ends | | The incident stays open until about 16:50 |

The tour can go anywhere in Rachel's part, as long as it ends by slot 4:30; the table puts it last. With the
lengths so far, Linu starts at 8:00–8:30 plus Jake's part, and her tour, the cascade and slides 12–13 share the
rest of the 15 minutes. If time runs short, the cascade is the part to drop.

### The recording take: both incidents

M10-2's fallback recording (Rachel, 2026-12-05; the link is on #40) carries the cascade, because a live cascade
would open after the slot ends. To rehearse both incidents, or make a new recording, chain the cascade straight
after the throttling: its own warm-up is only 5 minutes, and the first run's recovery traffic covers the rest.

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
| T+29:15 | The incident's type changes | **Cascading failure detected**, all four services affected, then its AI severity once the new diagnosis is stored (High in all four cascades so far) |
| T+34:00 | All the cascade's faults end | |
| T+39:00 | The cascade's run ends | |
| T+40:15 to T+41:00 | The incident closes | **No active incident**, all services healthy |

About the cascade:

- **It reads "Traffic spike detected" for about a minute** before it turns into "Cascading failure detected".
  Say so on stage, or wait for the change before showing it.
- **The minute just after the cascade's faults end can be classified as one of its faults** (database throttling,
  at 52% confidence, on 2026-12-01). That minute is healthy, but some of the models' inputs average the last
  3 minutes, which still hold the cascade. The minute joins the open incident without changing its type, so the
  console keeps showing "Cascading failure detected", and the incident closes a minute later than it otherwise
  would. The cascades on 2026-11-08 and 2026-11-26 did the same.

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

After an abort, the console keeps showing **Incident active** while the system is idle. The incident closes
within about 4 minutes of the next take's traffic starting (allow 5), recorded with its real end time, so start
the next take at least 5 minutes before you need a healthy console.

Why not Ctrl-C: in the tmux session, Ctrl-C also stops the program writing the run's log. The simulator then
fails on its first message while winding down, before it releases the lock, and every new run is refused until
5 minutes after the stopped run's planned end. `abort` interrupts only the simulator (`drive.sh`, "Why `abort`").

**Retakes.** Give each one a new session name, so its log stays separate:

- **The demo take again:** the same command, as `bash drive.sh run demo2 ...`.
- **Both incidents:** the recording take's command (§3).
- **Only the cascade:** put a 2-minute run with no fault in front of it, so the traffic runs 7 minutes before the
  spike. This one has been checked with `--dry-run` only: try it in a dry run (M10-6) before relying on it.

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
| No incident by T+12 (slot 9:00) | Detection didn't fire | Switch to the recording rather than wait |
| Anything else going wrong live | | Switch to the fallback (`?source=mock`, or M10-2's recording). Let the run finish on its own: there is nothing to clean up |

## 5. After the demo

```bash
bash drive.sh log demo          # wait for "exit 0", or abort the run
bash drive.sh status            # lock: free, tmux: none
bash drive.sh stop              # "stopped"
```

If the runner is left on, the idle stop stops it an hour after the traffic ends.

**Check each run** at least 5 minutes after it ends: after every healthy check and every dry run, and after the
demo for the record. The runner can be stopped already: the check only reads AWS. `bash drive.sh log demo 40`
lists each run's experiment id, on the lines ending `COMPLETED`. Then, from terminal 1, for each id:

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
| One Bedrock diagnosis | About $0.035; 1 to 5 per incident (usually 1 for the database throttling, and 2 when its first diagnosis fails the self-check and is asked for again; 2 for the cascade) |
| The runner while it is on | About $0.07 an hour |
| The healthy check | About $0.50 |
| A take at its worst | About $1.30 |
| Two dry runs and the demo, each with its healthy check | About $5.40 |

**What keeps a take cheap is that everything is bounded before it starts**, not the budget alerts:

- Every run has a fixed length (19 minutes for the demo take, 20 for a cascade), and the lock allows only one at a
  time. A cascade is
  cut off at 30 minutes whatever its spec says (`cascade.MAX_RUN_S`).
- Bedrock is called 1 to 5 times per incident, and the incident store handles one minute at a time (reserved
  concurrency 1), so a burst of minutes can't fan out into a burst of calls.
- The runner's idle stop stops it after an hour without traffic.
- **Budgets are a tripwire, not a cap.** `anomalypulse-daily` emails when a UTC day's actual cost passes $5, and
  the monthly `Student` budget alerts against $100. AWS reports costs hours late, so an alert comes after the
  money is spent: it catches a forgotten runner or a runaway day, not a take.
- No capacity caps were added to the shop (decided 2026-11-25), so the demo runs on the same system M9 evaluated.

## 7. For the owner: redeploying (Jake, `admin`)

Presenters skip this. The live stacks match `main` as of 2026-11-26 (`5fac754`). **Don't deploy anything between
the last passing dry run and the demo.**

- **Order:** `shared`, `genai`, `pipeline`, `incidents`, `dashboard`, because later stacks read earlier ones'
  SSM parameters. Each one: `cd AnomalyPulse/infra/<stack> && sam build && AWS_PROFILE=admin sam deploy`
  (README, "Deploying the stack").
- **"No changes to deploy" exits with an error, and it is a pass:** the stack already matches the code.
- **Don't rebuild `ml`.** The Diagnosis image builds on `public.ecr.aws/lambda/python:3.13`, which AWS rebuilt on
  2026-11-24, after ours was pushed (2026-11-06). A rebuild would change the image M9 evaluated, and it needs
  Docker.
- **The explanation Lambda's boto3 and botocore are pinned** (`genai/requirements.txt`, PR #120), so its package
  doesn't change with the build day.
- **After a pipeline deploy that creates the schedule rule,** check the second the window builder starts at
  ([`PIPELINE.md`](PIPELINE.md), "When a minute's window is ready"). It was :45 on 2026-11-26.

## 8. Teardown after the course (Jake, `admin`)

The idle cost runs until this is done.

1. The runner: `aws cloudformation delete-stack --stack-name anomalypulse-runner --profile admin`, then the same
   for `anomalypulse-runner-idle-stop`.
2. The application stacks, newest first: `anomalypulse-dashboard`, `anomalypulse-incidents`,
   `anomalypulse-pipeline`, `anomalypulse-genai`, `anomalypulse-ml`, `anomalypulse-shared`. Empty the telemetry
   bucket before deleting `anomalypulse-shared`, or the delete fails. It holds the datasets and every manifest:
   copy what you want to keep first.
3. Kept when their stacks are deleted, so delete them by hand: the Incidents table (from `pipeline`), the ML model
   bucket (versioned: delete every version) and the training-image ECR repository (both from `ml`).
4. SAM's own artifacts: the `aws-sam-cli-managed-default` stack's bucket, and the companion stack holding the
   Diagnosis image's repository (`resolve_image_repos`).
5. The `anomalypulse-daily` budget. Keep the monthly one until the last bill arrives.

## Evidence

**Fresh deploy (2026-11-26).** `main` at `5fac754` redeployed onto the existing stacks in the order above: only `genai`
changed (the boto3 pin); the others reported no changes. All six templates and their parameters matched `main`,
and the window builder still started at :45.

**Healthy baseline** (§15 Part 1), `exp-20261126T041940Z-ec74`: a run with no fault, 04:19:40 to 04:42:40 UTC, from
the runner at `5fac754`. No incident and no Bedrock call (`incidents.live_check` passed); the classifier said
`NORMAL` on all 23 minutes; the detector flagged 0 of the 16 full minutes after the warm-up. Over those minutes:
1,192 requests a minute (median; 1,156 to 1,273), 0% errors, p95 13.4 ms (median; 9.7 to 17.1). The console at
04:33 UTC (1,217 requests a minute, 0%, 11 ms, 0 incidents) matched the health file exactly:
[`images/m10-1/M10-1_Healthy_Baseline.png`](images/m10-1/M10-1_Healthy_Baseline.png). The plan's example was
0.4% errors and 170 ms; the deployed system is faster and had no errors.

**Reset between takes**, driven with `dev` from a laptop (`--created-by m10-reset-drill`):

| Run | What it showed |
|---|---|
| `exp-20261126T171715Z-43d6`: the database throttling, aborted 3 min 50 s into the fault | `drive.sh abort` on the runner: `ABORTED`, exit 130, lock free, no fault-config items left. Its incident stayed open while idle, then closed at 17:35:48 UTC, from the next run's first window (about 4 minutes after that run started), with its end at 17:28, the abort's minute |
| `exp-20261126T173139Z-af48`: the database throttling, started right after | `live_check` passed: one incident, `DATABASE_THROTTLING`, opened 17:41:28 and closed 17:47:49 UTC, 1 Bedrock call, detection 189 s |
| `exp-20261126T174740Z-2207`: the cascade, chained after it | `live_check` passed: one incident, opened as `TRAFFIC_SPIKE` at 17:56:50, `CASCADING_FAILURE` from about 17:57:50, closed 18:08:49 UTC, 2 Bedrock calls, detection 250 s |

The runner was stopped at 18:13 UTC with the lock free.

**A non-owner drives the demo (2026-12-01).** Linu drove the whole demo from this runbook alone, with `dev` from
Linu's own laptop: §2's checks and healthy check, §3's take and §5's stop. Each run was checked afterwards with
`live_check`, run independently:

| Run | What it showed |
|---|---|
| `exp-20261201T144850Z-50fd`: the healthy check, 14:48:50 to 15:11:50 UTC | `live_check` passed: no incident, no Bedrock call. The classifier said `NORMAL` on all 23 minutes; the detector flagged 0 of the 16 full minutes after the warm-up (only 14:49, 14:50 and the last, partial minute) |
| `exp-20261201T151531Z-ca3a`: the database throttling | `live_check` passed: one incident, `DATABASE_THROTTLING`, 15:21 to 15:27 UTC, Product and Cart affected, 1 Bedrock call, detection 197 s |
| `exp-20261201T153132Z-6eb6`: the cascade, chained after it | `live_check` passed: one incident, `TRAFFIC_SPIKE` for its first minute, then `CASCADING_FAILURE`, 15:37 to 15:48 UTC, 2 Bedrock calls, detection 258 s. The 15:47 minute, after the faults ended, was classified as database throttling and counted ("Timing to plan the narration around") |

The incidents opened and closed within about a minute of the 2026-11-26 takes. The runner was stopped at 15:57 UTC
with the lock free. What Linu found unclear or missing is folded into this runbook: the console in a second
terminal, the time each step takes, what to show when, checking progress during a take, the two notes on the
classifier and the detector, and checking each run afterwards.

**The demo-day take and the recording (2026-12-04 and 05).** The 15-minute slot led M10-2 to a throttling-only
demo take with `--duration 480`, started 6 minutes before the slot, and a recording that carries the cascade.
Rachel ran the recording take twice, each chained throttling and cascade after a healthy check, and every run
passed `live_check`, run independently:

| Run | What it showed |
|---|---|
| `exp-20261204T185546Z-638c`: the throttling, Enter at 18:55:46 UTC | One `DATABASE_THROTTLING` incident, 19:02 to 19:10 UTC (the fault's first minute held 14 s of fault and didn't count). On screen from T+10:03, diagnosis by T+10:39 (1 Bedrock call), closed T+19:03. Product affected, AI severity High |
| `exp-20261204T191447Z-0076`: the cascade, chained after it | One incident, `TRAFFIC_SPIKE` from T+28:04, then `CASCADING_FAILURE`; closed T+41:02, 2 Bedrock calls, AI severity High. The screen recording came out mostly black, so it was retaken |
| `exp-20261205T014300Z-a16b`: the healthy check before the retake | No incident, no Bedrock call |
| `exp-20261205T021335Z-0fa0`: the throttling, Enter at 02:13:35 UTC | One `DATABASE_THROTTLING` incident, 02:19 to 02:28 UTC. On screen from T+9:14, AI severity (Low) by T+10:15; its first diagnosis failed the self-check and was asked for again (2 Bedrock calls). Closed T+19:14. Product and Payment affected |
| `exp-20261205T023236Z-0cf4`: the cascade, chained after it | One incident, `TRAFFIC_SPIKE` from T+28:16, `CASCADING_FAILURE` by T+29:21; closed T+40:13, 2 Bedrock calls, AI severity High. The screen recording of this retake, both runs, is the fallback (37:42 long) |

**The dry run on demo-day settings (2026-12-05),** after #124 and #125 were deployed, driven with `dev` from a
laptop. Both runs passed `live_check`. The team then moved Enter to 3 minutes before the slot, so that Rachel's
healthy tour and Linu's live tour both fall where the console shows them (§3, "The slot schedule").

| Run | What it showed |
|---|---|
| `exp-20261205T180443Z-2f41`: the healthy check | No incident, no Bedrock call. The detector flagged 3 of the 16 full minutes after the warm-up (19%), so the classifier was that day's only safeguard |
| `exp-20261205T183406Z-c6c8`: the throttling, Enter at 18:34:06 UTC | One `DATABASE_THROTTLING` incident, 18:40 to 18:49 UTC, Product affected, confidence 0.84 by the close. The fault's first minute (54 s of it) already showed Product at p95 3.2 s with 2,733 throttled reads, so it counted and the first diagnosis cited the read throttling (AI severity High, self-check passed, 1 Bedrock call). On screen from T+9:44, diagnosis stored about 27 s later, closed T+19:43 |
