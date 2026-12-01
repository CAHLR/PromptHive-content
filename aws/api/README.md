# PromptHive short API — migration Step 2

> Current integration: the short API also dispatches durable difficulty jobs. Instructor-authenticated access is now routed through the EC2 gateway; its Lambda Function URL remains IAM-only. Confirmed generation/difficulty logging uses the existing lab Firestore schema. See [HTTPS access](../access/README.md). Earlier Step 2 sections below describe the original rollout boundary.

This is a standalone PromptHive deployment, not an OATutor Lambda or merged project.
It reuses PromptHive's Python generation, schema/LaTeX conversion and Sheets services.
AWS Lambda Web Adapter hosts a small Flask app and streams SSE through an IAM-only
Lambda Function URL. No API Gateway, Cognito, database, S3 resource changes, or
always-running server are introduced in this step.

## Supported boundary

- GET `/chatGPT/models`
- POST `/chatGPT/chat`: existing text/SSE protocol, including incremental responses
- POST `/chatGPT/json`: hints, open-ended output, and **generation-only** questions
- All seven existing `/api/google-sheets/*` operations
- GET `/health`: process liveness only; does not check credentials/provider access

Calibration/scoring, Mongo-backed features and Course Materials jobs remain on the
existing backend. Question generation's subsequent calibration therefore still
requires that backend until the long-job migration. The short API rejects structured
question requests without `difficultyFilter.skipCalibration=true`; it never silently
omits requested calibration. It does not expose legacy account/admin/document routes.
Do not switch all API traffic or shut down Quadro after this step.

## Local checks (no cloud calls)

From `abscribe_backend`, run the focused pytest suite using your Python environment:

```sh
python -m pytest tests/test_serverless_api.py tests/test_vision_model_filter.py tests/test_course_materials.py
```

From `frontend`, use Node 22 and run `npm run test:course-materials`, then
`npm run build`. Proxy tests use synthetic AWS credentials and mocked upstreams.

From the repository root, build the container:

```sh
docker build --platform linux/amd64 -f aws/api/Dockerfile -t prompthive-short-api:step2 .
# Health check without credentials; bind only to loopback. Ctrl-C stops it.
docker run --rm -p 127.0.0.1:8091:8080 prompthive-short-api:step2
```

`http://127.0.0.1:8091/health` verifies the web process, not AWS streaming integration.
The Dockerfile/context explicitly allowlist source files. Local environment files,
Google keys, PDFs, SQLite files, node_modules, and recovery archives are not copied.
The image deliberately excludes R, the difficulty engine, Mongo, and the ingestion
worker. Scoring is imported lazily by the existing service only on legacy paths.

## Deployment preparation — operator approval required before execution

Choose a **PromptHive-owned** AWS account/profile, region, stack name and secret.
Do not reuse Oski's function, role or secrets by default. No targets are assumed or
created by this implementation. AWS SAM CLI and Docker are needed for deployment.

The existing Secrets Manager secret must contain JSON:

```json
{
  "OPENAI_API_KEY": "<OpenAI project key>",
  "GOOGLE_SERVICE_ACCOUNT_JSON": {"type": "service_account", "...": "complete Google service account JSON"}
}
```

Paste the actual service-account object through approved secret provisioning, not
into source files or shell command arguments. Share the intended Google input sheets
with that account as Viewer and the chosen export/test spreadsheet as Editor.
Interactive Google OAuth is disabled. The runtime reads the secret once per process;
restart/update function executions after rotating it. Third-party keys do not rotate
automatically merely because they are in Secrets Manager.

The template grants GetSecretValue only on the supplied secret. Use the AWS-managed
Secrets Manager encryption key initially; a customer-managed KMS key additionally
requires an explicit decrypt grant. The function has no S3/BDA/DynamoDB permissions.
Its IAM execution role receives the standard Lambda log-writing permissions.

Prepare/validate (no deployment):

```sh
sam validate --lint --template-file aws/api/template.yaml --region <REGION>
sam build --template-file aws/api/template.yaml
```

Only after review/approval of account, region, stack, secret and one synthetic test:

```sh
sam deploy --guided --stack-name <PROMPTHIVE_STACK> --region <REGION> \
  --profile <DEPLOY_PROFILE> --resolve-image-repos \
  --parameter-overrides ApiSecretArn=<EXISTING_SECRET_ARN>
```

This creates a function, role, log group, Function URL and deployment image repository
(and SAM deployment support resources as needed). It does not change existing AWS
resources. Logs have 14-day retention; the function has 1024 MB memory, 300-second
timeout and reserved concurrency 5. These are initial bounded settings, not measured
capacity claims. Invocation may incur OpenAI/Google/AWS usage charges.

## Local frontend → IAM-protected Lambda

Use the stack's `ApiUrl` output. An operator grants each lab author the same narrow
invoke permissions using `invoke-policy.json`, replacing its placeholder with the
stack's `ApiArn`. This example assumes authors are in the same AWS account. Both
InvokeFunctionUrl and InvokeFunction (restricted to Function URLs) are necessary;
cross-account access also needs a function resource policy.

Add to **frontend/.env.development.local** (development mode only):

```dotenv
PROMPTHIVE_AWS_API_URL=https://<FUNCTION_ID>.lambda-url.<REGION>.on.aws/
AWS_PROFILE=<AUTHOR_PROFILE>
VITE_PROMPTHIVE_SHORT_API_BASE_URL=/aws-api
# Keep VITE_REACT_APP_API_BASE_URL pointed at the existing backend for unmigrated work.
```

