# Course Materials on one AWS host

> Current integration: processing and publishing are enabled on the existing persistent host. The instructor login also protects shared storage and short API requests. The new HTTPS mode replaces author-side SSM tunnels; operator SSM administration remains. See [HTTPS access](../access/README.md). Earlier migration snapshots below retain their original switch values as historical evidence.

The **Step 3b host, data, sign-in and isolated live workflow are verified**. The
operator selected one EC2 host plus EBS to preserve the existing SQLite/API/worker
workflow. It does not change the difficulty Batch deployment or OATutor Lambda.

## Current status (2026-10-31 Pacific)

The same host also runs the shared Mongo workflows described in
[the shared-storage runbook](../shared/README.md), which records the current image
pin and backup configuration. The previous image pins below are historical.

The approved EC2 workflow passed real browser upload, BDA/OpenAI compilation,
validation, review, CLI publication and Oski retrieval in both the selected lesson
and course Office Hours. An unrelated course received no reference. Processing
and publication are restored to `0`; no ongoing ingestion is enabled. The isolated
test material remains published. See [targets, evidence and limits](LIVE_TEST_2026-10-31.md).

Before the test, `reconcile.py` preserved the **entire** unpublished CLI working
tree at `/data/preserved-cli-20261031` (host
`/srv/prompthive/materials/store/preserved-cli-20261031`). This retains 154 PDFs,
156 compiled JSON files, BDA output/assets and the 14 manifest edits. Imported
review snapshots and SQLite remain unchanged. The active `/data/pipeline` was
initialized from exact runtime S3 configuration after target/hash/recovery checks.
This resolves the former sync blocker without publishing or discarding drafts.
The receipt is `/data/reconciliation/preserved-cli-20261031.json`.

Do not merge archived compiled files back into the active tree casually:
`publish-docs` publishes local artifacts globally. Manual publishers must use this
same active PromptHive pipeline and coordination. An old OATutor checkout can
still overwrite shared S3 configuration; its arbitrary writes are not protected
by this host's lock. Keep one active publisher for this pilot.

The following sections describe earlier migration stages; their disabled-service
and no-live-call statements refer to those stages.

## Earlier development deployment status (2026-10-30 Pacific)

### Existing CLI library imported (2026-10-31 Pacific)

All 154 migrated manifest documents are now real, read-only library records with
prepared paginated reviews. Original document IDs, titles, types, visibility and
source metadata were preserved. Lesson bindings determine course names; three
unassigned records retain their manifest course code rather than a guessed course:
`data100-disc03`, `math1b-04`, `math1b-13`. Duplicate lesson variants are deduplicated
for display without changing coursePlans.json.

The importer used the bundled validator; all 154 local outputs passed structural
validation. Runtime S3 GETs found all 154 document identities, but none of their
compiled hashes matched the local re-ingested files. Runtime asset integrity was
not verified. Accordingly, records are labelled **Imported**, not Published, and
runtime observations are separate from approval/publication. No extraction,
compilation, model calls, assignments, S3 writes or publication occurred.

The import ran offline under the host lock, backed up SQLite under
`/data/import-reports/`, copied compiled/asset review snapshots and recorded its
per-document report there. Existing/deleted records are skipped on repeat imports;
unowned or differing workspaces are never overwritten. Imported records permit
viewing and recoverable library deletion, but cannot queue processing, edit
assignments, approve or publish. Original pipeline files remain unchanged.

Operator entrypoint: `python /app/manage.py import-materials --owner <active-admin-email>`
previews the import; add `--apply` to register records. Stop the service and run the
image with the same configuration/secrets and data mounts; an active service owns
the lock and prevents import. Do not run it from an active service's `docker exec`.
This is an operator migration command, not another instructor upload step.

The current image digest is
`sha256:3c6e6977bcfc40a68cf4fb5d0e64feaaef21484be1ef90822195c2107fdcf734`.
102 backend tests, 63 frontend tests, build-context checks and the frontend build
passed. Browser checks verified 154 visible entries, search, review pagination and
authenticated source images. The administrator has signed in successfully.
At that import stage processing/publication were disabled and 14 unpublished
manifest edits blocked sync. The preservation/reconciliation above resolved it.

