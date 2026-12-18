# Self-hosted image releases

Use **Self-Hosted AppFlowy Cloud Docker Images** or **Build Admin Frontend Docker Image**
from `main`. The release version and branch inputs are public. Do not put sensitive data
in these fields. Docker-CI dispatches one private run and reports its outcome. The commercial
release receiver continues to use the public run ID. Only successful release runs request
deployment updates. Cloud test builds and tags ending in `_test` skip latest and those updates.

## Read the public run summary

Open **Summary** on the Docker-CI run to see the number of images pushed and a row for each
image with its published platforms. A full Cloud release shows **10 images pushed** and
**20 platform images** on AMD64 and ARM64. Cloud includes Worker. Backup has separate PG16,
PG17 and PG18 images. Admin counts premium and public destinations separately. Local test
dependencies and additional tags such as `latest` do not add images.

The count uses the public selectors only after the exact private run and its `publish` job
succeed. Each publisher requires every selected image and platform to succeed. Keep the job
name stable in both private repositories. Docker-CI checks the job metadata for that run
attempt and writes only a confirmation flag. Detailed test results stay in the private run.
A failed or unverifiable publication has no confirmed count and can leave partial tags.
Standalone Search in build-only mode reports zero pushes.

## Setup

1. Install `.github/workflows/publish_self_host_images.yml` on `main` in both private
   repositories first. Confirm registry credentials there.
2. In Docker-CI, configure two GitHub environments named `AppFlowy-Cloud-Premium` and
   `AppFlowy-Admin`. Allow deployments from the **main branch only**, with no tag rule.
   Give each environment its own `RELEASE_ACTIONS_TOKEN` with Actions read/write on only
   the matching repository. Never set this as a repository or organization secret.
   The public notification step still uses `PUBLIC_REPO_TOKEN` for the commercial receiver.
3. Land the public callers together with the reusable workflow. Retire the old source
   credential at its issuer. Leave the standalone Search and Web workflows disabled.
4. After enabling each intended entry point, use a fresh `_test` tag and turn off latest
   for the first check. Test tags publish real runtime images. Verify the expected
   architectures, private job results and absence of public Actions artifacts and caches
   before using an ordinary release tag.

For a failed or cancelled request, check the matching private workflow before retrying.
A dispatch timeout can leave a running publisher. A cancelled publisher may already have
written registry tags. Do not rerun old workflows with private checkout credentials.

## Offline checks

Run `actionlint` and `python3 -B tests/test_private_build.py` with PyYAML and Node.js installed.
The tests substitute GitHub responses and never dispatch or publish anything.
