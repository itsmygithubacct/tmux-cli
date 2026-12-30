"""``tb wait`` must not call a busy pane idle, nor a missing one."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib import sessions  # noqa: E402
from lib.errors import SessionNotFound, Timeout, TmuxFailed  # noqa: E402
from lib.targeting import Target, parse  # noqa: E402
from lib.tb_cmds._common import wait_error  # noqa: E402


class FakeClock:
    def __init__(self, step: float):
        self.now = 100.0
        self.step = step

    def monotonic(self) -> float:
        return self.now

    def sleep(self, _seconds: float) -> None:
        self.now += self.step


class WaitLoopTests(unittest.TestCase):
    def run_wait(self, probes, *, step=0.2, idle=1.0, timeout=0.0):
        """Run the loop on a fake clock; the last probe result repeats."""
        clock = FakeClock(step)
        calls = {"n": 0}

        def probe(_pane):
            result = probes[min(calls["n"], len(probes) - 1)]
            calls["n"] += 1
            return result

        with mock.patch.object(sessions, "exists", return_value=True), \
             mock.patch.object(sessions, "_tmux_probe", return_value=("ok", "%1\n")), \
             mock.patch.object(sessions, "_idle_probe", side_effect=probe), \
             mock.patch.object(sessions, "time", clock):
            result = sessions.wait_idle(Target("work"), idle, timeout)
        return result, calls["n"], clock.now - 100.0

    def test_unwatched_time_is_not_counted_as_quiet(self):
        # Each poll comes 30 s late. One such gap must not satisfy a 10 s wait.
        result, polls, _ = self.run_wait([("ok", "same")], step=30.0, idle=10.0)
        self.assertEqual(result, (True, ""))
        self.assertGreaterEqual(polls, 11)

    def test_change_restarts_the_window(self):
        probes = [("ok", "a")] * 5 + [("ok", "b")]
        result, _, elapsed = self.run_wait(probes)
        self.assertEqual(result, (True, ""))
        self.assertGreaterEqual(elapsed, 1.9)

    def test_one_failed_query_is_retried(self):
        result, _, _ = self.run_wait([("ok", "a"), ("error", "busy"), ("ok", "a")])
        self.assertEqual(result, (True, ""))

    def test_persistent_failure_is_reported(self):
        result, polls, _ = self.run_wait([("error", "tmux did not answer")])
        self.assertEqual(result, (False, "tmux did not answer"))
        self.assertEqual(polls, 5)

    def test_error_types(self):
        self.assertIsInstance(wait_error("no such session: x"), SessionNotFound)
        self.assertIsInstance(wait_error("timed out after 3s"), Timeout)
        self.assertIsInstance(wait_error("tmux timed out"), TmuxFailed)


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class RealTmuxTests(unittest.TestCase):
    """Runs on a private socket; the user's own server is never touched."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        env = mock.patch.dict(
            os.environ, {"TB_SOCKET": os.path.join(self.temp.name, "s")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TMUX", None)
        self.tmux("new-session", "-d", "-s", "keep", "cat", ";",
                  "set-option", "-g", "history-limit", "300")
        self.addCleanup(self.tmux, "kill-server", check=False)

    def tmux(self, *args, check=True):
        subprocess.run(["tmux", "-f", "/dev/null", "-S", os.environ["TB_SOCKET"], *args],
                       check=check, capture_output=True, timeout=10)

    def start(self, name, command):
        self.tmux("new-session", "-d", "-s", name, command)
        time.sleep(0.7)

    def assert_busy(self, name):
        ok, err = sessions.wait_idle(parse(name), 1.0, 3.0)
        self.assertFalse(ok, f"{name} was called idle")
        self.assertTrue(err.startswith("timed out after"), err)

    def test_quiet_pane_is_idle(self):
        self.start("quiet", "cat")
        started = time.monotonic()
        self.assertEqual(sessions.wait_idle(Target("quiet"), 1.0, 8.0), (True, ""))
        self.assertGreaterEqual(time.monotonic() - started, 1.0)

    def test_identical_lines_are_activity(self):
        # Scrollback is already full of the same line, so the text never changes.
        self.start("same", "yes same | head -n 2000; "
                           "while :; do echo same; sleep 0.1; done")
        self.assert_busy("same")

    def test_colour_change_is_activity(self):
        self.start("colour", "while :; do for c in 1 2 3 4; do "
                             "printf '\\r\\033[3%dmworking\\033[0m' $c; "
                             "sleep 0.1; done; done")
        self.assert_busy("colour")

    def test_selecting_another_window_keeps_the_same_pane(self):
        self.start("switch", "i=0; while :; do i=$((i+1)); echo $i; sleep 0.1; done")
        self.tmux("new-window", "-d", "-t", "switch:", "cat")
        timer = threading.Timer(
            0.5, self.tmux, ("select-window", "-t", "switch:1"))
        timer.start()
        self.addCleanup(timer.join)
        self.assert_busy("switch")

    def test_closed_session_is_not_idle(self):
        self.start("gone", "cat")
        timer = threading.Timer(0.5, self.tmux, ("kill-session", "-t", "gone"))
        timer.start()
        self.addCleanup(timer.join)
        ok, err = sessions.wait_idle(Target("gone"), 3.0, 8.0)
        self.assertFalse(ok)
        self.assertIsInstance(wait_error(err), SessionNotFound)


if __name__ == "__main__":
    unittest.main()