Initial migration: all **7,166 files** were restored with verified checksums, including
154 PDFs. Source data and the private local backup in `instance/backups/` remain
intact; the EC2 archive is at `/srv/prompthive/materials/migration-20261030.tar.gz`.
Only the named temporary S3 migration object was removed after successful restore.
The source has no upload job records, so the migrated UI library also has none;
compiled files were preserved rather than turned into simulated upload records.

API and worker now run under systemd with processing/publication at `0`. The local
frontend reaches them through the SSM tunnel on port 8082; anonymous API access
returns 401. `gharijanto@berkeley.edu` has an explicit all-course admin grant but
was initially inactive; the user has since set the password privately with the
interactive `--admin` CLI below and successfully signed in. No password was generated or sent through chat. Ordinary accounts remain
scoped; the backend suite now has 96 passing tests, including admin grant/downgrade/
revocation. All 58 frontend tests and the production build pass.

The current pinned image digest is
`sha256:d18d5677f996f71a9bc26ca7922ae630cced34310f3654730f283fddc1dae514`.
It fixes a runtime Node credential-chain error by giving UID 10001 a real OS home
directory. Run `python3 aws/course-materials/check_image.py <image>` to reproduce
the offline clean-environment check. The temporary local SSM client is under
`/private/tmp/ph-ssm-client/bin`; add it to PATH for the current session, or install
the official AWS client persistently for regular use.

**Former blocker (resolved above):** runtime sync initially refused 14 unpublished local
manifest edits (13 Data 100 source paths and an Anthropology title). Runtime still
matches the saved baseline; course/lesson bindings match both copies. Do not reset
the edits. Reconciliation preserved the full draft tree; the later approved
isolated ingestion/publication test is recorded above.

### Initial infrastructure-only checks (before data migration)

Approved stack `prompthive-dev-course-materials` reached CREATE_COMPLETE in account
`127859764376`, `us-west-1a`. Instance `i-02705a5ecb344aa10` is SSM-online, with
encrypted 100-GiB data volume `vol-0f59e345bf0fc1977` mounted as ext4 at
`/srv/prompthive/materials`. The security group has no inbound rules.

The host successfully pulled the approved image digest
`sha256:292756722d5ea46346889fa6d5e1e7362bb0a1d61021a6555211cfb0fd4f5914`
from the existing PromptHive ECR repository. A temporary configuration-only
container verified access to the existing model secret and generated session
secret, Node v22.23.4, hosted mode and both processing/publication switches at `0`.
No secret values were printed. The application service remains inactive; no data
store was transferred or initialized, and no ingestion/publication ran.

The approved localhost POST CORS rule was merged into `oatutor-course-docs-bucket`
(no previous rules existed). Real S3 preflight from `http://localhost:5173` returns
HTTP 200. The previous and applied configurations and deployment receipts are
saved privately under `abscribe_backend/instance/deployments/`.

These infrastructure-only checks preceded the data migration described above.
Paid processing/publication still needs a separate isolated-test approval. The
existing campus backend has not been retired.

## Boundaries

- One x86 EC2 instance (`t3.medium` by default), one encrypted 100-GiB gp3 data
  volume, a small VPC/public subnet for HTTPS egress, no inbound security-group
  rules, an instance role and a 14-day CloudWatch log group. This is continuously
  billed EC2/EBS/public IPv4, not on-demand Fargate.
- No public API, load balancer, NAT gateway, new course catalog or database rewrite.
  AWS Systems Manager forwards the API's loopback port to the operator's computer.
  See the [AWS Session Manager port-forwarding instructions](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-sessions-start.html).
- One container runs the existing Gunicorn API and external Python worker. If
  either exits, the supervisor stops its sibling and systemd restarts the pair.
  Both receive identical configuration/secrets. A host lock prevents a second
  container from using the same store. The existing SQLite leases and Node
  publication lock/journals remain the job/recovery authority.
- Host EBS mount: `/srv/prompthive/materials`; private store within it: `store/`.
  Container `/data` maps to that store, `/data/pipeline` to managed pipeline state.
  The service refuses to start without the volume mounted. Code/dependencies live
  in the image under `/app`, never in an OATutor checkout.
- Retain the EBS volume and session secret on deletion/replacement. Root disk is
  disposable. A retained volume is not a backup: make an offline archive and/or a
  quiesced EBS snapshot before changes. Snapshots are not scheduled by this template.
