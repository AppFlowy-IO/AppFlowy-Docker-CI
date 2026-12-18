"""Exercise the workflow scripts offline with synthetic GitHub responses."""

import json
import shutil
from pathlib import Path
import subprocess
import unittest

import yaml


WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"


def jobs(name):
    return yaml.safe_load((WORKFLOWS / (name + ".yml")).read_text())["jobs"]


def dispatch(case):
    step = jobs("private_image_build")["release"]["steps"][-1]["run"]
    script = step.split("<<'NODE'\n")[1].rsplit("\nNODE", 1)[0]
    # No credentials, network or wall-clock sleeps in the tests.
    script = script.replace("import { setTimeout as wait } from 'node:timers/promises';",
                            "const wait = async () => {};")
    mock = r"""
    const calls = [];
    const scenario = process.argv[2];
    process.on('exit', () => console.log(JSON.stringify(calls)));
    globalThis.fetch = async (url, options) => {
      calls.push([url.split('/actions/')[1], options.method, JSON.parse(options.body || '{}')]);
      const respond = data => ({ok:true, status:200, json:async()=>data});
      if (url.endsWith('/dispatches')) {
        if (scenario === 'ambiguous') throw new Error('private-response');
        return respond({workflow_run_id: scenario === 'missing' ? null : 123});
      }
      if (url.endsWith('/cancel')) return {ok:true,status:202,json:async()=>({})};
      if (scenario === 'transient' && calls.length === 2) return {ok:false};
      if (scenario === 'cancel') {
        process.emit('SIGINT');
        await new Promise(() => {});
      }
      return respond({
        id: scenario === 'wrong' ? 999 : 123,
        head_branch:scenario === 'other-branch' ? 'other' : 'main',
        path:'.github/workflows/publish_self_host_images.yml', event:'workflow_dispatch',
        status:'completed', conclusion:scenario === 'failed' ? 'failure' : 'success',
        display_title:'private-response',
      });
    };
    """
    return subprocess.run(
        [shutil.which("node"), "--input-type=module", "-", case],
        input=mock + script, text=True, capture_output=True,
        env={"TARGET": "AppFlowy-Admin", "REQUEST": '{"tag_name":"v1"}', "ACTIONS_TOKEN": "fake"},
    )


class Dispatch(unittest.TestCase):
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
        self.assertEqual(release["environment"], "${{ inputs.repository }}")

    def test_public_workflows_have_no_source_or_storage_steps(self):
        for name, target in [("self_host_cloud_docker", "AppFlowy-Cloud-Premium"),
                             ("admin_frontend_docker", "AppFlowy-Admin")]:
            release = jobs(name)
            self.assertEqual(set(release), {"build", "notify_selfhost"})
            self.assertEqual(release["build"]["uses"], "./.github/workflows/private_image_build.yml")
            self.assertEqual(release["build"]["with"]["repository"], target)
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
                     "cancel", "failed"]:
            with self.subTest(case=case):
                result = dispatch(case)
                self.assertNotIn("private-response", result.stdout + result.stderr)
                self.assertEqual(result.returncode == 0, case in ("success", "transient"), result)
                calls = json.loads(result.stdout.splitlines()[-1])
                self.assertEqual(calls[0], ["workflows/publish_self_host_images.yml/dispatches",
                                            "POST", {"ref": "main", "inputs": {
                                                "request": '{"tag_name":"v1"}'}}])
                self.assertEqual(sum(c[0].endswith("dispatches") for c in calls), 1)
                if case in ("ambiguous", "missing"):
                    self.assertEqual(len(calls), 1)
                else:
                    self.assertEqual(calls[1][:2], ["runs/123", "GET"])
                if case == "cancel":
                    self.assertEqual(calls[-1][:2], ["runs/123/cancel", "POST"])

    def test_commercial_notification_uses_public_run_and_selected_images(self):
        for name, source, expected in [
            ("self_host_cloud_docker", "cloud", ["appflowy_cloud", "appflowy_worker", "ai"]),
            ("admin_frontend_docker", "admin", ["admin_frontend"]),
        ]:
            script = jobs(name)["notify_selfhost"]["steps"][0]["with"]["script"]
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
            self.assertEqual(payload["source"], source)
            self.assertEqual(payload["services"], expected)
            self.assertEqual(payload["source_url"],
                             "https://github.com/AppFlowy-IO/AppFlowy-Docker-CI/actions/runs/123")


if __name__ == "__main__":
    unittest.main()
