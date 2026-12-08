# Operations: access, deploying and tests

How to get AWS access, deploy each stack, and run every test suite. Running a live experiment is in
[SIMULATOR_INTERFACE.md](SIMULATOR_INTERFACE.md) and [DATASET.md](DATASET.md) ("The runner host"); running the demo,
and tearing everything down after the course, is in [DEMO_RUNBOOK.md](DEMO_RUNBOOK.md).

## AWS access

The account (us-east-2) is reached through IAM Identity Center. Once per person:

1. **Accept the invitation** in the email, set a password and enroll MFA. You land on the access portal, a URL like
   `https://d-xxxxxxxxxx.awsapps.com/start`: sign in only there, never at a console sign-in page.
2. **Install** the AWS CLI and Python 3; to build stacks, also the SAM CLI and Docker.
3. **Connect the CLI** with `aws configure sso`: the SSO start URL is the portal's (it ends in `/start`), the SSO
   region and default region are `us-east-2`, the output `json`, and the profile name short (`dev` below).
4. **Check it:** `aws sts get-caller-identity --profile dev` shows an ARN containing `AWSReservedSSO`, never ending in
   `:root`. When a command later fails on an expired token, `aws sso login --profile dev`.

The profiles these documents use:

| Profile | What it is | Used for |
|---|---|---|
| `dev` | The team's `AnomalyPulseDeveloper` permission set (PowerUserAccess) | Reading telemetry and results, driving the runner with `drive.sh`, live checks |
| `admin` | Administrator access | Deploying a stack that creates IAM roles; creating or deleting the runner |
| `sim` | Assumes `anomalypulse-simulator` | The simulator; the runner host has its own `sim` profile, from its instance role |
| `ml` | Assumes `anomalypulse-trainer` | The training launcher, `python -m ml.launch` |

`sim` and `ml` are role profiles on top of your SSO profile, in `~/.aws/config`:

```ini
[profile sim]
role_arn = <the value of /anomalypulse/simulator/role-arn in SSM>
source_profile = dev
region = us-east-2

[profile ml]
role_arn = <the value of /anomalypulse/ml/trainer-role-arn in SSM>
source_profile = dev
region = us-east-2
```

`aws sts get-caller-identity --profile sim` should show `assumed-role/anomalypulse-simulator`, and `--profile ml`
`assumed-role/anomalypulse-trainer`. A role session lasts an hour and renews itself.

## Deploying

- **Deploy only from `main`, or from a branch up to date with it.** A deploy replaces the whole stack with that
  branch's template and code, so an older branch rolls back whatever it lacks.
- **Each stack:** `cd AnomalyPulse/infra/<stack> && sam build && AWS_PROFILE=admin sam deploy`. `admin`, because every
  stack creates IAM roles. Each folder's `samconfig.toml` holds the stack name, region and capabilities.
- **"No changes to deploy" exits with an error, and it is a pass:** the stack already matches the code.

| Stack | Folder | What it holds | Notes |
|---|---|---|---|
| `anomalypulse-shared` | `infra/shared/` | The API and the four services, the tables, their roles, the telemetry layer, the telemetry bucket, the shipper, the metrics extractor and the SSM parameters ([APPLICATION.md](APPLICATION.md)) | `sam build` also builds the telemetry layer (its `Makefile`) and the shipper |
| `anomalypulse-runner` | `infra/runner/template.yaml` | The runner host | Created once with `aws cloudformation deploy` ([DATASET.md](DATASET.md), "The runner host"). **Never update it:** an update re-resolves its AMI and replaces the instance |
| `anomalypulse-runner-idle-stop` | `infra/runner/idle-stop.yaml` | The alarm that stops an idle runner | Created once with `aws cloudformation deploy` |
| `anomalypulse-pipeline` | `infra/pipeline/` | The live pipeline and the Incidents table ([PIPELINE.md](PIPELINE.md)) | Builds in the source folders: the window builder's `Makefile` packages `features/` and the parts of `simulator/` the Feature/Label Boundary guard needs. After a deploy that creates the schedule rule, check the second its runs start at (PIPELINE.md, "When a minute's window is ready") |
| `anomalypulse-ml` | `infra/ml/` | The model bucket, the training image's ECR copy, the SageMaker roles and the Diagnosis Lambda, a container image ([ML_INFERENCE.md](ML_INFERENCE.md)) | Needs Docker. Promote the models before deploying the Lambda ([LIVE_DIAGNOSIS.md](LIVE_DIAGNOSIS.md), "Deploying"). Not rebuilt since the test set: a rebuild would take a newer base image than the one the test set evaluated |
| `anomalypulse-genai` | `infra/genai/` | The explanation Lambda ([DIAGNOSIS_CONTRACT.md](DIAGNOSIS_CONTRACT.md)) | Its `Makefile` bundles `anthropic[bedrock]` (1.x) as arm64 Linux wheels, with boto3 and botocore pinned |
| `anomalypulse-incidents` | `infra/incidents/` | The incident store ([INCIDENT_STORE.md](INCIDENT_STORE.md)) | Builds in the source folder: the `Makefile` in `incidents/` bundles `genai/` and `ml/diagnosis/incident.py` |
| `anomalypulse-dashboard` | `infra/dashboard/` | The dashboard read API ([DASHBOARD_CONTRACT.md](DASHBOARD_CONTRACT.md)) | `dashboard/Makefile` bundles the incident store's `record.py` and the modules it imports. Live by default; `sam deploy --parameter-overrides DashboardSource=mock` serves the mock scenarios |

