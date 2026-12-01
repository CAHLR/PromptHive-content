# PromptHive-content AWS integration

## Current workflow

The existing AWS resources are reused. Development frontend configuration is in
`frontend/.env.example`; it uses the authenticated CloudFront API through Vite.
No credentials, private data, or source PDFs are copied from another repository.

Frontend-only changes can use the existing backend immediately. Changes to the
Python difficulty engine require rebuilding the worker image from this repository
and updating the existing Batch job definition; merging source alone does not
update a running AWS image. The same applies to Lambda and EC2 backend changes.
The Dockerfiles and tests under `aws/` preserve those deployment boundaries.
Do not create duplicate stacks or bulk-publish runtime materials for this move.

Both the AWS shared API and legacy Flask app use the existing lab Firestore prompt
library (`PromptHive/dev/promptHints` and `scratchpadPromptHints`). Generation and
difficulty logs also stay in Firestore. The EC2 launcher reads the existing
`GOOGLE_SERVICE_ACCOUNT_JSON` field from the API secret server-side; it never
embeds credentials in the frontend or image. Editable documents, recipes and
feedback retain MongoDB on EBS. Historical Mongo prompt records remain intact as
an archive; this routing change neither imports nor deletes them. Historical
Firestore prompts in `prompt_hints` stay accessible with their original IDs.

## GitHub Pages launch

