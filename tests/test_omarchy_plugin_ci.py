"""Shared Omarchy plugin CI: step reader, sync, canary preparation, image updater."""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / "omarchy-plugin"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(SHARED / "scripts"))
steps = load("woodpecker_steps", SHARED / "scripts/woodpecker-steps.py")
sync = load("sync_omarchy_plugin_ci", ROOT / "scripts/sync-omarchy-plugin-ci.py")
images = load("update_image_digests", ROOT / "scripts/update-image-digests.py")
prepare = load("prepare_qml_imports", SHARED / "scripts/prepare-qml-imports.py")
tokens = load("qml_tokens", SHARED / "scripts/qml_tokens.py")

PIPELINE = textwrap.dedent(
    """\
    # comment
    labels:
      platform: linux/amd64
    when:
      - event: push
        branch: main
      - event: [pull_request, manual]
    steps:
      - name: prepare
        image: ghcr.io/example/ci@sha256:aaaa
        commands:
          - bash scripts/prepare.sh --flag
      - name: offline
        image: node:26-trixie@sha256:bbbb
        network_mode: none
        failure: ignore
        backend_options:
          docker:
            user: '10042:10042'
        environment:
          CI: 'true'
          QUOTED: "a \\"b\\""
          BLOCK: |-
            line one
            line two
        commands:
          - umask 022
          - echo 'it''s' # trailing comment stays out
    """
)


class StepReaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, text):
        path = self.root / "pipeline.yml"
        path.write_text(text)
        return path

    def test_reads_steps_events_and_policies(self):
        result = steps.pipeline(self.write(PIPELINE))
        self.assertEqual(result["events"], ["manual", "pull_request", "push"])
        first, second = result["steps"]
        self.assertEqual(
            first,
            {
                "name": "prepare",
                "image": "ghcr.io/example/ci@sha256:aaaa",
                "commands": ["bash scripts/prepare.sh --flag"],
                "environment": {},
                "network": "default",
                "user": "root",
                "failure": "fail",
            },
        )
        self.assertEqual(second["network"], "none")
        self.assertEqual(second["user"], "10042:10042")
        self.assertEqual(second["failure"], "ignore")
        self.assertEqual(
            second["environment"],
            {"CI": "true", "QUOTED": 'a "b"', "BLOCK": "line one\nline two"},
        )
        self.assertEqual(second["commands"], ["umask 022", "echo 'it''s'"])

    def test_refuses_what_it_cannot_reproduce(self):
        cases = {
            "unknown step field": PIPELINE.replace("    failure: ignore\n", "    privileged: true\n"),
            "anchor": PIPELINE.replace("image: node", "image: &x node"),
            "non-numeric user": PIPELINE.replace("'10042:10042'", "builder"),
            "network": PIPELINE.replace("network_mode: none", "network_mode: host"),
            "missing commands": PIPELINE.replace(
                "    commands:\n      - bash scripts/prepare.sh --flag\n", ""
            ),
            "tab": PIPELINE.replace("  platform", "\tplatform"),
        }
        for label, text in cases.items():
            with self.subTest(label), self.assertRaises(steps.Unsupported):
                steps.pipeline(self.write(text))

    def test_command_line_prints_json_and_fails_closed(self):
        script = SHARED / "scripts/woodpecker-steps.py"
        good = subprocess.run(
            [sys.executable, script, self.write(PIPELINE)], capture_output=True, text=True
        )
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(len(json.loads(good.stdout)["steps"]), 2)
        bad = subprocess.run(
            [sys.executable, script, self.write("steps: {}\n")], capture_output=True, text=True
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn("woodpecker-steps:", bad.stderr)


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repository = Path(self.temp.name)
        (self.repository / ".woodpecker").mkdir()

    def run_sync(self, action):
        return subprocess.run(
            [sys.executable, ROOT / "scripts/sync-omarchy-plugin-ci.py", action, self.repository],
            capture_output=True,
            text=True,
        )

    def test_apply_then_check_and_detect_drift(self):
        self.assertEqual(self.run_sync("check").returncode, 1)
        self.assertEqual(self.run_sync("apply").returncode, 0)
        self.assertEqual(self.run_sync("check").returncode, 0)
        self.assertEqual(self.run_sync("apply").stdout, "")
        headless = self.repository / "scripts/test-headless"
        self.assertTrue(os.access(headless, os.X_OK))
        headless.write_text(headless.read_text() + "# local edit\n")
        drift = self.run_sync("check")
        self.assertEqual(drift.returncode, 1)
        self.assertIn("differs: scripts/test-headless", drift.stderr)
        headless.chmod(0o644)
        self.run_sync("apply")
        self.assertTrue(os.access(headless, os.X_OK))
        (self.repository / "scripts/qml_tokens.py").chmod(0o755)
        self.assertIn("executable bit differs", self.run_sync("check").stderr)

    def test_refuses_non_plugin_repository_and_links(self):
        shutil.rmtree(self.repository / ".woodpecker")
        self.assertEqual(self.run_sync("check").returncode, 2)
        (self.repository / ".woodpecker").mkdir()
        (self.repository / "scripts").mkdir()
        (self.repository / "scripts/test-headless").symlink_to("/etc/hostname")
        result = self.run_sync("apply")
        self.assertEqual(result.returncode, 1)
        self.assertIn("refusing to replace a link", result.stderr)

    def test_shared_set_is_complete_and_has_no_caches(self):
        names = {str(path) for path in sync.shared_files()}
        for required in (
            "scripts/test-headless",
            "scripts/woodpecker-steps.py",
            "scripts/woodpecker-compatibility.sh",
            "scripts/woodpecker-devenv.sh",
            "scripts/with-qml-imports.sh",
            "scripts/prepare-qml-imports.py",
            "scripts/qml-import-profile.json",
            "scripts/render-changelog.py",
            "scripts/check-changelog-page.sh",
        ):
            self.assertIn(required, names)
        self.assertFalse(any("__pycache__" in name for name in names))


class CanaryTests(unittest.TestCase):
    STYLE = (
        "pragma Singleton\nimport QtQuick\nQtObject {\n"
        "  readonly property QtObject font: QtObject {\n"
        "    readonly property int body: 13\n"
        "  }\n}\n"
    )

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name) / "shell"
        (self.source / "Commons").mkdir(parents=True)
        (self.source / "Commons/qmldir").write_text("module qs.Commons\n")
        (self.source / "Commons/Style.qml").write_text(self.STYLE)
        tool = self.source / "bin-tool"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(0o755)

    def test_canary_names_token_groups_and_marks_receipt_unreviewed(self):
        output = Path(self.temp.name) / "out"
        receipt = prepare.prepare_canary(self.source, output)
        self.assertEqual(receipt["mode"], "canary")
        self.assertFalse(receipt["reviewed"])
        style = (output / "Commons/Style.qml").read_text()
        self.assertIn("component FontTokens: QtObject {", style)
        self.assertIn("readonly property FontTokens font: FontTokens {}", style)
        self.assertIn("pragma ComponentBehavior: Bound", style)
        self.assertTrue(os.access(output / "bin-tool", os.X_OK))
        self.assertEqual(self.STYLE, (self.source / "Commons/Style.qml").read_text())
        written = json.loads((output / "compatibility-receipt.json").read_text())
        self.assertEqual(written["reviewed"], False)

    def test_canary_keeps_output_boundaries(self):
        with self.assertRaises(ValueError):
            prepare.prepare_canary(self.source, self.source / "inside")
        (Path(self.temp.name) / "out").mkdir()
        with self.assertRaises(ValueError):
            prepare.prepare_canary(self.source, Path(self.temp.name) / "out")
        (self.source / "link").symlink_to("/etc/hostname")
        with self.assertRaises(ValueError):
            prepare.prepare_canary(self.source, Path(self.temp.name) / "fresh")
        self.assertFalse((Path(self.temp.name) / "fresh").exists())

    def test_canary_requires_commons_and_reviewed_mode_still_rejects(self):
        (self.source / "Commons/qmldir").unlink()
        with self.assertRaises(ValueError):
            prepare.prepare_canary(self.source, Path(self.temp.name) / "a")
        (self.source / "Commons/qmldir").write_text("module qs.Commons\n")
        with self.assertRaisesRegex(ValueError, "differs from supported revision"):
            prepare.prepare(self.source, Path(self.temp.name) / "b")

    def test_reviewed_refinement_still_pins_source(self):
        with self.assertRaises(AssertionError):
            tokens.refine("Style.qml", self.STYLE.encode(), "0" * 64)

    def test_compatibility_script_selects_canary_only_off_the_supported_revision(self):
        script = (SHARED / "scripts/woodpecker-compatibility.sh").read_text()
        self.assertIn('if [[ $resolved == "$supported" ]]; then\n  unset OMARCHY_IMPORTS_CANARY', script)
        self.assertIn("export OMARCHY_IMPORTS_CANARY=1", script)
        self.assertIn('scripts/with-qml-imports.sh "$omarchy/shell" npm test', script)
        wrapper = (SHARED / "scripts/with-qml-imports.sh").read_text()
        self.assertIn("[[ ${OMARCHY_IMPORTS_CANARY:-0} == 1 ]] && mode=(--canary)", wrapper)


