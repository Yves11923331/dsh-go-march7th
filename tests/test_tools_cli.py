"""改过的工具脚本冒烟：只跑 --help / 临时目录清理 / 无浏览器分支，不联网。"""
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import REPO, RUNTIME, make_runtime


def run(script: str, *args: str, env: dict | None = None,
        timeout: float = 30) -> subprocess.CompletedProcess:
    merged = os.environ.copy()
    merged.update(env or {})
    return subprocess.run([sys.executable, str(RUNTIME / script), *args],
                          capture_output=True, text=True, timeout=timeout, env=merged,
                          cwd=str(REPO))


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def touch(path: Path, size: int = 2000, mtime: float = 1000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    os.utime(path, (mtime, mtime))
    return path


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = make_runtime(Path(self.tmp.name))
        self.env = {"M7A_HOME": str(self.repo)}


class ImportTest(Fixture):
    def test_changed_modules_import(self):
        """一次覆盖所有改过的模块：语法/import 崩了这里就红。"""
        code = ("import sys;sys.path.insert(0,sys.argv[1]);"
                "import 清理,登录态,介入,扫码登录,登录输入,体检,测速,环境预检;"
                "print('ok')")
        r = subprocess.run([sys.executable, "-c", code, str(RUNTIME)],
                           capture_output=True, text=True, env={**os.environ, **self.env},
                           cwd=str(REPO), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ok", r.stdout)


class HelpTest(Fixture):
    def test_cleanup_help(self):
        r = run("清理.py", "--help", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--预设", r.stdout)
        self.assertIn("--干跑", r.stdout)

    def test_doctor_help(self):
        r = run("体检.py", "--help", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--修复", r.stdout)

    def test_speedtest_help(self):
        r = run("测速.py", "--help", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--挑选", r.stdout)

    def test_login_state_help(self):
        r = run("登录态.py", "--help", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("snapshot", r.stdout)

    def test_qr_login_help(self):
        r = run("扫码登录.py", "--help", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--等待", r.stdout)

    def test_incident_help(self):
        r = run("介入.py", "--help", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("链接", r.stdout)


class CleanupCliTest(Fixture):
    def _shots(self) -> tuple[Path, Path]:
        d = self.repo / "探针" / "截图"
        return touch(d / "a.png", 2000, 1000), touch(d / "b.png", 2000, 2000)

    def test_dry_run_keeps_files(self):
        a, b = self._shots()
        r = run("清理.py", "--干跑", "--max-mb", "0.001", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[干跑]", r.stdout)
        self.assertIn("合计释放", r.stdout)
        self.assertIn("（干跑，未真删）", r.stdout)
        self.assertTrue(a.exists() and b.exists())

    def test_real_cleanup_deletes_oldest(self):
        a, b = self._shots()
        r = run("清理.py", "--max-mb", "0.001", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("删 1 个", r.stdout)
        self.assertFalse(a.exists())
        self.assertTrue(b.exists())

    def test_report_only(self):
        self._shots()
        r = run("清理.py", "--看", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("现在占多少", r.stdout)

    def test_incident_preset_counts(self):
        d = self.repo / "私人" / "介入记录"
        d.mkdir(parents=True)
        (d / "x.json").write_text('{"id": "x", "已生成链接": "2026-01-01 00:00:00"}',
                                  encoding="utf-8")
        (d / "x.md").write_text("evidence", encoding="utf-8")
        (d / "keep.json").write_text('{"id": "keep"}', encoding="utf-8")
        r = run("清理.py", "--预设", "介入", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("已清理 2 个文件", r.stdout)
        self.assertFalse((d / "x.json").exists())
        self.assertTrue((d / "keep.json").exists())


class IncidentCliTest(Fixture):
    def test_empty_list(self):
        r = run("介入.py", "列表", env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("还没有记录", r.stdout)

    def test_rejects_path_traversal_id(self):
        r = run("介入.py", "看", "../外面的文件", env=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("id 不合法", r.stdout)


class ProbeCliTest(Fixture):
    def test_cdp_without_browser(self):
        env = {**self.env, "CDP_PORT": str(free_port())}
        r = subprocess.run([sys.executable, str(REPO / "探针" / "cdp.py"), "js", "1"],
                           capture_output=True, text=True, env={**os.environ, **env},
                           cwd=str(REPO), timeout=30)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no page target", r.stderr)


class EnvPrecheckTest(Fixture):
    def test_runs_and_reports(self):
        r = run("环境预检.py", env=self.env)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        self.assertIn("环境预检：", r.stdout)
        self.assertIn("结论：", r.stdout)


if __name__ == "__main__":
    unittest.main()
