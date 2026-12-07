"""命令行冒烟：用临时仓库跑真实脚本，确认对外行为没变。"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests.helpers import REPO, RUNTIME, make_runtime


def run(script: str, *args: str, env: dict | None = None,
        timeout: float = 30) -> subprocess.CompletedProcess:
    merged = os.environ.copy()
    merged.update(env or {})
    return subprocess.run([sys.executable, str(RUNTIME / script), *args],
                          capture_output=True, text=True, timeout=timeout, env=merged)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = make_runtime(Path(self.tmp.name))
        self.runtime = self.repo / "运行时"
        self.env = {"M7A_HOME": str(self.repo)}

    def write_log(self, text: str, name: str = "0101-1200-routine.log") -> Path:
        d = self.runtime / "日志"
        d.mkdir(exist_ok=True)
        p = d / name
        p.write_text(text, encoding="utf-8")
        return p


class PanelTest(Fixture):
    def test_snapshot_shape(self):
        self.write_log("== 开始「日常」==\n== 任务 日常 结束：成功 ==\n")
        r = run("面板.py", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        snap = json.loads(r.stdout)
        self.assertTrue(snap["ok"])
        self.assertEqual(set(snap), {"ok", "repo", "version", "config", "tasks", "run", "last",
                                     "log", "login", "storage", "attention", "now"})
        # 临时仓库里没有插件 package.json，版本就该老实说 unknown，不能编一个。
        self.assertEqual(snap["version"], "unknown")
        self.assertEqual(len(snap["tasks"]), 18)
        self.assertEqual(snap["tasks"][5]["id"], "divergent")
        self.assertFalse(snap["run"]["running"])
        self.assertEqual(snap["attention"], "done")
        self.assertEqual(snap["log"]["tail"][-1], "== 任务 日常 结束：成功 ==")
        self.assertTrue(snap["config"]["ok"])
        self.assertEqual(snap["config"]["warnings"], [])
        self.assertIn("profile", snap["login"])
        self.assertEqual(set(snap["storage"]), {"shotsMB", "logsMB", "cacheMB"})

    def test_panel_does_not_create_lock_file(self):
        run("面板.py", env=self.env)
        self.assertFalse((self.runtime / ".运行锁").exists())

    def test_running_state_comes_from_flock(self):
        holder = subprocess.Popen(
            [sys.executable, "-c",
             "import sys,time;sys.path.insert(0,sys.argv[1]);"
             "from m7a.locks import RunLock;RunLock(sys.argv[2]).acquire();"
             "print('ok',flush=True);time.sleep(20)",
             str(RUNTIME), str(self.runtime / ".运行锁"), "跑任务.py"],
            stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "ok")
            (self.runtime / ".当前任务.json").write_text(json.dumps({
                "号": 6, "名": "差分宇宙", "pid": holder.pid,
                "开始": int(time.time()) - 60, "来源": "ai"}), encoding="utf-8")
            snap = json.loads(run("面板.py", env=self.env).stdout)
            self.assertTrue(snap["run"]["running"])
            self.assertEqual(snap["run"]["name"], "差分宇宙")
            self.assertEqual(snap["attention"], "running")
        finally:
            holder.terminate()
            holder.wait(timeout=5)
            holder.stdout.close()

    def test_broken_config_reports_missing(self):
        (self.runtime / "本机路径.yaml").unlink()
        snap = json.loads(run("面板.py", env=self.env).stdout)
        self.assertFalse(snap["config"]["ok"])
        self.assertTrue(snap["config"]["missing"])


class OperationTest(Fixture):
    def test_status(self):
        r = run("操作.py", "状态", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("空闲", r.stdout)
        self.assertIn("登录态", r.stdout)

    def test_refuses_without_consent(self):
        r = run("操作.py", "清理", env=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("没有用户原话", r.stdout)
        self.assertIn("先问用户", r.stdout)

    def test_rejects_unknown_task_with_consent(self):
        r = run("操作.py", "跑", "日长", "--同意", "同意跑日长", env=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("没有「日长」", r.stdout)
        self.assertIn("你是不是想跑", r.stdout)

    def test_locked_task_refused_even_with_consent(self):
        r = run("操作.py", "跑", "模拟宇宙", "--同意", "同意跑模拟宇宙", env=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("跑不了", r.stdout)
        self.assertFalse((self.runtime / "日志" / "操作.log").exists())


class OtherCliTest(Fixture):
    def test_task_listing(self):
        r = run("跑任务.py", "--列表", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("6  差分宇宙", r.stdout)
        self.assertIn("18", r.stdout)

    def test_report_without_browser(self):
        r = run("报告.py", "--不截图", env={**self.env, "M7A_CDP_PORTS": "1"}, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("状态: 空闲", r.stdout)

    def test_report_uses_lock_not_command_substring(self):
        """以前靠命令行子串判断在跑，任何提到文件名的命令都会误报。"""
        r = run("报告.py", "--不截图", env={**self.env, "M7A_CDP_PORTS": "1"}, timeout=60)
        self.assertIn("状态: 空闲", r.stdout)


if __name__ == "__main__":
    unittest.main()