class FakeResponse(io.BytesIO):
    def __init__(self, body=b"", headers=None):
        super().__init__(body)
        self.headers = headers or {}


class FakeRegistry:
    def __init__(self, tags, digests):
        self._tags, self._digests, self.asked = tags, digests, []

    def tags(self, name):
        self.asked.append(("tags", name))
        return self._tags.get(name, [])

    def digest(self, name, tag):
        self.asked.append(("digest", name, tag))
        return self._digests[(name, tag)]


class ImageUpdaterTests(unittest.TestCase):
    OLD, NEW = "1" * 64, "2" * 64

    def test_split_names(self):
        self.assertEqual(images.split("node"), ("registry-1.docker.io", "library/node"))
        self.assertEqual(images.split("nixos/nix"), ("registry-1.docker.io", "nixos/nix"))
        self.assertEqual(images.split("docker.io/nixos/nix"), ("registry-1.docker.io", "nixos/nix"))
        self.assertEqual(images.split("ghcr.io/a/b"), ("ghcr.io", "a/b"))
        self.assertEqual(images.split("localhost:5000/x"), ("localhost:5000", "x"))

    def test_release_tags_stay_within_major_and_shape(self):
        tags = ["2.12.1", "2.13.0", "2.13", "3.0.0", "latest", "2.9.10", "2.13.0-rc1"]
        self.assertEqual(images.newest_release("2.12.1", tags), "2.13.0")
        self.assertEqual(images.newest_release("2.12", tags), "2.13")
        self.assertEqual(images.newest_release("4.0.0", tags), "4.0.0")

    def test_plan_bumps_refreshes_and_freezes(self):
        text = (
            f"image: docker.io/woodpeckerci/plugin-git:2.12.1@sha256:{self.OLD}\n"
            f"image: node:26-trixie@sha256:{self.OLD}\n"
            f"image: node:26-trixie@sha256:{self.OLD}\n"
            f"image: ghcr.io/bolens/omarchy-plugin-ci@sha256:{self.OLD}\n"
            f"image: ghcr.io/puppeteer/puppeteer:26.1.0@sha256:{self.NEW}\n"
        )
        registry = FakeRegistry(
            {
                "docker.io/woodpeckerci/plugin-git": ["2.12.1", "2.13.0", "3.0.0"],
                "ghcr.io/puppeteer/puppeteer": ["26.1.0"],
            },
            {
                ("docker.io/woodpeckerci/plugin-git", "2.13.0"): self.NEW,
                ("node", "26-trixie"): self.NEW,
                ("ghcr.io/puppeteer/puppeteer", "26.1.0"): self.NEW,
            },
        )
        changes = images.plan(text, registry)
        self.assertEqual(
            changes,
            {
                f"docker.io/woodpeckerci/plugin-git:2.12.1@sha256:{self.OLD}":
                    f"docker.io/woodpeckerci/plugin-git:2.13.0@sha256:{self.NEW}",
                f"node:26-trixie@sha256:{self.OLD}": f"node:26-trixie@sha256:{self.NEW}",
            },
        )
        self.assertNotIn("omarchy-plugin-ci", json.dumps(registry.asked))
        self.assertEqual(registry.asked.count(("digest", "node", "26-trixie")), 1)

    def test_registry_follows_bearer_challenge_and_rejects_plain_http_realm(self):
        calls = []

        def opener(request):
            calls.append((request.full_url, request.get_header("Authorization")))
            if request.full_url.startswith("https://auth.example/token"):
                return FakeResponse(json.dumps({"token": "t"}).encode())
            if request.get_header("Authorization") != "Bearer t":
                raise urllib.error.HTTPError(
                    request.full_url, 401, "auth", {"WWW-Authenticate":
                        'Bearer realm="https://auth.example/token",service="r",scope="repository:a/b:pull"'}, None
                )
            return FakeResponse(headers={"Docker-Content-Digest": "sha256:" + self.NEW})

        registry = images.Registry(opener)
        self.assertEqual(registry.digest("ghcr.io/a/b", "1.0.0"), self.NEW)
        self.assertIn("scope=repository%3Aa%2Fb%3Apull", calls[1][0])

        def plain(request):
            raise urllib.error.HTTPError(
                request.full_url, 401, "auth", {"WWW-Authenticate": 'Bearer realm="http://x/token"'}, None
            )

        with self.assertRaisesRegex(ValueError, "not https"):
            images.Registry(plain).digest("ghcr.io/a/b", "1.0.0")


