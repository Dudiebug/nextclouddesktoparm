# SPDX-FileCopyrightText: 2026 Nextcloud GmbH and Nextcloud contributors
# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import contextlib
import io
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import arm64_craft_retry  # noqa: E402

CRASH = "make[3]: *** [Makefile:7778: libunistring_la-strstr.lo] Segmentation fault\n"
COMPILE_ERROR = "strstr.c(12): error C2065: 'x': undeclared identifier\nmake: *** [all] Error 2\n"


class FakeRunner:
    def __init__(self, results):
        self.results = list(results)
        self.calls = 0

    def __call__(self, command):
        self.calls += 1
        return self.results.pop(0)


class CraftRetryTests(unittest.TestCase):
    def run_quietly(self, runner):
        with contextlib.redirect_stdout(io.StringIO()):
            return arm64_craft_retry.run(["craft", "libs/openssl"], runner)

    def test_success_runs_once(self):
        runner = FakeRunner([(0, "")])
        self.assertEqual(self.run_quietly(runner), 0)
        self.assertEqual(runner.calls, 1)

    def test_ordinary_failure_is_not_retried(self):
        runner = FakeRunner([(1, COMPILE_ERROR)])
        self.assertEqual(self.run_quietly(runner), 1)
        self.assertEqual(runner.calls, 1)

    def test_crash_is_retried_once_and_can_pass(self):
        runner = FakeRunner([(1, CRASH), (0, "")])
        self.assertEqual(self.run_quietly(runner), 0)
        self.assertEqual(runner.calls, 2)

    def test_repeated_crash_still_fails(self):
        runner = FakeRunner([(1, CRASH), (1, CRASH), (0, "")])
        self.assertEqual(self.run_quietly(runner), 1)
        self.assertEqual(runner.calls, 2)

    def test_crash_followed_by_real_error_keeps_that_code(self):
        runner = FakeRunner([(1, CRASH), (3, COMPILE_ERROR)])
        self.assertEqual(self.run_quietly(runner), 3)

    def test_crash_marker_in_successful_output_is_ignored(self):
        runner = FakeRunner([(0, CRASH)])
        self.assertEqual(self.run_quietly(runner), 0)
        self.assertEqual(runner.calls, 1)

    def test_cygwin_fork_failures_count_as_crashes(self):
        self.assertTrue(arm64_craft_retry.crashed("      0 [main] sh 1234 child_info_fork::abort: ..."))
        self.assertTrue(arm64_craft_retry.crashed("sh: fork: died waiting for dll loading"))
        self.assertFalse(arm64_craft_retry.crashed(COMPILE_ERROR))

    def test_real_process_output_and_exit_code_pass_through(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code, seen = arm64_craft_retry.run_once(
                [sys.executable, "-c", "print('hello'); print('Segmentation fault'); raise SystemExit(4)"])
        self.assertEqual(code, 4)
        self.assertIn("hello", out.getvalue())
        self.assertIn("Segmentation fault", seen)


if __name__ == "__main__":
    unittest.main()
