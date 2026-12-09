# Current storage selection

The AWS prompt-library routes now use the existing Firestore implementation and
Google service-account JSON in the existing API secret. Collections remain
`PromptHive/dev/promptHints` and `scratchpadPromptHints`. Research logs remain
in Firestore. Editable documents, recipes and feedback retain MongoDB on EBS.
Existing Mongo prompt records are preserved, not automatically synchronized.
Historical Firestore `prompt_hints` records remain readable/editable in place,
with original IDs and canonical-record precedence; new prompts use `promptHints`.
No bulk copy or new collection was introduced.
The historical migration notes below describe earlier deployments.

# Shared application storage on AWS

Shared prompts/scratchpads, editable documents/chunks/versions, recipes and
feedback now use **MongoDB 7 on the existing PromptHive EC2 host and encrypted,
retained EBS**. This retains the existing MongoEngine models, BSON IDs, references,
indexes and API response formats. No DocumentDB compatibility conversion, Atlas
subscription, new database host, public database port or second login was added.

## Verified development deployment — 2026-10-31

- Account `127859764376`, region `us-west-1`, stack
  `prompthive-dev-course-materials`, host `i-02705a5ecb344aa10`.
- Mongo data: `/srv/prompthive/materials/mongodb`, mounted at Mongo `/data/db`.
  Mongo binds only `127.0.0.1:27017` with authentication; the application account
  has `readWrite` on `prompthive`. The EC2 security group still has no inbound ports.
- API: existing loopback `8082`, `/api/shared`; existing instructor session and
  origin protection. The provisioned administrator retains all-course access.
  Existing owned documents remain restricted to their owner/admin. Shared lab
  records remain shared between authenticated instructors. No anonymous demo
  access is enabled in hosted mode.
- Existing model/session secrets remain unchanged. The new database secret is
  `arn:aws:secretsmanager:us-west-1:127859764376:secret:prompthive/dev/database-fng2XO`.
  Values stay server-side. It holds bootstrap administrator credentials and the
  application URI; never put it in `VITE_*`, Git, image layers or command arguments.
- Image tag `shared-step4-integrity-20261031`, pinned digest
  `sha256:9bd09ffd7ef657ba35238a0b9efeaac1aeda4e4a4a906021ee3d14034930ecc1`.
  Official Mongo image mirrored into the existing ECR repository at
  `sha256:47c053babe510283c62e40b8e34035a43fb969bd96d07fb5d542823d363a0c16`.
- Course Materials' processing/publication switches remain off. Its 155 records,
  existing account, published verification material, draft archive and recovery
  state were preserved. No new PDF/model/publication calls were made for Step 4.

**Historical Firestore snapshot imported and verified.** Following the Firestore
implementation in Git history led to `oatutor-askoski`, `(default)` database,
`PromptHive/dev`. A fixed-readTime snapshot at `2026-10-31T19:52:34.804463Z`
contained two editable documents, eight prompts (both `promptHints` and
`prompt_hints`) and 21 scratchpads. These 31 records now exist in AWS MongoDB.
Source records were re-read afterward and verified unchanged. No recipes or
feedback collections were found in this source; that does not establish that
none exist elsewhere. Event collections and unrelated OATutor data were untouched.

No historical Mongo connection/dump was found. Quadro is now identified as
`quadro.ist.berkeley.edu:22`, with frontend/backend loopback ports 5173/8081,
but an operator username/connection is still missing. Additional campus-only
history cannot be ruled out. Quadro retirement is explicitly out of scope.

## Application fixes included

`shared_api.py` isolates existing shared workflow handlers/services from legacy
Flask startup. The existing instructor gate protects every route; document child
routes inherit ownership checks and administrative prompt operations require an
administrator. Prompt mutations use the server identity rather than a browser
`userId`. The authoring UI resolves that identity so ownership controls still work.

