# SPDX-FileCopyrightText: 2026 Dudiebug
# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github/workflows/upstream-main-canary.yml"
BASH = shutil.which("bash") or r"C:\Program Files\Git\bin\bash.exe"
CANARY = "canary/stable-35.0"
RELEASE = ".github/workflows/arm64-release.yml"


class CanaryRefreshTest(unittest.TestCase):
    def git(self, cwd, *args):
        return subprocess.check_output(
            ["git", "-C", str(cwd), *args], text=True, stderr=subprocess.PIPE
        ).strip()

    def commit(self):
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "-c", "user.name=Test", "-c", "user.email=test@example.com",
                 "commit", "-m", "fixture")
        return self.git(self.repo, "rev-parse", "HEAD")

    def write(self, path, text):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.repo, self.origin, self.upstream = (base / x for x in ("runner", "origin", "upstream"))
        for bare in (self.origin, self.upstream):
            bare.mkdir()
            self.git(bare, "init", "--bare")
        self.repo.mkdir()
        self.git(self.repo, "init", "-b", "master")
        self.git(self.repo, "remote", "add", "origin", str(self.origin))
        self.git(self.repo, "remote", "add", "upstream", str(self.upstream))
        self.write("VERSION", "old")
        self.write(".github/workflows/linux-clang-compile-tests.yml", "old workflow")
        self.write(RELEASE, "ARM64 workflow")
        self.canary_tip = self.commit()
        self.git(self.repo, "push", "origin", f"HEAD:refs/heads/{CANARY}")
        self.git(self.repo, "switch", "-c", "tooling")
        self.write(".github/scripts/arm64-tool", "current tooling")
        self.tooling_tip = self.commit()
        self.git(self.repo, "push", "origin", "HEAD:refs/heads/arm64-tooling")
        self.git(self.repo, "switch", "master")
        self.write("VERSION", "new")
        self.write(".github/workflows/linux-clang-compile-tests.yml", "new upstream workflow")
        self.write(".github/workflows/upstream-added.yml", "added upstream workflow")
        self.upstream_tip = self.commit()
        self.git(self.repo, "push", "upstream", "HEAD:refs/heads/stable-35.0")

    def run_refresh(self, force=False):
        script = textwrap.dedent(WORKFLOW.read_text().split("        run: |\n", 1)[1])
        mock = """
        gh() {
          case "$1 $2" in
            "api repos/nextcloud/desktop/releases/latest") echo v35.0.7 ;;
            "api repos/Dudiebug/test/actions/workflows/arm64-release.yml/runs?per_page=50") ;;
            "workflow run") printf 'dispatch: %s\\n' "$*" ;;
            *) return 1 ;;
          esac
        }
        """
        return subprocess.run(
            [BASH, "-s"], cwd=self.repo, input=textwrap.dedent(mock) + script,
            env={**os.environ, "MSYS2_ARG_CONV_EXCL": "*",
                 "GITHUB_REPOSITORY": "Dudiebug/test", "FORCE": str(force).lower()},
            text=True, capture_output=True, check=False,
        )

    def test_refresh_preserves_workflows_and_updates_source_and_tooling(self):
        hook = self.origin / "hooks/pre-receive"
        hook.write_bytes(b"""#!/bin/sh
while read old new ref; do
  if [ "$ref" = refs/heads/canary/stable-35.0 ] &&
      ! git diff --quiet "$old" "$new" -- .github/workflows; then
    echo 'workflow writes denied' >&2
    exit 1
  fi
done
""")
        hook.chmod(0o755)
        result = self.run_refresh()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"dispatch: workflow run arm64-release.yml --repo Dudiebug/test --ref {CANARY}",
                      result.stdout)
        self.assertEqual(self.git(self.origin, "rev-parse", f"{CANARY}^"), self.canary_tip)
        self.assertEqual(self.git(self.origin, "diff", self.canary_tip, CANARY, "--", ".github/workflows"), "")
        self.assertEqual(self.git(self.origin, "show", f"{CANARY}:VERSION"), "new")
        self.assertEqual(self.git(self.origin, "show", f"{CANARY}:.github/scripts/arm64-tool"), "current tooling")
        self.assertEqual(self.git(self.origin, "show", f"{CANARY}:.github/upstream-stable-sha"), self.upstream_tip)
        self.assertEqual(self.git(self.origin, "show", f"{CANARY}:.github/arm64-tooling-sha"), self.tooling_tip)
        self.assertEqual(self.run_refresh().returncode, 0)
        tip = self.git(self.origin, "rev-parse", CANARY)
        self.assertIn("dispatch:", self.run_refresh(force=True).stdout)
        self.assertEqual(self.git(self.origin, "rev-parse", CANARY), tip)

    def test_missing_canary_fails_before_dispatch(self):
        self.git(self.origin, "update-ref", "-d", f"refs/heads/{CANARY}")
        self.git(self.repo, "update-ref", "-d", f"refs/remotes/origin/{CANARY}")
        result = self.run_refresh()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Bootstrap", result.stdout)
        self.assertNotIn("dispatch:", result.stdout)

    def test_mismatched_release_workflow_fails_before_push_or_dispatch(self):
        self.git(self.repo, "switch", "tooling")
        self.write(RELEASE, "changed ARM64 workflow")
        self.commit()
        self.git(self.repo, "push", "origin", "HEAD:refs/heads/arm64-tooling")
        result = self.run_refresh()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"Sync {RELEASE}", result.stdout)
        self.assertNotIn("dispatch:", result.stdout)
        self.assertEqual(self.git(self.origin, "rev-parse", CANARY), self.canary_tip)


if __name__ == "__main__":
    unittest.main()
