# Self-hosted image releases

Run **Self-Hosted AppFlowy Cloud Docker Images** from `main`. Its release inputs are public.
Keep sensitive data out of those fields. Docker-CI dispatches the private Cloud build and
reports its result. Commercial uses the public run ID to verify a successful release.
Test builds and tags ending in `_test` skip `latest` and deployment updates.

Publish the Admin frontend from
[Build and Push Docker Image in AppFlowy-Admin](https://github.com/AppFlowy-IO/AppFlowy-Admin/actions/workflows/build_docker.yml).
That private workflow handles the images and notifies Commercial directly.

## Read the public run summary

Open **Summary** on the Docker-CI run to see the number of images pushed and a row for each
image with its published platforms. A full Cloud release shows **10 images pushed** and
**20 platform images** on AMD64 and ARM64. Cloud includes Worker. Backup has separate PG16,
PG17 and PG18 images. Local test dependencies and extra tags such as `latest` do not count.

The count uses the public selectors only after the exact private run and its `publish` job
succeed. Keep the Cloud publication job name stable. Docker-CI checks the job metadata for
that run attempt and writes only a confirmation flag. Detailed test results stay in the private run.
A failed or unverifiable publication has no confirmed count and can leave partial tags.
Standalone Search in build-only mode reports zero pushes.

## Retry a Cloud release

If a build or smoke test failed before publication, choose **Re-run failed jobs** on the
original **Docker-CI** run within 48 hours. The successful start job keeps a reference to
that private build. Docker-CI waits for an active attempt, verifies an existing success, or
requests one retry of the failed jobs. After publication succeeds, the usual commercial
notification can run. A retry in the private repository alone cannot send that notification.

**Re-run all jobs** starts a fresh build and can select newer branch revisions. Use it if the
original build inputs have expired or a runner lost them. A new release request is necessary
to pick up changes to this public workflow.

If dispatch was unconfirmed, the release was cancelled, or publication itself failed,
check the private run and registry before requesting a new build. Another build may still
be running or some tags may already have changed.

## Setup

GoTrue uses the same private builder as Cloud. The existing `gotrue_branch` input
selects the Cloud Premium wrapper branch. When GoTrue is selected, Premium
resolves the latest `AppFlowy-IO/appflowy-auth` commit on `main` once and uses
that SHA for both architectures. A new build can pick up a newer Auth commit
even if the wrapper stays the same. Check the image's `io.appflowy.gotrue.revision`
label for the exact version. Install the matching Premium workflow first.
Keep Auth read credentials exclusively in Premium. The public workflow
receives only release status.

1. Install `.github/workflows/publish_self_host_images.yml` on `main` in
   `AppFlowy-Cloud-Premium` first. Confirm registry credentials there.
2. Configure the `AppFlowy-Cloud-Premium` GitHub environment in Docker-CI.
   Allow deployments from the **main branch only**, with no tag rule.
   Give the environment a `RELEASE_ACTIONS_TOKEN` with Actions read/write on
   `AppFlowy-Cloud-Premium` only. Never set this as a repository or organization secret.
   The public notification step uses `PUBLIC_REPO_TOKEN` for the commercial receiver.
3. Land the Cloud caller together with the reusable workflow. Retire the old source
   credential at its issuer. Leave the standalone Search and Web workflows disabled.
4. After enabling the Cloud workflow, use a fresh `_test` tag and turn off latest
   for the first check. Test tags publish real runtime images. Verify the expected
   architectures, private job results and absence of public Actions artifacts and caches
   before using an ordinary release tag.

Do not rerun old workflows with private checkout credentials.

## Offline checks

Run `actionlint` and `python3 -B tests/test_private_build.py` with PyYAML and Node.js installed.
The tests substitute GitHub responses and never dispatch or publish anything.