Database failures return failure, rather than HTTP 200 "not saved" or a fabricated
empty library. Recipe create/update/list now serialize JSON correctly. The prompt
Save action submits the current editor messages directly, avoiding the previous
300-ms debounce race that could save older/blank text. Empty prompt commits do not
archive a working prompt. Recipe service promises are returned to callers. Document updates now change
only supplied fields: renaming preserves the latest body, and clearing a body
saves an empty string. Fresh documents receive a fresh modification timestamp.
Failed body/name saves are visible and have manual retry actions; a backup-window
503 never claims a successful save.

The document editor uses the **already installed TinyMCE npm package** and local
skins/plugins. The old cloud loader made it read-only when its API key was absent.
No new Tiny Cloud key, credentials or service is needed. Existing editor behavior
and content formats are retained.

## Frontend startup and cutover

Use Node 22. Keep the existing short API/jobs/SSM configuration, and add to the
ignored `frontend/.env.development.local`:

```dotenv
VITE_PROMPTHIVE_SHORT_API_BASE_URL=/aws-api
VITE_PROMPTHIVE_JOBS_API_BASE_URL=/aws-api
VITE_PROMPTHIVE_SHARED_API_BASE_URL=/api/shared
VITE_PROMPTHIVE_CLOUD_ONLY=1
```

`npm start` in `frontend` starts Vite and its managed SSM tunnel. The operator must
have the AWS CLI, Session Manager plugin and permission to the configured host/API.
Sign in once on Course materials with a provisioned instructor account; shared
features use the same session. The browser never receives AWS or database keys.
Public frontend hosting remains outside this local-frontend pilot. For a production
build pass these same VITE settings explicitly (development env files are not
loaded in production mode). A static host also needs the authenticated same-origin
proxies; this pilot runs them in local Vite, not in a public static deployment.

The same-origin shared proxy forwards to the existing EC2 API through SSM.
`apiTargetFor` routes shared paths and normal generation/Sheets separately;
AWS-only mode rejects unknown legacy paths and missing targets. Difficulty jobs
also refuse a campus fallback in AWS-only mode. Old legacy `/user` and `/login`
routes are deliberately not exposed; provisioning stays in the instructor CLI.

## Deployment and supervision

The existing [host template](../course-materials/template.yaml) adds optional
`SharedEnabled`, `DatabaseSecretArn`, `MongoImageUri`, and `SharedBackupBucket`.
Enable with `SharedEnabled=1`, the explicit secret and pinned Mongo image, and
`SharedBackupBucket=prompthive-dev-jobs-127859764376-us-west-1`. Rules reject missing
secret/image prerequisites. Only the host metadata and existing IAM role changed;
there was no instance/volume replacement. An optional-empty-ARN cfn-lint W1030
warning is a conditional-analysis limitation; validate with
`cfn-lint -t aws/course-materials/template.yaml -i W1030` and CloudFormation's rules.

After reviewing/applying the change set, run on the host:

```sh
/opt/aws/bin/cfn-init --stack prompthive-dev-course-materials --resource Host --region us-west-1
systemctl daemon-reload
systemctl restart prompthive-materials
```

`prompthive-materials.service` requires `prompthive-mongo.service` when shared
storage is enabled. Both refuse ephemeral storage. Mongo initializes users only
on a new empty data directory; restarting does not reset credentials/data. Do not
rotate only the secret value without coordinating the database users.

The single-host/EBS design remains an intentional pilot limitation. EBS retention
is not a backup. EC2, EBS and the database secret incur ongoing charges; no
additional compute instance/database cluster was introduced.

## Consistent backups and recovery

The shared API holds a shared filesystem lock for each request; the backup worker
acquires it exclusively while exporting all collections. Incoming shared requests
receive a retryable 503 while the snapshot is taken. API/worker processes and PDF
jobs continue; uploads, generation and publication are not stopped. Any manual
Mongo writer must also coordinate with this lock or be stopped for backup/import.
It does not protect arbitrary direct database edits.

The worker writes private BSON/index manifests under `/data/shared-backups`,
compresses them, uploads to the existing private, AES256-encrypted/versioned jobs
bucket under **`shared-backups/`**, then GETs and hashes the uploaded bytes. IAM
allows only that prefix. Existing `difficulty/` expiration rules do not expire
these backups. Local and S3 backup retention should be monitored as data grows;
no existing bucket lifecycle rules were replaced.

