# Authenticated HTTPS access

This is the API entry point, **not frontend hosting**. The frontend can stay local
and the repository can stay private. GitHub Pages is a later, separately approved
frontend deployment.

## Request path

Local frontend → CloudFront HTTPS (caching disabled) → private EC2 origin on 8082.
The existing instructor login protects Course Materials and shared storage. The
same login now protects `/aws-api/*`; EC2 signs these requests to the existing
IAM-only Lambda Function URL with its instance role. Authors do not need AWS keys,
SSM, or access to AWS Console. Operators still use SSM for administration.

CloudFront supplies an AWS HTTPS hostname without a custom domain or certificate.
Its VPC origin uses the existing EC2 host, not another server or load balancer.
After creation, restrict port 8082 to the AWS-managed
`CloudFront-VPCOrigins-Service-SG`; the managed prefix list is only a bootstrap
rule. MongoDB remains bound to loopback. Do not open either port to the Internet.
No API response is cached. Cookies, Authorization, query strings and streaming
responses are forwarded. Requests are not automatically retried by the gateway.

## Local frontend

Get `ApiUrl` from the deployed `prompthive-dev-access` stack, then set this
**server-side Vite setting** in the ignored `frontend/.env.development.local`:

```dotenv
PROMPTHIVE_AUTHENTICATED_API_URL=https://DISTRIBUTION.cloudfront.net
```

Run the frontend with Node 22 (`npm ci`, `npm start` from `frontend`). This mode
disables the old laptop AWS signing proxy and automatic SSM tunnel. Browser API
paths remain `/aws-api`, `/api/shared`, and `/api/course-materials`; Vite proxies
all three to the authenticated HTTPS origin. Sign in on Course Materials using
the existing instructor account, then use Authoring or Editable documents.

## Account boundary

No public signup is exposed. A designated operator with permission to start an
SSM session on the PromptHive host can provision accounts:

```sh
sudo docker exec -it prompthive-materials python /app/manage.py account author@example.edu --course 'Exact course name'
# Grant all-course administrator access only deliberately:
sudo docker exec -it prompthive-materials python /app/manage.py account admin@example.edu --admin
# Disable an account:
sudo docker exec -it prompthive-materials python /app/manage.py account author@example.edu --revoke
```

Passwords are entered interactively, never in command arguments or chat. SQLite
on encrypted EBS stores password hashes and permissions. Login issues an opaque
8-hour token: the browser keeps it in tab-scoped sessionStorage, and the server
stores only its hash. Logout revokes the presented token. Revocation and password
reset invalidate that account's tokens; every request checks current access.
New signed cookies also bind to the credential version. Pre-upgrade cookies
expire normally. The existing loopback-only development mode remains available;
it must stay disabled on the AWS host.

## Shared-password Authoring

The alternative sign-in is opt-in. Add `PROMPTHIVE_AUTHOR_PASSWORD` as a string
in the existing Course Materials session secret and reload the EC2 application
after deploying the new image. Use a fresh random value and share it privately.
Omit the key to keep account-only login. Optionally add
`PROMPTHIVE_AUTHOR_EMAILS` as a comma-separated list in that secret to limit
accepted email labels and catch typos. Any email domain is accepted otherwise.

Email addresses are trimmed and lowercased. The address is self-reported and
does not prove mailbox ownership. Shared-password sessions grant Authoring,
including the prompt library, and do not inherit roles associated with the
entered email. Course Materials, Editable Documents and administrative tools
continue to require separate instructor credentials. Shared sessions use the
existing login rate limiter and eight-hour hashed-token storage. Removing or
rotating the shared password invalidates its sessions after configuration reload.

The EC2 service writes request activity to CloudWatch with the email label,
a separate session ID, the route and HTTP status. Request bodies, URLs with
query parameters, passwords and access tokens are omitted. Generation and
difficulty Firestore events also record `authorEmail` and `authorSessionId` with
the existing server timestamps. Treat these labels as self-reported and restrict
access to the logs.

Release the EC2 gateway, Lambda API and Batch worker images plus the Pages
frontend before enabling the shared password. Update the API CloudFormation
stack with the new worker definition ARN so Lambda's configuration and IAM
policy agree. Use a synthetic authoring run to verify the same email and session
ID appear on generation and difficulty records, and verify the shared session
receives a 403 on Course Materials.

