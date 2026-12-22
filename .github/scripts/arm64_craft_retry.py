#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Nextcloud GmbH and Nextcloud contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Run a Craft dependency build and retry it once after an emulator crash.

Craft drives autotools packages through the x86_64 MSYS2 shell, which the
Windows ARM64 runner executes under emulation. That shell can occasionally die
with a signal (make reports "Segmentation fault" for the recipe shell itself,
not a compiler error). Craft skips packages that are already installed, so
running the same command again only redoes the package that crashed.

Only a failed run whose output carries one of the crash markers below is
retried, and only once. Any other failure, and a crash that repeats, keeps the
original exit code so the job still fails.
"""

import subprocess
import sys

# Messages printed when a process was killed by a signal or an MSYS2/Cygwin
# fork failed. A compiler or linker error never prints these.
CRASH_MARKERS = (
    "Segmentation fault",
    "died waiting for dll loading",
    "child_info_fork::abort",
)
MAX_ATTEMPTS = 2


def crashed(output: str) -> bool:
    return any(marker in output for marker in CRASH_MARKERS)


def run_once(command: list[str]) -> tuple[int, str]:
    """Run command, stream its combined output and return (code, output)."""
    seen = []
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace", bufsize=1) as process:
        assert process.stdout is not None
        for line in process.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            if any(marker in line for marker in CRASH_MARKERS):
                seen.append(line)
        code = process.wait()
    return code, "".join(seen)


def run(command: list[str], runner=run_once) -> int:
    code = 0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        code, output = runner(command)
        if code == 0:
            return 0
        if not crashed(output):
            return code
        if attempt < MAX_ATTEMPTS:
            print(f"::warning::Craft build crashed (exit {code}); retrying once: {' '.join(command)}",
                  flush=True)
    print(f"::error::Craft build crashed again (exit {code}); not retrying further", flush=True)
    return code


def main() -> int:
    # The runner console code page cannot encode every byte Craft prints.
    sys.stdout.reconfigure(errors="replace")
    command = sys.argv[1:]
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        print("usage: arm64_craft_retry.py -- <command> [args...]", file=sys.stderr)
        return 2
    return run(command)


if __name__ == "__main__":
    sys.exit(main())
