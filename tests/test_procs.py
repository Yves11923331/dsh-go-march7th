import os
import socket
import tempfile
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401
from m7a import cloudgame, procs


class FakeSession:
    def __init__(self, value):
        self.value = value
        self.expressions = []

    def evaluate(self, expression, *, timeout=10.0):
        self.expressions.append(expression)
        return self.value


class PageStateTest(unittest.TestCase):
    def test_dict_maps_to_fields(self):
        state = cloudgame.page_state(FakeSession(
            {"lobby": 1, "login": 0, "queue": 1, "consent": 1, "terms": 0}))
        self.assertEqual((state.lobby, state.login, state.queue, state.consent, state.terms),
                         (True, False, True, True, False))
        self.assertTrue(state.needs_consent)

    def test_none_and_bad_payload(self):
        self.assertEqual(cloudgame.page_state(None), cloudgame.PageState())
        self.assertEqual(cloudgame.page_state(FakeSession("nope")), cloudgame.PageState())

    def test_dismiss_notice(self):
        self.assertTrue(cloudgame.dismiss_notice(FakeSession(True)))
        self.assertFalse(cloudgame.dismiss_notice(None))
        self.assertFalse(cloudgame.dismiss_notice(FakeSession(0)))


class ProcTest(unittest.TestCase):
    def test_warmup_owner_and_browser_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script, profile = root / "预热.py", root / "profile"
            for pid, parent, args in [
                (11, 1, ["python3", str(script), "--profile", str(profile), "--hold"]),
                (12, 11, ["chromedriver"]),
                (13, 12, ["chrome", procs.BROWSER_TAG, f"--user-data-dir={profile}",
                          "--remote-debugging-port=9222"]),
            ]:
                d = root / str(pid)
                d.mkdir()
                (d / "stat").write_text(f"{pid} (name with spaces) S {parent} 0")
                (d / "cmdline").write_bytes("\0".join(args).encode() + b"\0")
            self.assertEqual(procs.warmup_owner(13, script, profile, 9222, proc_root=root), 11)
            self.assertIsNone(procs.warmup_owner(13, script, root, 9222, proc_root=root))
            self.assertIsNone(procs.warmup_owner(13, script, profile, 9223, proc_root=root))
            self.assertFalse(procs.browser_gone(13, proc_root=root))
            (root / "13" / "cmdline").write_bytes(b"")
            self.assertTrue(procs.browser_gone(13, proc_root=root))
            self.assertTrue(procs.browser_gone(14, proc_root=root))
            self.assertIsNone(procs.warmup_owner(13, script, profile, 9222, proc_root=root))

    def test_pids_matching_fake_proc(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pid, cmd in (("10", b"/usr/bin/chrome\0--tag\0"),
                             ("11", b"/bin/sh\0"), ("12", b"chrome\0--tag\0")):
                d = root / pid
                d.mkdir()
                (d / "cmdline").write_bytes(cmd)
            self.assertEqual(procs.pids_matching("--tag", proc_root=root), [10, 12])
            self.assertEqual(procs.tagged_browser_pids(proc_root=root), [])

    def test_port_free(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        try:
            self.assertFalse(procs.port_free(port))
        finally:
            sock.close()
        self.assertTrue(procs.port_free(port))

    def test_terminate_group_graceful(self):
        import subprocess
        import sys
        p = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(20)"],
                             start_new_session=True)
        try:
            hard = procs.terminate_group(p, grace=3)
            self.assertFalse(hard)
            self.assertIsNotNone(p.poll())
        finally:
            if p.poll() is None:
                p.kill()

    def test_terminate_group_none(self):
        self.assertFalse(procs.terminate_group(None))


if __name__ == "__main__":
    unittest.main()
