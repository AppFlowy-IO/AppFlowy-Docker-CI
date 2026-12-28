"""Exercise the workflow scripts offline with synthetic GitHub responses."""

import json
import shutil
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"


def jobs(name):
    return yaml.safe_load((WORKFLOWS / (name + ".yml")).read_text())["jobs"]


def dispatch(case, request='{"push_appflowy_cloud":true}'):
    steps = jobs("private_image_build")["release"]["steps"]
    step = next(step for step in steps if step.get("id") == "dispatch")["run"]
    script = step.split("<<'NODE'\n")[1].rsplit("\nNODE", 1)[0]
    # No credentials, network or wall-clock sleeps in the tests.
    script = script.replace("import { setTimeout as wait } from 'node:timers/promises';",
                            "const wait = async () => {};")
    mock = r"""
    const calls = [];
    const scenario = process.argv[2];
    process.on('exit', () => console.log(JSON.stringify(calls)));
    globalThis.fetch = async (url, options) => {
      if (!url.startsWith('https://api.github.com/repos/AppFlowy-IO/AppFlowy-Cloud-Premium/actions/')) {
        throw new Error('Unexpected private repository');
      }
      calls.push([url.split('/actions/')[1], options.method, JSON.parse(options.body || '{}')]);
      const respond = data => ({ok:true, status:200, json:async()=>data});
      if (url.endsWith('/dispatches')) {
        if (scenario === 'ambiguous') throw new Error('private-response');
        return respond({workflow_run_id: scenario === 'missing' ? null : 123});
      }
      if (url.endsWith('/cancel')) return {ok:true,status:202,json:async()=>({})};
      if (scenario === 'transient' && calls.length === 2) return {ok:false};
      if (url.endsWith('/attempts/2/jobs?per_page=100')) {
        if (scenario === 'no-jobs') throw new Error('private-response');
        const job = {name:'publish', run_id:scenario === 'wrong-job' ? 999 : 123,
                     conclusion:scenario === 'skipped' ? 'skipped' : 'success'};
        const other = {name:'private-response', conclusion:'success'};
        return respond({jobs:scenario === 'duplicate' ? [job, job] : [other, job]});
      }
      if (scenario === 'cancel') {
        process.emit('SIGINT');
        await new Promise(() => {});
      }
      return respond({
        id: scenario === 'wrong' ? 999 : 123,
        run_attempt: 2,
        head_branch:scenario === 'other-branch' ? 'other' : 'main',
        path:'.github/workflows/publish_self_host_images.yml', event:'workflow_dispatch',
        status:'completed', conclusion:scenario === 'failed' ? 'failure' : 'success',
        display_title:'private-response',
      });
    };
    """
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "outputs"
        env = {"REQUEST": request}
        result = subprocess.run(
            [shutil.which("node"), "--input-type=module", "-", case],
            input=mock + script, text=True, capture_output=True,
            env=env | {"ACTIONS_TOKEN": "fake", "GITHUB_OUTPUT": str(output)},
        )
        if output.exists():
            assert output.read_text() == "published=true\n"
        summary = Path(tmp) / "summary"
        report = steps[-1]["run"].split("<<'NODE'\n")[1].rsplit("\nNODE", 1)[0]
        report_result = subprocess.run(
            [shutil.which("node"), "--input-type=module", "-"],
            input=report, text=True, capture_output=True, check=True,
            env=env | {"GITHUB_STEP_SUMMARY": str(summary),
                       "RESULT": "success" if result.returncode == 0 else "failure",
                       "PUBLISHED": "true" if output.exists() else ""},
        )
        assert report_result.stdout.strip() == summary.read_text().strip()
        return result, summary.read_text()


