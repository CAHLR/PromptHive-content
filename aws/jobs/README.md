# Step 3a: durable difficulty scoring in AWS

> Current integration: the deployed worker confirms difficulty-event logging in the existing lab Firestore project. The shared instructor login protects job submission/status through the HTTPS gateway; authors no longer need AWS credentials in HTTPS mode. See [HTTPS access](../access/README.md).

This implementation is opt-in. The development jobs stack and updated short API
are deployed in `us-west-1`; one real scoring test has completed successfully.
The existing short API deployment continues to serve Step 2 traffic. Course
Materials and Mongo-backed features still need their own migration; do not shut
those backends down.

## What runs where

The local authoring UI submits a small request through its existing IAM signing
proxy. The short API stores an immutable request in private S3, submits one AWS
Batch job, and returns immediately. AWS Batch starts a Fargate container containing
PromptHive's existing Python scoring engine and R/mirt. That container saves
progress and the original result schema to S3. The UI polls; it never holds a
Flask/Lambda request open for scoring. No campus machine executes this job.

Batch/Fargate is used because the existing calibration has runs exceeding Lambda's
15-minute maximum. See [AWS Batch Fargate job configuration](https://docs.aws.amazon.com/batch/latest/userguide/create-job-definition-Fargate.html).
No SQS, Step Functions, new user accounts, or database are required for this slice.

- `POST /api/jobs/difficulty/<32-lowercase-hex-id>`: submit/reconnect, HTTP 202.
- `GET /api/jobs/difficulty/<id>`: queued/running/submission_uncertain/succeeded/failed/unknown.
- Input: `{kind: "score" | "calibrate", questions, nRespondents?, difficultyFilter?}`.
- Success: `{id, status: "succeeded", result: <existing score/calibration payload>}`.
- Storage: `difficulty/<id>/{input,submission,execution,progress,result}.json`.
- Request IDs are validated and fingerprinted. Conditional S3 creation prevents
  duplicate submissions. A lost Batch response is reconciled by exact job name;
  it is never silently retried. The original queue/definition are saved so an
  image/definition upgrade does not invalidate an in-flight job.
- A conditional execution marker prevents accidentally replaying a started job.
  Batch attempts are set to one. Interrupted paid calls are not automatically
  repeated. A confirmed failed job can be retried with a new ID after explicit
  confirmation in the UI. An uncertain submission needs reconciliation first.
- A Batch success without a valid saved result is a failure, never a fabricated
  scoring success. Provider errors/credentials are not returned to the browser.

Current inputs/results expire after 30 days; older S3 versions remain for up to
30 additional days. Logs expire after 14 days. Batch's own completed-job
history is shorter-lived. Completed worker results remain in S3 independently;
if a task is terminated before saving a result, polling records its terminal
failure. If nobody polls before Batch history expires, status honestly reports
unknown and requires investigation. These are pilot retention limits, not an
indefinite archival guarantee.

Browser refresh does not cancel a job. The browser saves only the job ID keyed to
a hash of the request and API target. Repeating the **same scoring request**
reconnects to the saved job. It does not automatically restore the entire authoring
screen or save unsent/generated questions across refresh. Other devices can
retrieve a known ID through the IAM API. This pilot shares one workspace among
authorized lab authors; it does not implement per-author record isolation.

## Resources and bounds

`template.yaml` creates a PromptHive-owned private/versioned S3 bucket, Batch
queue/compute environment/job definition, task roles, logs, and a small VPC with
one public subnet and no inbound access. Tasks use public IPs for HTTPS egress to
ECR, logs, S3, Secrets Manager and OpenAI. There is no NAT gateway, load balancer,
or continuously running compute. Public IPv4/container charges apply while tasks
run. The template requests 2 vCPU/4 GiB per task and caps compute at 2 vCPU (one
scoring task at a time), with a two-hour execution timeout and no automatic retry.

The worker role can read/write only the job prefix and read the supplied existing
PromptHive secret. Its execution role pulls images/writes logs. The API receives
only job-prefix S3 access, submission to the configured queue/definition, and
Batch list/describe access (those read operations use `Resource: '*'`). The
API and worker also have ListBucket on this dedicated job bucket: S3 needs that
permission to return 404 for a not-yet-created result instead of misleading 403.
No access to other buckets is granted. The local
IAM invocation policy is unchanged. No OATutor resources, course-document buckets,
PDFs, manifest/course plans, or Lambda retrieval behavior are modified.

## Local verification

Use Node 22. From `frontend`:

```sh
npm run test:course-materials
npm run build
```

From `abscribe_backend`:

```sh
python -m pytest tests/test_cloud_jobs.py tests/test_serverless_api.py \
  tests/test_vision_model_filter.py tests/test_course_materials.py
# Requires Rscript + mirt/jsonlite for the existing calibration integration cases:
QUESTION_DIFFICULTY_N_RESPONDENTS=150 python -m pytest tests/test_question_difficulty.py
```

From the repository root:

```sh
docker build --platform linux/amd64 -f aws/jobs/Dockerfile \
  -t prompthive-difficulty-worker:step3 .
sam validate --lint --template-file aws/api/template.yaml --region us-west-1
cfn-lint aws/jobs/template.yaml
```

Verified locally on 2026-10-30 (Pacific):

- 141 focused backend tests passed on the host.
- 80 tests passed in the final x86 Linux worker image with deployment settings:
  28 durable-job tests (overlap with the host suite) and 52 existing calibration tests.
  Networking was disabled; model responses were mocked, while R/mirt executed real fits.
- A separate non-root run (UID 65534, 2 CPU/4 GiB, network disabled) fitted four
  synthetic response columns and produced four finite Rasch estimates.
- 57 frontend tests and the production frontend build passed using Node 22.23.2.
- Both CloudFormation templates passed cfn-lint. The rebuilt API image passed
  offline startup, disabled-job readiness, ID validation and route-boundary checks.
- Authoring and Course Materials navigation were checked in the local browser.
  The stopped legacy Course Materials API was restarted with unchanged configuration;
  its page reconnected. Its worker was not started.

The Mac host has no Rscript. Initial host calibration failures were rechecked in
the Linux image. One initial container check expected the backend's 150-respondent
setting; rerunning with the actual job-definition environment passed all checks.
No AWS resources were created/updated and no paid model requests were submitted
for this preparation. Private image IDs and evidence are recorded under the ignored
`abscribe_backend/instance/deployments/` directory. These checks do not replace the
approval-gated live deployment/test below.

The image installs R/mirt/jsonlite during build, packages only source and tracked
calibration reference assets, and runs as an unprivileged user. It excludes keys,
PDFs, run archives, local configuration, databases and node_modules. The scoring
algorithm, respondent defaults, Rasch script and output schema are reused unchanged.
The bookworm image supplies R 4.2. Current CRAN `Deriv` requires R 4.5, so the
Dockerfile pins the compatible [CRAN Deriv 4.1.6 archive](https://cran.r-project.org/src/contrib/Archive/Deriv/Deriv_4.1.6.tar.gz)
with a verified SHA-256. CMake/libuv headers are included for transitive package
builds. Installed R packages are cached during builds, then copied into the image;
no package installation occurs during paid scoring.
Use an image digest for the actual deployment. The job definition explicitly
preserves the checked local backend defaults: `gpt-4o` and a fallback of 150
respondents (an explicit request count takes precedence). Other scoring settings
use the existing code defaults; OpenAI credentials come from the same approved
PromptHive secret. Custom deployment settings must be added explicitly to the job
definition environment, never supplied by browser requests.

## Approval-gated deployment and cutover

Proposed targets: account `127859764376`, region `us-west-1`, profile
`oatutor-docs`, new jobs stack `prompthive-dev-jobs`, new private job bucket
`prompthive-dev-jobs-127859764376-us-west-1`, existing short API stack
`prompthive-dev`, existing secret `prompthive/dev/api`. Reuse the existing
PromptHive ECR repository with a distinct difficulty-worker tag/digest. The new
bucket name is an explicit deployment parameter, not an existing course-doc bucket.
No resources are created by building or testing the local code.

1. After approval, authenticate Docker to the existing PromptHive ECR repository,
   push the tested worker image under a distinct tag, and resolve its digest.
2. Deploy the jobs stack using that immutable image:

   ```sh
   aws cloudformation deploy --template-file aws/jobs/template.yaml \
     --stack-name prompthive-dev-jobs --region us-west-1 --profile oatutor-docs \
     --capabilities CAPABILITY_IAM \
     --parameter-overrides WorkerImageUri=<ECR_IMAGE_DIGEST_URI> ApiSecretArn=<EXISTING_SECRET_ARN> \
       JobDataBucketName=prompthive-dev-jobs-127859764376-us-west-1
   ```

   AWS Batch may create its standard service-linked role on first use. This
   requires the deploying operator's permission; do not weaken task roles.
3. Read `JobsBucket`, `BatchQueue`, and `BatchDefinition` outputs. Rebuild and
   redeploy the short API **preserving its existing secret and settings**, passing
   these outputs as `JobsBucket`, `BatchQueueArn`, `BatchDefinitionArn` parameters.
   Empty defaults keep jobs disabled. No IAM PassRole grant is needed by the API;
   roles are fixed in the approved Batch definition.
4. Only after deployment, set `VITE_PROMPTHIVE_JOBS_API_BASE_URL=/aws-api` in the
   ignored `frontend/.env.development.local`, keeping existing short API/proxy
   settings. Restart Vite. An unset value preserves the legacy SSE scoring path.
5. Confirm IAM rejects unsigned calls and run one approved synthetic score job;
   refresh/reconnect, verify real R scoring/result persistence and failure status.
   The prepared input is `aws/jobs/smoke-input.json`: four synthetic numeric
   questions with 20 respondents (nominally 80 model responses, plus the existing
   provider retry policy). Its answer keys were checked independently of model calls.
   No Google spreadsheet writes are required. Approve the concrete input before
   paid execution. Confirm model access for the configured defaults. A legitimate
   insufficient-variance result must retain that status; do not invent calibrated
   scores simply to make the smoke test green.

To roll back traffic, remove only `VITE_PROMPTHIVE_JOBS_API_BASE_URL` and restart
Vite. Existing cloud jobs continue and can be checked by their IDs. Disabling or
deleting the stack is not a cancellation procedure; inspect active jobs first.
Do not delete the retained job bucket or deployment images to roll back the UI.

## Remaining Step 3 work

### First live scoring verification

On 2026-10-30 (Pacific), the approved `smoke-input.json` request ran against the
development deployment: four questions, twenty simulated respondents, eighty
per-item model calls. PromptHive job `b041111a518d4752818a09946e986888` mapped to
Batch job `331973fb-9940-4083-bd6a-3dda32805b1b` using the deployed worker digest
`sha256:9ddfca63fdd7eeea31478192f2b990e7b0fcd97cb9ba3b5ad43680960a2816bb`.

The saved result reports `calibrationStatus: calibrated`: three items have
finite Rasch estimates; one remains unscored (`zero_variance`, `all_wrong`).
Three truncated model responses were recorded as missing by the existing
scoring engine. This small test verifies execution, not scoring accuracy.
Input, submission, execution, progress and result records were verified in the
private jobs bucket. Restarting the polling client and refreshing a temporary
browser harness using the actual frontend helper both recovered the same job;
Batch listed exactly one matching submission. No spreadsheet writes occurred.

The temporary harness was separate from the authoring screen and was removed
after verification. The local authoring screen now has
`VITE_PROMPTHIVE_JOBS_API_BASE_URL=/aws-api` enabled in its ignored development
configuration; the running Vite server was checked to serve that value. A focused
integration test verifies that existing-question scoring and both generated-question
calibration entry points use the AWS job routes, preserve results/progress and
pass respondent settings. All 58 frontend tests and the Node 22 production build
pass. Browser verification loaded the approved test spreadsheet through AWS and
opened the Estimate settings dialog. That spreadsheet is empty, so the dialog's
Estimate action is disabled; a paid run from the authoring screen remains
unverified. No new paid job or spreadsheet writes were made during this cutover.

Course Materials has SQLite records, private review files and a serialized
publication/recovery directory shared with its API. Those are not safe in
independent ephemeral Lambda/Fargate filesystems. It needs a deliberate durable
storage deployment before moving the existing API/worker; this difficulty stack
does not pretend to migrate it. Keep the existing pipeline, authentication,
resources and runtime publication safeguards. Database-backed authoring features
are the following migration slice.

The browser requires writable local storage before submission (otherwise it could
lose the only reconnect ID). Individual status/submission requests time out after
30 seconds; that does not cancel the cloud job. Lost responses keep the saved ID.
