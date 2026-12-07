import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from tests.helpers import RUNTIME

from m7a import locks


HOLD = textwrap.dedent("""
    import sys, time
    sys.path.insert(0, sys.argv[1])
    from m7a.locks import RunLock
    lock = RunLock(sys.argv[2]).acquire()
    print("locked", flush=True)
    time.sleep(30)
""")


class LockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / ".运行锁"

    def test_acquire_release_reacquire(self):
        lock = locks.RunLock(self.path).acquire()
        self.assertEqual(self.path.read_text(encoding="utf-8"), str(os.getpid()))
        lock.release()
        locks.RunLock(self.path).acquire().release()

    def test_second_acquire_refused_while_held(self):
        lock = locks.RunLock(self.path).acquire()
        try:
            with self.assertRaises(locks.LockHeld) as ctx:
                locks.RunLock(self.path).acquire()
            self.assertIn("已经有一个任务在跑", str(ctx.exception))
        finally:
            lock.release()

    def test_probe_without_file_is_idle(self):
        self.assertEqual(locks.probe(self.path).running, False)

    def test_probe_while_held(self):
        with locks.RunLock(self.path):
            probe = locks.probe(self.path)
        self.assertTrue(probe.running)

    def test_probe_after_release_is_idle(self):
        locks.RunLock(self.path).acquire().release()
        self.assertFalse(locks.probe(self.path).running)

    def test_cross_process_holder_pid(self):
        child = subprocess.Popen(
            [sys.executable, "-c", HOLD, str(RUNTIME), str(self.path), "跑任务.py"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            line = child.stdout.readline().strip()
            self.assertEqual(line, "locked", child.stderr.read() if line != "locked" else "")
            probe = locks.probe(self.path)
            self.assertTrue(probe.running)
            self.assertEqual(probe.pid, child.pid, "cmdline 里带 跑任务.py 时应认得出 pid")
            with self.assertRaises(locks.LockHeld):
                locks.RunLock(self.path).acquire()
        finally:
            child.terminate()
            child.wait(timeout=5)
            child.stdout.close()
            child.stderr.close()
        time.sleep(0.1)
        self.assertFalse(locks.probe(self.path).running)

    def test_holder_pid_rejects_non_task_process(self):
        self.path.write_text(str(os.getpid()), encoding="utf-8")
        self.assertIsNone(locks.holder_pid(self.path))   # 测试进程不是 跑任务.py

    def test_holder_pid_garbage(self):
        self.path.write_text("abc", encoding="utf-8")
        self.assertIsNone(locks.holder_pid(self.path))


if __name__ == "__main__":
    unittest.main()