The AWS-connected frontend is live at
`https://cahlr.github.io/PromptHive-content/`. The integration was merged in
[PR #1](https://github.com/CAHLR/PromptHive-content/pull/1), source commit
`ba9ae3f7acb8e84419dce9a590a205a8e8474b29`. The November 30 deployment
[completed successfully](https://github.com/CAHLR/PromptHive-content/actions/runs/46542645661):
Node 22 dependency installation, all 75 frontend tests, production build,
artifact upload and Pages deployment passed. The actual Pages URL rendered the
instructor sign-in screen in the browser. The AWS session endpoint returned 200,
anonymous shared-document access returned 401, and the Pages-origin preflight
returned the expected authentication headers.

After the instructor signed in, read-only browser acceptance exposed an HTTP/2
Sheets response bug: successful HTTP 200 responses had blank `statusText` and
were rejected by the frontend. [PR #4](https://github.com/CAHLR/PromptHive-content/pull/4)
fixes this by checking numeric 2xx status while preserving Google error-body
validation. All 79 frontend tests and the
[fix deployment](https://github.com/CAHLR/PromptHive-content/actions/runs/46547928878)
passed; deployed source is `d36631fc73ce3d8ed154dd560e78434df2c837b5`.

Verified on the actual Pages URL after that deployment:
- Sign-in remains valid across navigation and a full browser refresh.
- The existing algebra spreadsheet lists its tabs and renders problems from
  `sample (1.1)` and `4.1 Jenny Wang`.
- The shared prompt-library panel opens; no new prompt was saved in this pass.
- Editable documents list and open; the demo retains its three existing variations
  after refresh, and the self-hosted rich-text editor loads.
- Material reviews and pagination load, including an authenticated source image
  with nonzero natural dimensions.
- The upload form loads the authoritative course catalog, document/access types,
  admin new-course option, and course-specific lessons. The empty form was
  cancelled before selecting/uploading any PDF.

No document edits, shared saves, Sheets writeback, uploads, model generation,
scoring, ingestion or publication were performed in this read-only browser pass.
Fresh write-path and paid workflow checks must not be reported as completed by
these results; the earlier dated backend verification remains recorded below.

The repository was already public; no visibility change or personal fork was
needed. The environment now permits `main` and `gh-pages`, verified after launch.
The workflow explicitly checks out reviewed `main` as its build source.

1. Push and review `codex/aws-integration`, then merge the reviewed integration
   into `CAHLR/PromptHive-content`'s `main` branch. Write/Maintain access for
   `GilbertHarijanto` was confirmed November 30 and the branch was pushed.
   A personal fork is not needed.
2. Pages uses **GitHub Actions**, confirmed November 30. Its existing
   `github-pages` environment permits `main` and the existing `gh-pages` branch.
   Source code and review remain on `main`.
3. Maintain `.github/workflows/pages.yml` on `main`. The bootstrap workflow on
   `gh-pages` is retained, but routine releases do not require updating that branch.
4. From **Actions → Deploy frontend to GitHub Pages → Run workflow**, select
   **main**. The workflow explicitly checks out `main`, installs Node 22
   dependencies, runs tests, and publishes `frontend/build` via Pages artifacts.
   Dispatching from an unrelated branch fails early with a branch-selection message.
5. From `https://cahlr.github.io/PromptHive-content/`, sign in with an existing
   instructor account and verify authoring, Sheets, shared saves, and material
   review. Verify browser network requests go to the authenticated AWS origin.
   Fresh paid generation/difficulty/PDF tests require bounded test approval.

No AWS credentials or GitHub repository secrets are needed by this static
frontend workflow. Its only public configuration is the existing API URL.
API and upload POST CORS already allow `https://cahlr.github.io`, with localhost
origins preserved. Publishing the frontend does not publish course documents.
The workflow intentionally does not deploy on push. Existing author credentials
and password hashes remain server-side; passwords are never embedded in the site.

## AWS rollout and verification — November 24–25, 2026

- Updated the existing Lambda `prompthive-dev-api`, Batch worker definition
  `Definition-xT96uHNiyRzklWm9:3`, and Course Materials/shared EC2 service on
  `i-02705a5ecb344aa10`. No host/volume replacement, new infrastructure, runtime
  document publication, or OATutor Lambda update was performed.
- Pinned image digests in the existing ECR repository:
  - API: `sha256:f687e2a2eb63e22eb8254f5886f277e706525f5660ff5c87b17d64e13871fd5e`.
  - Difficulty: `sha256:4eae60b4d47fa1887a17cda7a8c7c5ac4a63a98a90f40720e8f9f912f8d8ffeb`.
  - Materials/shared: `sha256:b55fe27169427c736361dd5de52963f5bc0517b11ac47155e7d1891e7a6854a9`.
- SQLite/configuration backups were preserved on EBS before restart. The existing
  154 imported materials, one published material, author accounts, assignments,
  and manifest/course-plan hashes remain unchanged. An inspected publication
  journal was already verified and was retained.
- 402 backend regression tests passed on macOS, with 7 R-dependent skips. The
  built Linux worker passed all 61 difficulty tests, including actual R/mirt
  fitting, with networking disabled. These suites overlap; counts are not additive.
- 75 frontend tests, 66 pipeline tests, and 25 deployment/storage tests passed.
  The production build passed under Node 22 with direct AWS API URLs.
- 22 real authenticated HTTPS checks passed: Lambda health, approved-sheet reads,
  catalog/material review, editable-document create/update/read/delete, Firestore
  prompt/scratchpad persistence, historical prompt reads/lineage, anonymous denial
  and untrusted-origin write denial. A temporary token for the existing admin was
  revoked; only synthetic test records were deleted. Cleanup and unchanged
  configuration hashes were verified. This is HTTP verification, not a completed
  password-login/browser test from the new Pages site.
- Both API and S3 Pages-origin preflights returned the expected allow headers.
  Existing upload CORS rules were preserved. No upload objects were created.
- Firestore remains the lab's `oatutor-askoski` project, `PromptHive/dev`. The
  existing 2 canonical archived prompts, 21 scratchpads, and 6 legacy prompts
  (2 active) remain in place. A compatibility lookup preserves access, IDs,
  likes and lineage across the existing prompt collections; new prompts use
  `promptHints`. Canonical records shadow duplicate legacy IDs, including
  archived records, so archived prompts do not reappear. No bulk migration ran.
- Newer scoring/distribution implementation files remain unchanged from this
  snapshot's main branch. Original PromptHive/OATutor repositories were untouched.
  Current-file credential-pattern and Docker-context checks passed; no private
  Git history, credentials, document archives or node_modules were imported.
- No fresh OpenAI/BDA processing, live scoring model calls, or course-document
  publication was performed in this rollout. Actual Pages deployment and its
  authenticated browser acceptance checks remain pending GitHub permissions.

The repeatable operator HTTPS check is `aws/shared/smoke_https.py`. Run it inside
an existing configured materials container using SSM, not as a public endpoint.
It uses the existing admin (override `PROMPTHIVE_TEST_ADMIN_EMAIL` if needed),
creates a 15-minute bearer token, verifies real HTTPS behavior, and revokes that
exact token in a finally block. Only uniquely tagged synthetic document/prompt
records are created and removed. It never resets a password or grants a role.
Receipts remain private on EBS. The older `aws/shared/smoke.py` is an in-process
historical backup/recovery fixture check, not proof of browser authentication.

## Historical local/server deployment notes

# PromptHive — Deployment Runbook

> Current backend access work: a shared instructor login protects the materials/shared APIs and the IAM-signed short-API gateway. Confirmed event logging remains in the lab Firestore project. The authenticated HTTPS entry point uses the existing EC2 host. See [access setup and verification](aws/access/README.md). Frontend publication, repository visibility changes and Quadro retirement remain deferred.

Step-by-step guide to deploy the difficulty-filter build (Flask backend + Vite/React
frontend). Fill in every `<PLACEHOLDER>` once your lab admin gives you the server info.

> Security: never commit `.env`, `service_account_file.json`, `token.json`, or
> `credentials.json`. They are gitignored. Rotate any key that has ever been pasted
> into chat/email/logs.

---

## 0. What you need before starting

| Placeholder            | Meaning                                              | Who provides |
|------------------------|------------------------------------------------------|--------------|
| `<SERVER_HOST>`        | SSH host / public IP of the backend box              | **Lab admin** |
| `<SSH_USER>`           | SSH username                                          | **Lab admin** |
| `<DOMAIN>`             | Public domain pointing at the server (for SSL)       | **Lab admin** |
| `<CERT_PATH>` / `<KEY_PATH>` | TLS cert + key (e.g. Let's Encrypt paths)      | **Lab admin** |
| `OPENAI_API_KEY`       | OpenAI key                                           | You |
| `service_account_file.json` | Google service-account key (rotated)           | You |

---

## 1. Backend — server setup (Linux / AWS EC2)

SSH in:

```bash
ssh <SSH_USER>@<SERVER_HOST>
```

### 1a. System packages (Ubuntu/Debian example)

```bash
sudo apt update
sudo apt install -y python3 python3-pip python3-venv git r-base
```

### 1b. Install R + the `mirt` package (required for Rasch/IRT calibration)

The difficulty calibration shells out to `Rscript` running `run_rasch.R`, which needs
the `mirt` package.

```bash
sudo Rscript -e 'install.packages("mirt", repos="https://cloud.r-project.org")'
# verify:
Rscript -e 'library(mirt); cat("mirt OK\n")'
which Rscript   # must be on PATH for the Flask process
```

### 1c. Get the code

```bash
git clone https://github.com/CAHLR/PromptHive.git
cd PromptHive
git checkout vedant_difficulty_filter
```

### 1d. Python environment + dependencies

Using a venv + pip (simplest for a server):

```bash
cd abscribe_backend
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip

# Option A (recommended): install via poetry
pip install poetry
poetry install

# Option B: if not using poetry, install the runtime deps directly
# pip install flask==2.2.5 werkzeug==2.2.2 flask-mongoengine flask-cors \
#   flask-security-too==5.1.2 python-dotenv openai pytz google-api-python-client \
#   google-auth-httplib2 google-auth-oauthlib pytexit pydantic pandas sympy numpy tqdm resend

# Production WSGI server (NOT in pyproject — install explicitly):
pip install gunicorn gevent
```

### 1e. Place credentials

```bash
# Service account JSON (from Google Cloud, project oatutor-askoski) — default path:
#   PromptHive/abscribe_backend/abscribe_backend/services/service_account_file.json
# Copy it up from your laptop, e.g.:
scp ./service_account_file.json <SSH_USER>@<SERVER_HOST>:~/PromptHive/abscribe_backend/abscribe_backend/services/service_account_file.json
```

Make sure the Google sheets you want to read are **shared with the service-account
email** (`client_email` in the JSON) as at least Viewer.

### 1f. Create the `.env`

```bash
cd ~/PromptHive/abscribe_backend
cp .env.example .env
nano .env    # set OPENAI_API_KEY, GOOGLE_SERVICE_ACCOUNT_FILE (absolute path), etc.
```

### 1g. Smoke test

```bash
cd ~/PromptHive/abscribe_backend
source .venv/bin/activate
# Dev run (bind to localhost to test):
python -m abscribe_backend.app     # or: poetry run flask run
```

### 1h. Run in production with gunicorn + SSL

From `abscribe_backend/abscribe_backend` (so `abscribe_backend.app:app` resolves).
Use `tmux`/`screen`/systemd for persistence.

```bash
cd ~/PromptHive/abscribe_backend/abscribe_backend
gunicorn -k gevent -w 9 -b 0.0.0.0:8081 \
  --certfile=<CERT_PATH>/fullchain.pem \
  --keyfile=<KEY_PATH>/privkey.pem \
  abscribe_backend.app:app
```

(Without a domain/cert yet, you can temporarily drop the `--certfile/--keyfile`
lines and serve plain HTTP on a port for internal testing only.)

Open the firewall / AWS security group for the chosen port (8081) and 443/80 as needed.

---

## 2. Frontend — build & host (Netlify)

The frontend reads the backend URL from `VITE_REACT_APP_API_BASE_URL`, falling back
to the value in `frontend/src/config.jsx` (currently the `BACKEND_URL_HERE` placeholder).

```bash
cd frontend
npm install

# Point at the deployed backend, either:
#   (a) set an env var at build time (preferred), or
#   (b) edit frontend/src/config.jsx and replace BACKEND_URL_HERE
export VITE_REACT_APP_API_BASE_URL="https://<DOMAIN>:8081"

npm run build
```

- Build output goes to **`frontend/build/`** (this project overrides Vite's default
  `dist` via `outDir: 'build'` in `vite.config.js`).
- On Netlify: set **Base directory** = `frontend`, **Build command** = `npm run build`,
  **Publish directory** = `frontend/build`, and add **environment variable**
  `VITE_REACT_APP_API_BASE_URL = https://<DOMAIN>:8081`.

> CORS: the Flask backend uses `flask-cors`. If the browser blocks requests from the
> Netlify origin, restrict/allow it in the backend `CORS(...)` config.

---

## 3. The ONE thing still blocked

Everything above is prepped **except** the live server. Before you can actually
deploy the backend you need from your **lab admin**:

- **SSH access + host details** for the deployment box: `<SERVER_HOST>`, `<SSH_USER>`,
  the **domain** `<DOMAIN>` that points to it, and the **SSL cert/key paths**
  (`<CERT_PATH>` / `<KEY_PATH>`), plus confirmation the firewall/security group
  allows the backend port (8081) and 80/443.

Once you have those, fill the placeholders and run sections 1 and 2.

## Course Materials authentication deployment

Course Materials uses a scoped same-origin API proxy so authenticated cookies work
with the documented Netlify frontend/separate Flask host. With Netlify base
`frontend`, `frontend/netlify/edge-functions/course-materials.js` handles
`/api/course-materials/*`. Set `COURSE_MATERIALS_BACKEND_ORIGIN` in Netlify's
Functions/runtime environment to the actual **HTTPS origin only**, and leave
`VITE_COURSE_MATERIALS_API_BASE_URL` unset. Existing authoring API variables are
unchanged. Use Node 22 (`frontend/.nvmrc`) for build and the durable worker.

The Flask host needs the strong Course Materials session secret, provisioned
course-scoped accounts, exact frontend allowed Origin, host-only Secure/HttpOnly/
SameSite=Lax cookies, and shared durable storage for the API and worker.
Do not disable cookie security or CSRF protection to make a
cross-site direct URL work. Backend hostname/certificate/host details above remain
required; public-hosting verification cannot be completed until that environment
is supplied and deployment is approved. No deployment was performed by this change.

## Standalone serverless migration (Step 2, opt-in)

The new short-request AWS API and local IAM-signing proxy are documented in
[aws/api/README.md](aws/api/README.md). This is a separate PromptHive stack. It moves
OpenAI generation/streaming and Google Sheets operations without switching Mongo,
difficulty calibration or Course Materials background jobs. Existing deployment
settings above remain the fallback until cutover is explicitly tested/approved.

## Durable AWS difficulty jobs (Step 3a, development deployment verified)

[aws/jobs/README.md](aws/jobs/README.md) documents the on-demand Batch/Fargate
worker, durable S3 request/results, frontend reconnection/retry behavior, and the
approval-gated deployment/cutover. It reuses the existing scoring engine and R/mirt.
The development deployment completed one real scoring job successfully. The local
frontend now sets `VITE_PROMPTHIVE_JOBS_API_BASE_URL=/aws-api` in its ignored
`.env.development.local`; Vite serves the enabled setting. Existing-question
scoring and generated-question calibration use the AWS jobs API when enabled.
Removing that variable restores legacy scoring. The integration tests and build
pass; a scoring run from the authoring screen still needs a populated test sheet
(the approved sheet is currently empty). Course Materials storage/worker and Mongo
features remain subsequent work, so this does not complete the campus shutdown.

## Course Materials host (Step 3b, isolated EC2 workflow verified)

[aws/course-materials/README.md](aws/course-materials/README.md) describes the
operator-selected single EC2 host plus retained EBS deployment. It preserves the
existing API, worker, SQLite, instructor permissions and pipeline recovery state.
The package includes a code-only container, CloudFormation, hosted configuration,
account-management entrypoint and checksum-verified offline backup/restore tooling.
The host has no inbound ports; the local UI connects via an IAM-authorized SSM
tunnel and its existing same-origin proxy. Processing and publishing default off.
Stack `prompthive-dev-course-materials` is CREATE_COMPLETE; SSM, mounted encrypted
EBS, image pull and model/session secret access are verified. The approved upload
CORS rule is applied and its browser preflight passes. All 7,166 files were restored
with verified checksums; API/worker run with processing/publication off. Instructor
sign-in is verified, and all 154 existing CLI materials are registered as Imported
with read-only reviews. Unpublished CLI drafts were preserved in a separate tree;
the active pipeline started from the verified runtime configuration. The approved
2026-10-31 browser upload, real BDA/OpenAI processing, review, CLI publication,
lesson/Office Hours retrieval and unrelated-course exclusion all passed. Browser
refresh during extraction and service restart at Awaiting Review preserved the job.
Processing/publication switches were restored off afterward. See the
[exact live-test record](aws/course-materials/LIVE_TEST_2026-10-31.md).

This verifies the local frontend → EC2 Course Materials workflow, not a complete
campus shutdown. Mongo/shared application features, a full Quadro-disconnected
acceptance pass, hosted frontend authentication, operational ownership and regular
backups still need completion. Keep source backups and campus services until then.

## Shared Mongo workflows (Step 4; cloud persistence and Firestore import verified)

[aws/shared/README.md](aws/shared/README.md) documents the deployed shared API and
MongoDB on the existing EC2/EBS host. It retains the existing models and reuses
instructor sign-in. New shared prompts, editable documents, embedded versions,
recipes and feedback persist in AWS. Backups use a coordinated BSON snapshot and
the existing private S3 jobs bucket; a real isolated restore was verified.
The local frontend's AWS-only mode disables campus API fallbacks. The existing
TinyMCE package replaces its API-key-dependent cloud loader.

The historical source discovered through Git history is Firestore project
`oatutor-askoski`, `PromptHive/dev`. A read-only fixed-time export of two documents,
eight prompts and 21 scratchpads was imported additively into AWS, checked through
the existing API/UI, backed up to S3 and restored successfully in isolation.
The source remained unchanged. Six links to absent source scratchpads are retained
in the private migration receipt/archive; no missing records were fabricated.
See the shared runbook for ID mapping, backup keys and verification details.

Additional Mongo history on Quadro remains unverified: its hostname and service
ports are known but no operator username/connection is available. The AWS-only
frontend was checked with an unreachable legacy backend target; this does not
prove every possible campus dataset has been found. Quadro services are explicitly
left running. Hosted frontend acceptance remains deferred for the local pilot.