class Dispatch(unittest.TestCase):
    def test_gotrue_uses_private_builder_and_preserves_wrapper_branch(self):
        request = {"push_gotrue": True, "gotrue_branch": "stable",
                   "gotrue_repository": "other/repo", "gotrue_auth_ref": "other-branch"}
        result, _ = dispatch("success", json.dumps(request))
        self.assertEqual(result.returncode, 0, result)
        calls = json.loads(result.stdout.splitlines()[-1])
        request["gotrue_repository"] = "AppFlowy-IO/appflowy-auth"
        request["gotrue_auth_ref"] = "main"
        self.assertEqual(json.loads(calls[0][2]["inputs"]["request"]), request)
        for workflow in ("self_host_cloud_docker", "private_image_build"):
            self.assertNotIn("APPFLOWY_AUTH_READ_TOKEN", str(jobs(workflow)))

    def test_no_legacy_source_credentials_or_build_caches(self):
        for workflow in WORKFLOWS.glob("*.yml"):
            text = workflow.read_text()
            self.assertNotRegex(text, "ADMIN_GITHUB_TOKEN|cache-to:|cache-from:|actions/cache|"
                                "type=gha|actions/upload-artifact")
            if "actions/checkout@" in text:
                self.assertEqual(workflow.name, "appflowy_web_docker.yml")
                self.assertIn("repository: AppFlowy-IO/AppFlowy-Web", text)
                self.assertIn("persist-credentials: false", text)
        release = jobs("private_image_build")["release"]
        self.assertEqual(release["runs-on"], "ubuntu-24.04")
        self.assertEqual(release["environment"], "AppFlowy-Cloud-Premium")

    def test_public_workflows_have_no_source_or_storage_steps(self):
        self.assertFalse((WORKFLOWS / "admin_frontend_docker.yml").exists())
        release = jobs("self_host_cloud_docker")
        self.assertEqual(set(release), {"build", "notify_selfhost"})
        self.assertEqual(release["build"]["uses"], "./.github/workflows/private_image_build.yml")
        self.assertEqual(set(release["build"]["with"]), {"request"})
        self.assertEqual(release["build"]["secrets"], {
            "RELEASE_ACTIONS_TOKEN": "${{ secrets.RELEASE_ACTIONS_TOKEN }}",
        })
        self.assertEqual(release["notify_selfhost"]["needs"], "build")
        self.assertEqual(release["notify_selfhost"]["runs-on"], "ubuntu-24.04")
        self.assertIn("_test", release["notify_selfhost"]["if"])
        self.assertNotIn("always()", release["notify_selfhost"]["if"])
        combined = str(release) + str(jobs("private_image_build"))
        self.assertNotRegex(combined, "checkout@|docker/|ARTIFACT|ADMIN_GITHUB_TOKEN|"
                            "DOCKER_HUB|/logs|/artifacts|actions/cache|cache-to|cache-from")

    def test_dispatch_exact_run_and_fail_closed(self):
        for case in ["success", "transient", "ambiguous", "missing", "wrong", "other-branch",
                     "cancel", "failed", "skipped", "duplicate", "wrong-job", "no-jobs"]:
            with self.subTest(case=case):
                result, summary = dispatch(case)
                self.assertNotIn("private-response", result.stdout + result.stderr + summary)
                self.assertEqual(result.returncode == 0, case in ("success", "transient"), result)
                calls = json.loads(result.stdout.splitlines()[-1])
                self.assertEqual(calls[0], ["workflows/publish_self_host_images.yml/dispatches",
                                            "POST", {"ref": "main", "inputs": {
                                                "request": '{"push_appflowy_cloud":true}'}}])
                self.assertEqual(sum(c[0].endswith("dispatches") for c in calls), 1)
                if case in ("ambiguous", "missing"):
                    self.assertEqual(len(calls), 1)
                else:
                    self.assertEqual(calls[1][:2], ["runs/123", "GET"])
                if case == "cancel":
                    self.assertEqual(calls[-1][:2], ["runs/123/cancel", "POST"])
                if result.returncode == 0:
                    self.assertEqual(calls[-1][:2],
                                     ["runs/123/attempts/2/jobs?per_page=100", "GET"])
                    self.assertIn("| Cloud | Pushed |", summary)
                    self.assertIn("| Worker | Pushed |", summary)
                else:
                    self.assertIn("unconfirmed", summary)
                    self.assertNotIn("Pushed", summary)
                    self.assertNotIn("0 images", summary)

    def test_full_release_counts_images_once_per_variant(self):
        flags = {name: True for name in (
            "push_gotrue", "push_appflowy_cloud", "push_appflowy_ai", "push_appflowy_mcp",
            "push_appflowy_search", "push_appflowy_log_collector", "push_appflowy_backup",
            "tag_latest", "build_arm64",
        )}
        flags["custom_tag"] = "private-response\n::warning::injected"
        result, summary = dispatch("success", json.dumps(flags))
        self.assertEqual(result.returncode, 0)
        self.assertNotIn("private-response", summary)
        self.assertIn("10 images pushed", summary)
        self.assertIn("20 platform images", summary)
        self.assertEqual(summary.count(" Pushed |"), 20)
        for label in ("Cloud", "Worker", "AI", "Search", "MCP", "GoTrue", "Log collector",
                      "Backup PG16", "Backup PG17", "Backup PG18"):
            self.assertIn(f"| {label} | Pushed | Pushed |", summary)

    def test_selected_published_images_exclude_local_test_dependencies(self):
        for flags, labels in [
            ({"push_appflowy_ai": True, "test_build": True}, ["AI"]),
            ({"push_appflowy_cloud": True}, ["Cloud", "Worker"]),
        ]:
            result, summary = dispatch("success", json.dumps(flags))
            self.assertEqual(result.returncode, 0)
            self.assertEqual(summary.count(" Pushed |"), len(labels))
            self.assertNotIn("ARM64", summary)
            for label in labels:
                self.assertIn(f"| {label} | Pushed |", summary)

    def test_build_only_skips_publish_check_and_reports_zero(self):
        result, summary = dispatch("success", '{"push_appflowy_search":true,"build_only":true}')
        self.assertEqual(result.returncode, 0)
        self.assertNotIn("/jobs", result.stdout)
        self.assertIn("0 images pushed (build only)", summary)
        self.assertIn("| Search | Built locally |", summary)

    def test_commercial_notification_uses_public_run_and_selected_images(self):
        script = jobs("self_host_cloud_docker")["notify_selfhost"]["steps"][0]["with"]["script"]
        harness = """
        const context = {repo:{owner:'AppFlowy-IO', repo:'AppFlowy-Docker-CI'}, runId:123};
        const core = {notice() {}};
        const github = {rest:{repos:{
          getContent:async()=>({data:'services:\\n  postgres:\\n'}),
          createDispatchEvent:async (payload)=>console.log(JSON.stringify(payload)),
        }}};
        """
        run = subprocess.run([shutil.which("node"), "--input-type=module", "-"], input=harness + "\nawait (async () => {\n" + script + "\n})();",
                             env={"IMAGE_TAG":"1.0", "PUBLISH_CLOUD":"true", "PUBLISH_AI":"true",
                                  "PUBLISH_MCP":"true"}, text=True, capture_output=True, check=True)
        payload = json.loads(run.stdout)["client_payload"]
        self.assertEqual(payload["source"], "cloud")
        self.assertEqual(payload["services"], ["appflowy_cloud", "appflowy_worker", "ai"])
        self.assertEqual(payload["source_url"],
                         "https://github.com/AppFlowy-IO/AppFlowy-Docker-CI/actions/runs/123")


if __name__ == "__main__":
    unittest.main()
