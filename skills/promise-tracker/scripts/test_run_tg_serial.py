"""Offline test: promise_tracker's Telegram calls must take turns (tg_client.py holds a session lock) and must say so
when tg_client exits with 69 / 75 / 76. No Telegram, no network: subprocess.run is replaced.

    python -m unittest discover -s ~/.gemini/config/skills/promise-tracker/scripts -p "test_run_tg_serial.py"
"""
import contextlib
import io
import subprocess
import sys
import threading
import time
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_stdout = sys.stdout
import promise_tracker as pt            # reconfigures sys.stdout on import: harmless here
sys.stdout = _stdout


class FakeRun:
    def __init__(self, returncode=0, stderr="", stdout="out", pause=0.05):
        self.returncode, self.stderr, self.stdout, self.pause = returncode, stderr, stdout, pause
        self.active = 0
        self.max_active = 0
        self.calls = 0
        self._guard = threading.Lock()

    def __call__(self, cmd, **kwargs):
        with self._guard:
            self.active += 1
            self.calls += 1
            self.max_active = max(self.max_active, self.active)
        time.sleep(self.pause)
        with self._guard:
            self.active -= 1
        return types.SimpleNamespace(returncode=self.returncode, stderr=self.stderr, stdout=self.stdout)


class RunTgReadOnly(unittest.TestCase):
    def test_every_call_is_read_only(self):
        seen = []

        def fake(cmd, **kwargs):
            seen.append(list(cmd))
            return types.SimpleNamespace(returncode=0, stderr="", stdout="")

        original = subprocess.run
        subprocess.run = fake
        try:
            for args in (["drafts"], ["folders"], ["folder-chats", "x"], ["read-chat", "1", "--limit", "10"], ["unread"]):
                pt._run_tg(args)
        finally:
            subprocess.run = original
        self.assertEqual(len(seen), 5)
        for cmd in seen:
            # the global flag must stand BEFORE the command name (tg_client reads it as a global option)
            self.assertEqual(cmd[2], "--readonly", cmd)
            self.assertNotIn("send", cmd[3])


class RunTgTurns(unittest.TestCase):
    def run_threads(self, fake, n=4):
        out = []
        original = subprocess.run
        subprocess.run = fake
        try:
            threads = [threading.Thread(target=lambda: out.append(pt._run_tg(["drafts"]))) for _ in range(n)]
            [t.start() for t in threads]
            [t.join(20) for t in threads]
        finally:
            subprocess.run = original
        return out

    def test_parallel_collectors_never_overlap(self):
        fake = FakeRun()
        out = self.run_threads(fake)
        self.assertEqual(fake.calls, 4)
        self.assertEqual(fake.max_active, 1, "two tg_client.py processes ran at the same moment")
        self.assertEqual(out, ["out"] * 4)

    def test_busy_session_is_reported_not_silent(self):
        fake = FakeRun(returncode=69, stderr="session busy: tg_client.py PID 42 ...", stdout="")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.run_threads(fake, n=1)
        text = err.getvalue()
        self.assertIn("exit 69", text)
        self.assertIn("session busy", text)

    def test_flood_wait_and_schema_codes_are_reported_too(self):
        for code in (75, 76):
            fake = FakeRun(returncode=code, stderr="one line", stdout="")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.run_threads(fake, n=1)
            self.assertIn(f"exit {code}", err.getvalue())

    def test_ordinary_failure_stays_quiet_as_before(self):
        fake = FakeRun(returncode=1, stderr="Traceback ...", stdout="")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.run_threads(fake, n=1)
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
