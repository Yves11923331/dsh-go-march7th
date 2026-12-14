"""跑任务的就绪状态机 + 启动失败路径（不碰浏览器、不烧时长）。"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import RUNTIME, make_runtime

from m7a import cloudgame, exitcodes, paths


def load_runner():
    spec = importlib.util.spec_from_file_location("runner_under_test", RUNTIME / "跑任务.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


runner = load_runner()


class Warm:
    def __init__(self, code=None):
        self.returncode = code

    def poll(self):
        return self.returncode


class ReadyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = make_runtime(Path(self.tmp.name))
        runner.P = paths.Paths(self.repo)
        runner.停止请求 = False
        patcher = mock.patch.object(runner.time, "sleep", lambda _s: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_lobby(self):
        runner.页面状态 = lambda: cloudgame.PageState(lobby=True)
        self.assertEqual(runner.等就绪(Warm(), timeout=5), "lobby")

    def test_login_before_lobby(self):
        runner.页面状态 = lambda: cloudgame.PageState(lobby=True, login=True)
        self.assertEqual(runner.等就绪(Warm(), timeout=5), "lobby", "大厅优先：登录框可能只是留在 DOM")

    def test_login(self):
        runner.页面状态 = lambda: cloudgame.PageState(login=True)
        self.assertEqual(runner.等就绪(Warm(), timeout=5), "login")

    def test_consent(self):
        runner.页面状态 = lambda: cloudgame.PageState(consent=True)
        self.assertEqual(runner.等就绪(Warm(), timeout=5), "consent")

    def test_warm_crash_is_reported(self):
        runner.页面状态 = lambda: cloudgame.PageState()
        with self.assertRaises(runner.启动失败) as ctx:
            runner.等就绪(Warm(code=7), timeout=5)
        self.assertIn("预热进程退出", str(ctx.exception))

    def test_stop_signal_interrupts_waiting(self):
        runner.页面状态 = lambda: cloudgame.PageState()
        runner.停止请求 = True
        with self.assertRaises(runner.已停止):
            runner.等就绪(Warm(), timeout=5)

    def test_timeout_message(self):
        runner.页面状态 = lambda: cloudgame.PageState(queue=True)
        with self.assertRaises(runner.启动失败) as ctx:
            runner.等就绪(Warm(), timeout=0.011)
        self.assertIn("分钟没出来", str(ctx.exception))


class StartFailureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = make_runtime(Path(self.tmp.name))
        self.env = {**os.environ, "M7A_HOME": str(self.repo)}

    def run_task(self, *args):
        return subprocess.run([sys.executable, str(RUNTIME / "跑任务.py"), *args],
                              capture_output=True, text=True, timeout=30, env=self.env)

    def test_unknown_task(self):
        r = self.run_task("99")
        self.assertEqual(r.returncode, 3)
        self.assertIn("没有「99」", r.stderr)

    def test_locked_task(self):
        r = self.run_task("模拟宇宙")
        self.assertEqual(r.returncode, 3)
        self.assertIn("跑不了", r.stderr)
        self.assertIn("Windows", r.stderr)

    def test_missing_upstream_main(self):
        r = self.run_task("1")
        self.assertEqual(r.returncode, 3)
        self.assertIn("没有 main.py", r.stderr)

    def test_missing_config(self):
        (self.repo / "运行时" / "本机路径.yaml").unlink()
        r = self.run_task("1")
        self.assertEqual(r.returncode, 3)
        self.assertIn("本机路径.yaml", r.stderr)
        self.assertIn("cp", r.stderr)

    def test_second_instance_is_refused(self):
        (Path(self.tmp.name) / "March7thAssistant" / "main.py").write_text("", encoding="utf-8")
        holder = subprocess.Popen(
            [sys.executable, "-c",
             "import sys,time;sys.path.insert(0,sys.argv[1]);"
             "from m7a.locks import RunLock;RunLock(sys.argv[2]).acquire();"
             "print('ok',flush=True);time.sleep(20)",
             str(RUNTIME), str(self.repo / "运行时" / ".运行锁"), "跑任务.py"],
            stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "ok")
            r = self.run_task("1")
            self.assertEqual(r.returncode, 3)
            self.assertIn("已经有一个任务在跑", r.stderr)
            lock_text = (self.repo / "运行时" / ".运行锁").read_text(encoding="utf-8")
            self.assertEqual(lock_text.strip(), str(holder.pid), "第二个进程不许清空锁里的 pid")
        finally:
            holder.terminate()
            holder.wait(timeout=5)
            holder.stdout.close()


class 结束提示Test(unittest.TestCase):
    """跑完之后最后几行：意外失败给「发给 AI」块，扫码/协议/成功不重复打路径。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / "1209-1200-routine.log"
        self.log.write_text("错误截图已保存: /tmp/e.png\n", encoding="utf-8")

    def 收(self, rc):
        lines = []
        runner._结束提示(self.log, "日常", rc, lines.append)
        return lines

    def test_意外失败给整段(self):
        for rc in (exitcodes.ERROR, exitcodes.TIMEOUT, exitcodes.NOT_STARTED):
            lines = self.收(rc)
            self.assertEqual(lines[0], runner.logs.发给AI标记, rc)
            self.assertIn("截图: /tmp/e.png", lines, rc)

    def test_成功只报路径(self):
        self.assertEqual(self.收(exitcodes.OK), [f"日志: {self.log}"])

    def test_扫码和协议不再重复路径(self):
        # 这两个码的引导块里已经打过「日志: …」，再打一遍就是重复行。
        self.assertEqual(self.收(exitcodes.LOGIN_REQUIRED), [])
        self.assertEqual(self.收(exitcodes.CONSENT_REQUIRED), [])

    def test_被用户停掉不算失败(self):
        self.assertEqual(self.收(exitcodes.TERMINATED), [f"日志: {self.log}"])
        self.assertEqual(self.收(exitcodes.INTERRUPTED), [f"日志: {self.log}"])


if __name__ == "__main__":
    unittest.main()