**Order.** Each stack reads the ones before it through SSM or the pipeline bus, so a new account deploys `shared`,
the runner, `pipeline`, `ml`, `genai`, `incidents`, then `dashboard`. Redeploying the running system goes `shared`,
`genai`, `pipeline`, `incidents`, `dashboard`, and leaves `ml` alone (why: [Decisions/DEMO.md](../Decisions/DEMO.md)).

Check the explanation Lambda after a deploy with one sample (about 3¢ of Bedrock):

```bash
aws lambda invoke --function-name anomalypulse-explain --cli-binary-format raw-in-base64-out \
  --payload file://AnomalyPulse/genai/samples/dependency_failure.json reply.json --profile dev
```

## Running the tests

No test reaches AWS or needs credentials. Each folder's `requirements.txt` holds only what its Lambda needs at run
time (boto3 comes with the Lambda runtime), so tests install `requirements-dev.txt` where there is one.

| Suite | From | Command |
|---|---|---|
| Each service | `AnomalyPulse/services/<service>` | `pip install -r requirements-dev.txt && python -m pytest` |
| The telemetry layer | `AnomalyPulse/layers/telemetry` | `pip install -r requirements.txt pytest && python -m pytest` |
| The shipper, the metrics extractor | `AnomalyPulse/infra/shared/shipper`, `…/metrics_extractor` | `python -m pytest` |
| The simulator | `AnomalyPulse/simulator` | `pip install -r requirements-dev.txt && python -m pytest` |
| Labels, features, cost | `AnomalyPulse` | `python -m pytest labels features cost` |
| The models | `AnomalyPulse` | `pip install -r ml/requirements-image.txt && python -m pytest ml` (the training image's libraries; without scikit-learn these tests skip) |
| The explanation layer | `AnomalyPulse` | `pip install -r genai/requirements.txt pytest && python -m pytest genai` |
| The incident store | `AnomalyPulse` | `python -m pytest incidents` |
| Each pipeline Lambda | `AnomalyPulse/pipeline/<lambda>` | `pip install -r requirements-dev.txt && python -m pytest` (one folder at a time: all three test files are named `test_handler.py`) |
| The dashboard read API | `AnomalyPulse/dashboard` | `python -m pytest` |
| The report figures | `AnomalyPulse` | `pip install -r report/requirements.txt && python -m pytest report` |
| The console | `AnomalyPulse/console` | `npm test` (Node 20 or later) |

**Tests that read documents.** `features/test_document_columns.py` fails unless [FEATURE_MATRIX.md](FEATURE_MATRIX.md)
is exactly what the code generates (`python -m features.document_columns` rewrites it), and `genai/test_genai.py` reads
its column table. `dashboard/test_mock_source.py` checks the mock against the JSON under "Example" in
[DASHBOARD_CONTRACT.md](DASHBOARD_CONTRACT.md). `ml/test_train_guard.py` checks the training guard's date against the
`v1-val` row of [TRAINING_SET.md](TRAINING_SET.md)'s Status table.