- Fetch the existing API secret for `OPENAI_API_KEY`. Generate a separate retained
  session secret (`<stack-name>/session`) unless `MaterialsSecretArn` is supplied.
  Credentials never enter the image, user data, Docker arguments or configuration
  JSON. No changes to the existing API secret are needed.
- Hosted mode forces `LOCAL_DEV=0`, S3 uploads and secure instructor sessions.
  Retain existing course permissions/accounts. New accounts use the existing
  interactive CLI; there is no public signup. Processing/publishing default to `0`.

## Build and local checks

From the repo root:

```sh
docker build --platform linux/amd64 -f aws/course-materials/Dockerfile \
  -t prompthive-course-materials:step3b .
python3 aws/course-materials/test_deployment.py -v
python aws/api/test_build_context.py -v  # Python environment with Docker SDK
cfn-lint aws/course-materials/template.yaml
```

The Docker source allowlist includes only application/pipeline code, schemas and
package files, excluding `.env`, instance data, PDFs, credentials and node_modules.
Both existing API/worker images still use explicit COPY lists. The Course Materials
backend suite now has 90 passing tests, including two checks that disabled
deployment switches preserve queued jobs/interrupted publication. The bundled
pipeline has 51 passing offline tests; the new deployment/migration suite has 8.

## Before deployment: approval and data inventory

No resource creation, image push, paid extraction or publication is authorized by
building this package. Approve the actual stack, image digest and targets first.
Proposed development targets are account `127859764376`, profile `oatutor-docs`,
region `us-west-1`, stack `prompthive-dev-course-materials`, existing PromptHive
ECR repository `prompthivedev33675c70/api72664dc0repo` with a new materials tag.

Keep these already configured resource targets:

- Upload and BDA staging: `oatutor-course-docs-bucket`, `us-west-2`.
- BDA project: `arn:aws:bedrock:us-west-2:127859764376:data-automation-project/c41dab0e65bf`.
- BDA profile: `arn:aws:bedrock:us-west-2:127859764376:data-automation-profile/us.data-automation-v1`.
- Runtime: `oatutor-runtime-course-docs`, `us-west-1`, prefix `documents`.
- Model secret: `arn:aws:secretsmanager:us-west-1:127859764376:secret:prompthive/dev/api-lepKBk`.