After a successful manual backup/restore test:

```sh
systemctl start prompthive-shared-backup.service
systemctl enable --now prompthive-shared-backup.timer
systemctl list-timers prompthive-shared-backup.timer
systemctl show prompthive-shared-backup.service -p Result -p ExecMainStatus
journalctl -u prompthive-shared-backup.service --no-pager -n 20
```

The timer schedules 03:15 America/Los_Angeles with up to 10 minutes' jitter,
`Persistent=true`. Receipts record collection counts, S3 key, size and hash. Failure
never deletes the source database or prior backups. Monitor failed backup units
through SSM; no email/on-call destination was guessed or provisioned.

`storage.py` supports `inventory`, `backup`, `restore`, `verify`. URI values come
from an environment variable, never CLI arguments or output. Example (source URI
must be supplied privately by the operator):

```sh
python aws/shared/storage.py inventory --database <source-db> --uri-env PROMPTHIVE_SOURCE_MONGO_URI
python aws/shared/storage.py backup --database <source-db> --uri-env PROMPTHIVE_SOURCE_MONGO_URI --directory /private/backup --source-quiesced
python aws/shared/storage.py restore --database <empty-target-db> --directory /private/backup
python aws/shared/storage.py verify --database <target-db> --directory /private/backup
```

Stop/coordinate all source writers before `--source-quiesced`; the flag is an
operator assertion, not a server lock on an unknown source. Restore validates all
hashes/counts before writes and refuses a nonempty destination. It preserves BSON
IDs/dates/references and index definitions. Unsupported collection/view types are
rejected rather than skipped. Restore into a fresh isolated namespace, verify it,
and coordinate app-user access/URI cutover. Never drop the running database to
make a restore pass. Interrupted restores stay isolated for inspection/retry.

The first real backup was
`shared-backups/20261031T114258Z-522e7a0e.tar.gz` (2,406 bytes; synthetic fixtures).
It restored all eight collections and passed content/index verification in an
isolated database, which was then removed. This proves the recovery mechanism,
not recovery of unlocated historical data.

For rollback, preserve EBS and backups. `SharedEnabled=0` with the new image
removes the dependency and stops requesting database credentials; disable the
backup timer and stop Mongo only after the API has been reconfigured. Course
Materials remains available. A rollback to the pre-Step-4 image requires its
previous template/configuration as well: its strict config parser does not know
new shared-storage keys. Saved pre-change stack/template receipts are private.

## Verification and remaining cutover gate

- Real browser: editable document create/edit/title save/refresh; shared prompt
  immediate Save and library readback. Existing Sheets/authoring navigation works.
- Deployed API + real Mongo: 22 tagged integration checks covering documents,
  embedded chunks/versions, recipes, document/chunk/version feedback, prompt
  save/read/likes, scratchpad persistence and anonymous rejection. Operator test
  sessions are in-process only; real browser authentication is checked separately.
- Real Mongo backup/restore preserves data/IDs/indexes; corrupt backup/nonempty
  target checks fail safely. Shared backup-lock and wrong-owner/admin tests pass.
- AWS Sheets create/append/read/update/delete are tested only on a new temporary
  tab in the approved test workbook; the tab is removed afterward.
- Course Materials' already verified cloud pipeline/retrieval remains intact;
  this migration does not repeat paid ingestion or publication.

Private evidence is under ignored
`abscribe_backend/instance/shared-migration/20261031/evidence/`. See the final run
receipt there for exact test results, cleanup, service/timer state and hashes.

**Quadro was not stopped or retired.** The accessible historical Firestore data
is migrated, but a Quadro operator connection/service inventory is still required
to establish whether additional Mongo data exists there. No campus service,
database, account or tunnel was modified. This is a snapshot import, not ongoing
Firestore-to-Mongo synchronization; users of an older frontend can still write
to its original storage.

The nightly timer covers shared Mongo data. Course Materials' SQLite/private-file
backups still use the existing explicit offline tooling in its separate runbook;
retained EBS and a Mongo backup are not a substitute for those backups.