class HeadlessRunnerTests(unittest.TestCase):
    def test_runner_has_no_host_access_and_reads_steps(self):
        text = (SHARED / "scripts/test-headless").read_text()
        for forbidden in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION", "/var/run/docker.sock", "--privileged", "--env-host"):
            self.assertNotIn(forbidden, text)
        self.assertEqual(text.count("--volume "), 2)
        self.assertIn("scripts/woodpecker-steps.py", text)
        self.assertNotIn("woodpecker-plugin.sh", text)
        subprocess.run(["bash", "-n", SHARED / "scripts/test-headless"], check=True)

    @unittest.skipUnless(shutil.which("shellcheck"), "shellcheck not installed")
    def test_shell_scripts_pass_shellcheck(self):
        subprocess.run(
            ["shellcheck", *(SHARED / "scripts" / name for name in (
                "test-headless", "woodpecker-compatibility.sh", "woodpecker-devenv.sh", "with-qml-imports.sh",
                "check-changelog-page.sh"))],
            check=True,
        )


BUILD_SITE = """\
#!/usr/bin/env bash
set -euo pipefail
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
python3 "$repo_root/scripts/render-changelog.py" --name "Example Plugin" --base-url https://bolens.github.io/example/ --source "$repo_root/CHANGELOG.md" --output "$repo_root/docs/changelog/index.html"
git -C "$repo_root" log -1 --format=%cs -- docs >/dev/null
rm -rf -- "$repo_root/_site"
cp -R -- "$repo_root/docs" "$repo_root/_site"
"""


class ChangelogPageTests(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo)
        (self.repo / "scripts").mkdir()
        for name in ("render-changelog.py", "check-changelog-page.sh"):
            shutil.copy2(SHARED / "scripts" / name, self.repo / "scripts" / name)
        (self.repo / "scripts/build-site.sh").write_text(BUILD_SITE)
        (self.repo / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n\n### Fixed\n\n- First entry.\n")
        (self.repo / ".gitignore").write_text("_site/\n")
        # Refuse an inherited Git directory before even initializing the fixture.
        local_vars = subprocess.check_output(["git", "rev-parse", "--local-env-vars"], text=True).splitlines()
        self.env = {key: value for key, value in os.environ.items() if key not in local_vars}
        self.git("init", "-q")
        actual = subprocess.check_output(
            ["git", "-C", self.repo, "rev-parse", "--show-toplevel"], env=self.env, text=True
        )
        self.assertEqual(Path(actual.strip()).resolve(), self.repo.resolve())
        self.commit()
        subprocess.run(["bash", "scripts/build-site.sh"], cwd=self.repo, env=self.env, check=True)
        shutil.rmtree(self.repo / "_site")
        self.commit()

    def commit(self):
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "update")

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo, *args], env=self.env, check=True)

    def check(self):
        return subprocess.run(["bash", "scripts/check-changelog-page.sh"], cwd=self.repo, env=self.env, text=True, capture_output=True)

    def status(self):
        return subprocess.run(["git", "-C", self.repo, "status", "--porcelain"], env=self.env, text=True, capture_output=True, check=True).stdout

    def test_fresh_page_passes_without_touching_the_repository(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("matches CHANGELOG.md", result.stdout)
        self.assertEqual(self.status(), "")
        self.assertFalse((self.repo / "_site").exists())

    def test_stale_page_fails_with_the_fix(self):
        with (self.repo / "CHANGELOG.md").open("a") as changelog:
            changelog.write("- Second entry.\n")
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("docs/changelog/index.html is stale", result.stderr)
        self.assertIn("Second entry", result.stderr)
        self.assertEqual(self.status(), " M CHANGELOG.md\n")


if __name__ == "__main__":
    unittest.main()