Upload keys stay `prompthive/uploads/<id>/source.pdf`; BDA temporary keys remain
`bda-temp/<id>/<run>/...`; runtime JSON/assets/configuration keep their existing
keys. The role allows BDA temporary-object cleanup, but no runtime deletes.
Actual IAM/BDA and bucket-policy/CORS access must be verified at deployment.
Existing buckets/resources are neither created nor modified by this stack.
The IAM policy includes the existing US BDA profile's routing regions, as required
by [AWS BDA cross-region permissions](https://docs.aws.amazon.com/bedrock/latest/userguide/bda-cris.html).

Read-only checks found both existing buckets use AES256 server-side encryption,
and available deployment zones include `us-west-1a` and `us-west-1b`. The upload
bucket had **no CORS configuration** before deployment. The approved
`upload-cors.json` rule is now applied and verified. For subsequent changes,
re-read the current configuration and merge/preserve any added rules; do not
blindly replace a newer policy.

The configured local data store was inspected on 2026-10-30: about 5.1 GB, no saved
material jobs, and only `runtime.json`/`baseline.json` in publication state. This
does not justify deleting its PDFs or skipping the final migration inventory.
Recheck the configured `COURSE_MATERIALS_DATA_DIR` and any separate
`COURSE_MATERIALS_PIPELINE_DATA_DIR` before migration. The backup utility covers
one entire data directory; if pipeline storage is external, stop and explicitly
include it in the migration rather than silently leaving it behind.

## Offline backup and restore

1. Stop BOTH old API and worker; keep them stopped for the final transfer. Do not
   start another publisher. Wait for active paid work to finish/reconcile first.
2. Back up the exact configured store, outside that directory:

   ```sh
   python3 aws/course-materials/storage.py backup \
     --data /absolute/configured/course-materials \
     --output /private/tmp/course-materials-migration.tar.gz --services-stopped
   ```

   The acknowledgement is necessary for legacy processes that do not hold the new
   host lock. The tool checks SQLite integrity, refuses active jobs and symlinks,
   creates a SQLite backup, and hashes all files. Pending inactive recovery journals,
   instructor password hashes, raw PDFs, reviews and unrelated bindings are retained.
   Archive permissions are `0600`. Never commit or publicly share it.
3. Transfer privately after explicit approval. One option is a single temporary
   archive at `s3://oatutor-course-docs-bucket/prompthive/uploads/migration/<unique-name>.tar.gz`,
   using HTTPS and server-side encryption. The host can read that exact prefix.
   Preserve a local backup; remove only the named temporary cloud object after
   restored checksums and record counts are verified. Do not grant public access
   or alter the bucket's policy/CORS to transfer a backup.
4. In an SSM operator session, verify `mountpoint /srv/prompthive/materials` and
   `systemctl is-active prompthive-materials` (must be inactive). Restore to the new
   `store/` directory using the same `storage.py` script (transfer this public script
   separately, or copy it from the image):

   ```sh
   python3 storage.py restore --archive /srv/prompthive/materials/migration.tar.gz \
     --data /srv/prompthive/materials/store
   chown -R 10001:10001 /srv/prompthive/materials/store
   ```

   Restore verifies every checksum and SQLite integrity before exposing the store,
   rejects traversal/symlinks/duplicates, and never overwrites an existing directory.
   If deliberately starting empty instead, explicitly create/chown `store/`; the
   worker will sync the authoritative runtime configuration after startup.
5. Verify recovery files, counts, instructor scopes and config hashes before enabling
   processing or publishing. Do not erase PID locks or journals during migration.
   Old-host PID ownership can require explicit operator recovery; the current lock
   code fails closed if a PID is reused. A journal must be reconciled, not discarded.

## Provision the host (after approval)

Push the tested materials image to the existing ECR repository with a distinct
tag and resolve its immutable digest, as done for the difficulty worker. Choose an
available AZ in `us-west-1`; a recovered volume must be in that same AZ.

```sh
aws cloudformation deploy --profile oatutor-docs --region us-west-1 \
  --stack-name prompthive-dev-course-materials \
  --template-file aws/course-materials/template.yaml --capabilities CAPABILITY_IAM \
  --parameter-overrides \
    ImageUri=<approved-ECR-digest-URI> AvailabilityZone=<verified-AZ> \
    InitializeNewVolume=true \
    ApiSecretArn=arn:aws:secretsmanager:us-west-1:127859764376:secret:prompthive/dev/api-lepKBk \
    UploadBucket=oatutor-course-docs-bucket UploadRegion=us-west-2 \
    StagingBucket=oatutor-course-docs-bucket CompileRegion=us-west-2 \
    RuntimeBucket=oatutor-runtime-course-docs RuntimeRegion=us-west-1 RuntimePrefix=documents \
    BdaProjectArn=arn:aws:bedrock:us-west-2:127859764376:data-automation-project/c41dab0e65bf \
    BdaProfileArn=arn:aws:bedrock:us-west-2:127859764376:data-automation-profile/us.data-automation-v1
```

The bootstrap identifies EBS by its volume serial, never by NVMe discovery order.
Formatting is allowed only for a new, signature-free stack-owned volume when
explicitly enabled. Existing volumes are never formatted. AWS can report
CREATE_COMPLETE before bootstrap finishes: inspect `/var/log/cloud-init-output.log`
and `/var/log/cfn-init.log`, verify the exact mounted volume, then restore/provision.
The service is deliberately **not started or enabled by bootstrap**.

After verifying the store, `systemctl enable --now prompthive-materials`. Confirm the
container is healthy and the worker heartbeat/catalog load. Provision instructors
interactively using the exact authoritative course names (passwords never in chat
or command arguments):

```sh
docker exec -it prompthive-materials python /app/manage.py account instructor@example.edu \
  --course 'Exact authoritative course name'
```

Existing recovered accounts require no reprovisioning. New sessions use the hosted
secret; old browser sessions must sign in again. The same wrapper exposes the
existing `recover` CLI, without inventing a second recovery procedure. For approved
manual CLI operations, `python /app/manage.py pipeline <existing-npm-script>` runs
the bundled script with the same environment and `/data` paths. Manual publication
must still use its coordinator; never run it against a second independent store.

An explicitly provisioned administrator can access current/future courses and
create courses through the existing UI. This is a separate, server-managed grant;
ordinary instructor accounts remain restricted to their named courses. Use:

```sh
docker exec -it prompthive-materials python /app/manage.py account gharijanto@berkeley.edu --admin
```

The operator must enter and confirm the password privately in that terminal.
There is no minimum password length in this setup command; empty passwords and
mismatched confirmation are rejected. Stored passwords remain hashed. The former
12-character minimum was a Course Materials CLI rule, not a PromptHive framework
requirement.
Provisioning without `--admin` removes an earlier admin grant; `--revoke` disables
the account and immediately invalidates its API/publication authorization. Sending
an `admin` value in browser requests cannot grant this permission.

## Local frontend connection and verification

The local Vite server can now maintain/reconnect its own tunnel. Set these
server-only values in the ignored `frontend/.env.development.local`:

```dotenv
PROMPTHIVE_MATERIALS_SSM_INSTANCE=i-02705a5ecb344aa10
PROMPTHIVE_MATERIALS_SSM_REGION=us-west-1
# Only needed when the plugin is not already on PATH:
PROMPTHIVE_SSM_PLUGIN_DIR=/private/tmp/ph-ssm-client/bin
```

Vite starts the scoped AWS CLI forwarding session, retries disconnects, and stops
its process group when the dev server closes. It refuses to replace/adopt an
existing port-8082 listener. Do not also start a manual forwarding session on that
port when this option is enabled. The interactive SSM shell used for account setup
is separate and is unaffected. Keep AWS CLI/plugin/profile available locally;
install the plugin persistently for use after temporary files are removed.
Unavailable upstreams return actionable JSON 503 instead of Vite's blank 500.
The managed tunnel was verified through the actual frontend with `/session` HTTP
200; the frontend suite now has 63 passing tests and its production build passes.

The AWS CLI Session Manager plugin is required locally. Ensure local port 8082 is
free; stop the local API before forwarding to the EC2 host:

```sh
aws ssm start-session --profile oatutor-docs --region us-west-1 \
  --target <stack-InstanceId> --document-name AWS-StartPortForwardingSession \
  --parameters '{"portNumber":["8082"],"localPortNumber":["8082"]}'
```

Keep the existing Vite proxy target `http://127.0.0.1:8082`; open the frontend at
`http://localhost:5173/#/course-materials`. The browser calls its same-origin proxy,
including review images and session cookies. Hosted auth remains enabled even
though the API sees loopback traffic. A disposable local container/browser test
confirmed Secure-cookie login survives refresh on **localhost**; arbitrary HTTP
hostnames are not supported. A hosted frontend later requires HTTPS.

First verify login, wrong-course denial, saved records/reviews/images and readiness
with processing/publishing off. Check presigned-upload POST CORS permits the actual
localhost origin; do not silently modify an existing bucket. Then approve ONE
isolated cloud PDF/course/lesson test before enabling paid processing/publication.
Verify upload bytes, review hashes, assignments, publication receipt, Oski lesson/
Office Hours access and unrelated-course isolation. Restart the service during an
approved run to check recovery. Browser close does not cancel work; SSM disconnect
does not stop the host. Campus retirement remains blocked on this real test and Mongo.

## Updates, backups and recovery

Stop the old service before changing images or transferring ownership. Back up the
store and record EBS ID/AZ, session secret ARN, image digest and runtime hashes.
After a stack metadata update, run `cfn-init` for resource `Host` again, then
`systemctl daemon-reload` and restart; cloud-init is not an update mechanism.
Do not replace the instance with a mounted/in-use data volume. For replacement,
stop/decommission the old writer, detach the retained volume, and pass its ID as
`ExistingDataVolumeId` in the same AZ. Preserve the session secret via
`MaterialsSecretArn`. Verify the mounted store before enabling the new service.

Keep one publisher, including manual CLI use. Publication still runs the bundled
CLI under the shared lock, uploads content before bindings and reconciles uncertain
activation. A stale OATutor checkout remains an independent external writer; stop
using it against this runtime target. Rolling back the frontend proxy is not a
license to restart two workers/publishers. Never delete recovery state to clear an
error, or claim a failed command proves that runtime activation did not occur.