## Logs and durable storage

`PROMPTHIVE_EVENT_LOGGING=firestore` enables the existing lab logger in Lambda and
the difficulty worker. Its destination remains `oatutor-askoski`,
`PromptHive/dev/questionGenerations` and `difficultyEstimates`. Credentials come
from the existing API secret through a private temporary Google JSON file. Logs
are confirmed before returning completion; timeout reports `unconfirmed`, not
success. A logging failure does not discard a completed model result. Structured
question responses retain their format; `X-PromptHive-Event-Log` reports logging
status. Difficulty results include `eventLogging`.

Shared prompts/documents/recipes/feedback remain in the existing MongoDB on EBS;
PDF jobs/review files remain in the existing durable SQLite/filesystem store.
Existing S3 buckets, BDA resources, runtime formats and Oski are unchanged.
Deployment must preserve the mounted disk, session secret and database secret.
Do not revert to a pre-gateway image while this HTTPS entry point is enabled.

## Verification and later frontend deployment

Check anonymous requests return 401 for all three API families. With login, check
shared save/readback, Sheets operations, review images/downloads, generation SSE,
and saved difficulty-job status after refresh. Confirm token expiry/logout and
an untrusted-origin write are rejected. Use only synthetic data and an approved
test spreadsheet; approve paid model/BDA calls and publication separately.

A later GitHub Pages deployment will use its own frontend URL (for example
`https://cahlr.github.io/PromptHive/`) and this separate API origin. Add only the
approved frontend origin to API CORS and the direct-upload bucket CORS, configure
frontend API bases for that HTTPS origin, and verify cross-site login, review
images and uploads there. **This runbook does not enable Pages, make the repo
public, or authorize retiring Quadro.**

## Verified deployment — 2026-11-04

- Stack: `prompthive-dev-access`, account `127859764376`, region `us-west-1`.
- API origin: `https://d314a7f4agzoc4.cloudfront.net` (distribution `EG1S4Y7INUG53`).
- Private origin: existing host `i-02705a5ecb344aa10`; its only inbound rule is
  TCP 8082 from service group `sg-06d85616b93ea5f54`, with no public CIDR rule.
- All three anonymous API families rejected requests with 401. Authenticated
  health/models/catalog/materials/shared reads passed, as did token revocation,
  trusted-origin preflight and untrusted-origin write rejection.
- All 155 material records were retained. Published JSON and source-image
  downloads matched immutable stored SHA-256 hashes. No unresolved publication
  recovery marker was present; processing/publication readiness was enabled.
- Twenty-two shared save/read/update checks passed over HTTPS. Test-only
  documents, chunks/versions, feedback, recipes, prompts and scratchpads were
  removed afterward; pre-existing database records matched their original hashes.
- Sheets create/append/read/update/delete-row calls passed through HTTPS using a
  temporary tab in the approved test workbook. The empty test tab was removed;
  the original Sheet1 properties were unchanged.
- Browser checks: the local UI loaded the published review and its lazy source
  image through HTTPS. A second frontend, configured with a nonexistent AWS
  profile, loaded Course Materials, the two historical shared documents, and
  the approved test workbook/Sheet1. The previous SSM tunnel was no longer running.
- Existing lab logger helpers saved/read back both Firestore event schemas without
  model calls; all synthetic transport fixtures were removed.
- Backend: 178 focused tests passed. Frontend: 69 tests and Node 22 production
  build passed. Deployment checks and Docker build-context exclusion checks passed.

## Approved paid smoke test — 2026-11-06

Through the authenticated HTTPS endpoint, one question-generation request
returned one question, and one hint request returned hints. The chat request
returned an SSE stream without an error event, but its text did not exactly
match the requested phrase. No request was repeated.

The single difficulty job (`c70d940a22064ff9a730425e03097f56`) succeeded and
its saved result was retrieved through HTTPS. Three of four synthetic items
received scores; one was left unscored because responses had zero variance.
Both generation and difficulty logs reported `saved` and were read back
from the lab Firestore project.

No PDF ingestion or publication was run. GitHub Pages and cross-site access
from its future origin remain unverified and disabled pending approval.
