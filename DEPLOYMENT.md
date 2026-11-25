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
an archive; this routing change neither imports nor deletes them.

## Updating the existing GitHub Pages deployment

Read-only GitHub verification on November 24 found this repository already public
and Pages enabled from `gh-pages`. Its latest successful build was November 18,
2026 (commit `f83a8c5ebf14455ed8b2a93cc1c87497d2037f0a`), before this local AWS
integration. That existing site has not been replaced by this branch.

1. The repository is already public. Review the integration files before publishing
   them; a fresh Git history does not sanitize copied files. No visibility change
   is part of this integration.
2. Commit, push, and review this integration branch before publishing its build.
3. Configure this repository's Pages source to GitHub Actions when authorized.
4. Manually run **Deploy frontend to GitHub Pages**. It builds with the existing
   authenticated AWS origin and publishes only `frontend/build`.
5. Verify the API and upload-bucket CORS allow `https://cahlr.github.io`, then test
   sign-in, Sheets, generation, difficulty, shared saves, review images, and uploads
   from `https://cahlr.github.io/PromptHive-content/`.

The workflow intentionally has no push trigger. Preparing it neither changes
repository visibility nor deploys AWS/Pages. Any paid processing or publication
still needs approval for concrete test targets. Existing instructor accounts remain
server-side; the frontend never embeds passwords or AWS/model credentials.

## Integration verification — November 24, 2026

- 398 backend regression tests passed, including newer key-check/reasoning behavior;
  7 actual Rasch-fit tests explicitly skipped because local Rscript is absent.
  The built Linux worker then passed all 61 difficulty tests with networking
  disabled, including real R/mirt fitting; no model calls were used.
- 75 frontend tests, 66 bundled pipeline tests, and 25 deployment/storage fixture
  tests passed. The Node 22 production build passed with direct AWS API bases.
- Nine newer scoring/distribution implementation files remain byte-identical to
  this snapshot's main branch. AWS migration code was merged at file level; no
  original PromptHive Git history or private runtime archives were imported.
- Local browser shows the single instructor sign-in screen. The local Vite proxy
  returned the real AWS session response (signed out). Authenticated browser
  workflows and paid model/PDF calls were not exercised during this integration.
- Live read-only checks found the Pages-origin API preflight has no CORS allow
  headers, and the upload bucket allows only localhost origins. Both need an
  approved additive CORS update before Pages launch; no CORS changes were made.
- Existing instructor accounts and stored records are preserved. All three
  images have been rebuilt for the existing AWS deployment. Pages configuration
  and push require repository permissions: the current GitHub identity reports
  pull access only. The site must not be reported updated until its actual
  deployment and authenticated checks succeed.
- Read-only Firestore checks confirmed the existing `oatutor-askoski` project and
  `PromptHive/dev`: 2 canonical prompts, 21 scratchpads and 6 legacy `prompt_hints`
  records. The current library uses canonical collections; legacy records remain
  untouched rather than silently copied or deleted.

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