Final verification: **162 backend tests, 65 frontend tests, 10 real-Mongo workflow
tests, two backup/restore tests, 10 deployment tests, five reconciliation tests,
and the build-context test passed**. The explicit AWS-configured Node 22 production
build passed. Existing dependency deprecation/bundle-size warnings remain.
The packaging regression test now excludes private/cache files in newly added
model/database directories; the inspected earlier image had no non-source secrets
in those directories, and the deployed image excludes its compiled caches too.

The real browser additionally verified rename-after-edit, empty-body saves, a
visible failure during a controlled backup lock, manual Retry, and persistence
after refresh. Both API and Mongo restarted with saved data intact. A controlled
Mongo process interruption (after cleanup, with no active jobs) recovered
without manual intervention. All synthetic shared records, the temporary test
worksheet and local test container were removed. Backup/evidence receipts remain.
The initial shared store was empty after synthetic-fixture cleanup. The subsequent
historical import populated it with the 31 real records described above.

## Historical import evidence and operator boundary

`firestore_import.py` converts the private snapshot into the existing models and
validates all rows before writing. It preserves the two document ObjectIds,
authors, content, chunks, versions, dates, prompt statuses and available links.
Firestore's non-ObjectId keys map deterministically to Mongo ObjectIds; the private
receipt records every original path and destination ID. Source-only metadata is
retained in the full original archive, rather than injected into strict models.
Six legacy prompts reference absent scratchpads. Those unresolved source links
are recorded in the receipt/archive and left null in Mongo so library reads do
not fail. No missing scratchpad was invented, and no source reference was erased.

The operator took the existing exclusive database lock, backed up AWS before
import, and performed additive inserts with conflict detection. Retrying added
zero duplicates; 17 authenticated API read checks and all model readbacks passed.
Six focused importer tests cover stable mappings, checksum integrity, owner
mapping, unresolved references, retries and conflict rejection before insertion.

Private source export/receipts live in ignored
`abscribe_backend/instance/shared-migration/20261031/firestore-source/` and on the
host under `/data/shared-migration/firestore-20261031/`. Original export archive:
`s3://prompthive-dev-jobs-127859764376-us-west-1/shared-backups/firestore-source-20261031/70f19a3f3895e157ca4242e5c70ea3b4b9b2a45197373123fe31367d0e309997.zip`.
A fresh BSON backup of the migrated database,
`shared-backups/20261031T195814Z-1fbb7c5c.tar.gz`, was downloaded/hash-checked and
restored into an isolated disposable database. Content and indexes matched; only
the disposable restore database was removed afterward.

Campus independence was tested with a temporary local Vite frontend whose legacy
API/proxy target was deliberately `http://127.0.0.1:9`, with AWS-only mode enabled.
It reused the existing verified AWS SSM tunnel (auto-tunnel disabled on this
second Vite process). Real browser checks loaded migrated documents, both active
historical prompts and Course Materials; AWS health, model list and approved
Sheets reads succeeded while the legacy proxy failed. Thirteen routing/proxy
tests passed. This is an application routing test, not a machine-wide network
firewall test. No new paid generation/ingestion/publication was performed.


### Event timestamps and chronological reads

Every new question-generation and difficulty event has `timestamp` and the
backward-compatible `serverTimestamp`, both native Firestore server timestamps
resolved at commit. `clientTimestamp` is the browser's action time and is not
trusted for ordering. Existing events already contain `serverTimestamp`; no
historical records are rewritten.

Firestore has no insertion order. Its console's default document-ID list is not
chronological. In Firebase Query builder, select `PromptHive/dev/questionGenerations`
(or `difficultyEstimates`) and order by **serverTimestamp ascending** for oldest
at the top and newest at the bottom. Use `serverTimestamp` rather than the new
alias to include existing records.

`aws/shared/read_logs.py` provides the same ordering for operator reads: it queries
the latest 100 records by serverTimestamp descending, then reverses that bounded
window. Set `--limit` from 1 to 1000. Run it inside the configured materials
container after deploying the updated logger, or locally with the backend on
PYTHONPATH and its existing server-side credentials. Output contains research
records and should be kept private. It performs no writes or model calls.