Authenticate that profile with the lab's existing AWS credential method, then restart
`npm start`. The Vite process signs requests server-side using temporary/profile
credentials. It proxies only the short route allowlist, blocks foreign browser
origins, does not forward browser cookies/auth headers, does not follow redirects,
and streams responses. AWS access keys never go into VITE_* or browser bundles.
No new PromptHive account system is required for this local-author pilot.

Changing only the VITE target is insufficient: the Vite signing proxy needs the
Function URL too. This proxy is development-only; a static Netlify/production build
cannot use `/aws-api` without a separately designed signing/authentication gateway.
Do not expose the Vite development server publicly. Leaving the two AWS-target
variables unset preserves all current routing.

## Approval-gated live verification

1. Confirm account, region, function, secret and author invoke permissions.
2. Check health and model list; verify missing/unauthorized credentials are rejected.
3. Generate one synthetic hint and stream one short synthetic chat response.
4. Read an approved test spreadsheet; append/update/delete test-owned rows only.
5. Check CloudWatch without logging prompts, headers, tokens or credential values.
6. Confirm difficulty and Course Materials still route to their existing backend.

This step is locally testable preparation. A successful build is not proof of live
Lambda streaming, IAM or Google/OpenAI access; report those as unverified until run.

## Verified development deployment — 2026-10-30 (Pacific)

`prompthive-dev` was deployed in `us-west-1`, creating function
`prompthive-dev-api`, its IAM-only streaming Function URL, role and 14-day log group.
SAM also provisioned deployment support resources (artifact bucket/ECR repository).
The role's inline policy grants GetSecretValue only on the supplied PromptHive secret;
the standard managed policy supplies Lambda logging permissions.

Approved real tests ran through an isolated local Vite signing proxy:

- An unsigned Function URL request was rejected with HTTP 403.
- Signed health returned HTTP 200.
- One synthetic gpt-4o hint returned the existing structured UI schema (8.28 s).
- One synthetic gpt-4o chat returned the exact test marker over 10 SSE data events
  (first content 1.42 s, total 1.50 s). These are smoke-test observations, not benchmarks.
- The returned CloudWatch batch showed three invocation reports and no application failures.

Exactly two synthetic model requests were submitted. Google Sheets access was then
verified against the approved disposable spreadsheet through the local Vite proxy
and deployed AWS API: reading the title/tab list and empty sheet, creating a uniquely
named test tab, appending two synthetic rows, updating cells, and deleting one row.
The temporary tab was removed directly through the Google Sheets API because the
existing PromptHive API has no delete-tab operation. A before/after comparison of
the original tabs' complete grid data and properties confirmed they were unchanged.

The first empty-sheet read exposed an existing formatter assumption that a header
row always exists. The service now skips annotation for empty results; two regression
tests cover empty and nonempty reads. The focused backend suite passed **113 tests**,
and the rebuilt image was deployed successfully before repeating the live test.
No additional model requests were made for Sheets verification.
No OATutor functions or course-document buckets were changed.
The exact outputs, image URI, resources and test results are retained privately in
`abscribe_backend/instance/deployments/prompthive-dev.json` (gitignored).
The local development-only target is in `frontend/.env.development.local`; restarting
Vite loads it. Production builds and unmigrated API paths retain their existing target.
Full question generation still depends on the old calibration backend after its short
Lambda generation call; databases and Course Materials jobs are not migrated yet.

The deployed image was the previously built/tested local image, referenced by ImageUri
in a temporary copy of the same SAM template, then uploaded/deployed by SAM. No source
or permissions changed during the initial deployment. The subsequent Sheets fix
updated only the API image. Future deployments can use the normal
`sam build` flow above. Local Docker Desktop may require DOCKER_HOST to point at the
socket reported by `docker context inspect` when SAM's Python Docker SDK cannot find it.

## Optional durable difficulty jobs (Step 3a)

The API can submit/poll the jobs described in [../jobs/README.md](../jobs/README.md).
`JobsBucket`, `BatchQueueArn` and `BatchDefinitionArn` are optional SAM parameters;
empty defaults keep this boundary disabled with an actionable HTTP 503. Enabling
it adds narrowly scoped S3/Batch permissions to the API role. The API image gains
only the lightweight submission/status module, not R or the scoring engine. The
existing deployed Step 2 API has not been changed by preparing this extension.

## SAM build context troubleshooting

The root `.dockerignore` must exclude descendants again after reopening each
parent directory. A bare `!abscribe_backend/` re-includes private descendants in
Docker SDK context packing; explicit `abscribe_backend/**` and corresponding
nested exclusions prevent that. Both Dockerfiles retain explicit source COPY
lists. Do not remove private document archives or credentials to fix a build.

Verify the context packer using SAM's Python environment (substitute its path):

```sh
/path/to/sam-environment/bin/python aws/api/test_build_context.py -v
```

This creates synthetic private files and checks the actual Docker SDK archive for
both Dockerfiles, without a daemon or network. After the fix, the real SDK context
contained 40 files / 317889 bytes, with private storage and credentials excluded.
If Docker also stops responding after an input/output error, restart Docker
Desktop normally, preserving its images/volumes, then retry `sam build`. A passing
context test does not establish Docker daemon or disk health.
