"""控制台冒烟：临时仓库 + 随机端口起真进程。

只验证对外契约（页面骨架、访问码、状态 JSON、锁只读、SIGTERM 退出），
不碰云游戏、不跑真任务，所以不需要浏览器，也不会烧时长。
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from tests.helpers import RUNTIME, make_runtime

TOKEN = "console-test-token"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ConsoleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = make_runtime(Path(cls.tmp.name))
        # 表头版本号只从插件 package.json 读：临时仓库也放一份，页面才有东西可断言。
        pkg = cls.repo / "插件" / "dsh-go-march7th" / "package.json"
        pkg.parent.mkdir(parents=True, exist_ok=True)
        pkg.write_text('{"name": "dsh-go-march7th", "version": "9.9.9"}\n', encoding="utf-8")
        cls.runtime = cls.repo / "运行时"
        cls.port = free_port()
        cls.url = f"http://127.0.0.1:{cls.port}"
        cls.out = open(Path(cls.tmp.name) / "console.out", "w+", encoding="utf-8")
        env = os.environ.copy()
        env.update({
            "M7A_HOME": str(cls.repo),
            "M7A_CONSOLE_TOKEN": TOKEN,
            "PYTHONUNBUFFERED": "1",
        })
        cls.proc = subprocess.Popen(
            [sys.executable, str(RUNTIME / "控制台.py"), "--port", str(cls.port)],
            cwd=str(cls.repo), env=env,
            stdout=cls.out, stderr=subprocess.STDOUT)
        try:
            cls._wait_ready()
        except BaseException:
            if cls.proc.poll() is None:
                cls.proc.kill()
                cls.proc.wait(timeout=5)
            cls.out.seek(0)
            print(cls.out.read())
            cls.out.close()
            cls.tmp.cleanup()
            raise

    @classmethod
    def _wait_ready(cls):
        deadline = time.time() + 15
        while time.time() < deadline:
            if cls.proc.poll() is not None:
                raise AssertionError("控制台提前退出")
            try:
                with urllib.request.urlopen(
                        f"{cls.url}/status?t={urllib.parse.quote(TOKEN)}", timeout=1) as r:
                    if r.status == 200:
                        return
            except OSError:
                time.sleep(0.1)
        raise AssertionError("控制台 15 秒内没起来")

    @classmethod
    def tearDownClass(cls):
        proc = cls.proc
        if proc.poll() is None:
            proc.terminate()
            try:
                rc = proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
                raise AssertionError("控制台收到 SIGTERM 后 10 秒没退出")
        else:
            rc = proc.returncode
        cls.out.close()
        cls.tmp.cleanup()
        if rc != 0:
            raise AssertionError(f"控制台 SIGTERM 退出码 {rc}，不是 0")

    # -- 小工具 --
    def get(self, path, *, token=TOKEN):
        url = self.url + path
        if token:
            url += ("&" if "?" in path else "?") + "t=" + urllib.parse.quote(token)
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type", ""), e.read()

    # -- 页面与访问码 --
    def test_home_with_token_serves_skeleton(self):
        status, ctype, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        page = body.decode("utf-8")
        self.assertIn('id="v-tasks"', page)
        self.assertIn('<pre id="term">', page)
        self.assertIn("/app.js", page)
        self.assertIn("差分宇宙", page)
        self.assertIn('id="fsBtn"', page)       # 全屏入口
        self.assertNotIn(TOKEN, page)          # 访问码不回显进页面

    def test_header_shows_plugin_version_once(self):
        """表头版本号来自 插件/…/package.json；只在首页留一处，占位符不能漏出去。"""
        status, _ctype, body = self.get("/")
        self.assertEqual(status, 200)
        page = body.decode("utf-8")
        self.assertEqual(page.count("v9.9.9"), 1)
        self.assertNotIn("__VERSION_BADGE__", page)
        # 子页不重复写版本号：一个号只留一处。
        status, _ctype, body = self.get("/logs")
        self.assertEqual(status, 200)
        self.assertNotIn("v9.9.9", body.decode("utf-8"))

    def test_stage_is_16_9_and_touch_safe(self):
        """画面舞台必须严格 16:9（否则看起来被压扁），且介入时不吃页面滚动。"""
        status, ctype, css = self.get("/app.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", ctype)
        body = css.decode("utf-8")
        self.assertIn("aspect-ratio:16/9", body)
        self.assertIn("object-fit:contain", body)
        self.assertIn("touch-action:none", body)
        self.assertIn("#screen:fullscreen", body)

        status, _ctype, js = self.get("/app.js")
        self.assertEqual(status, 200)
        script = js.decode("utf-8")
        self.assertIn("function fitScreen", script)
        self.assertIn("requestFullscreen", script)

    def test_home_without_token_is_refused(self):
        status, _ctype, body = self.get("/", token=None)
        self.assertEqual(status, 403)
        self.assertIn("需要访问码", body.decode("utf-8"))

    def test_api_without_token_is_refused(self):
        status, _ctype, _body = self.get("/status", token=None)
        self.assertEqual(status, 403)

    def test_static_assets_are_served(self):
        status, ctype, body = self.get("/app.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", ctype)
        self.assertIn(b"--accent", body)

        status, ctype, body = self.get("/app.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", ctype)
        self.assertIn(b"function poll", body)

    # -- 状态 --
    def test_status_is_valid_json(self):
        status, ctype, body = self.get("/status")
        self.assertEqual(status, 200)
        self.assertIn("application/json", ctype)
        snap = json.loads(body)
        self.assertFalse(snap["running"])
        self.assertFalse(snap["external"])
        self.assertIsNone(snap["code"])
        self.assertEqual(snap["log"], "")
        self.assertEqual(snap["verdict"], "")
        self.assertIn("elapsed", snap)

    def test_readonly_paths_do_not_create_lock(self):
        lock = self.runtime / ".运行锁"
        lock.unlink(missing_ok=True)
        self.get("/")
        self.get("/status")
        self.get("/logs")
        self.assertFalse(lock.exists(), "只读路径不该创建/清空 .运行锁")

        # 已经有锁文件时，只读路径也不能改它（旧实现用 O_RDWR|O_CREAT 打开）。
        lock.write_text("12345\n", encoding="utf-8")
        try:
            self.get("/status")
            self.assertEqual(lock.read_text(encoding="utf-8"), "12345\n")
        finally:
            lock.unlink(missing_ok=True)

    def test_external_task_shows_from_flock(self):
        """外部/AI 起的任务没有本控制台的 proc，也要靠锁显示出来。"""
        lock = self.runtime / ".运行锁"
        holder = subprocess.Popen(
            [sys.executable, "-c",
             "import sys,time;sys.path.insert(0,sys.argv[1]);"
             "from m7a.locks import RunLock;RunLock(sys.argv[2]).acquire();"
             "print('ok',flush=True);time.sleep(30)",
             str(RUNTIME), str(lock), "跑任务.py"],
            stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "ok")
            (self.runtime / ".当前任务.json").write_text(json.dumps({
                "号": 6, "名": "差分宇宙", "pid": holder.pid,
                "开始": int(time.time()) - 5, "来源": "ai",
            }, ensure_ascii=False), encoding="utf-8")
            status, _ctype, body = self.get("/status")
            self.assertEqual(status, 200)
            snap = json.loads(body)
            self.assertTrue(snap["running"])
            self.assertTrue(snap["external"])
            self.assertEqual(snap["task"], "差分宇宙")
            self.assertGreaterEqual(snap["elapsed"], 4)
        finally:
            holder.terminate()
            holder.wait(timeout=5)
            holder.stdout.close()
            (self.runtime / ".当前任务.json").unlink(missing_ok=True)
            lock.unlink(missing_ok=True)

    # -- 日志路由 --
    def test_logs_page_and_missing_log(self):
        status, _ctype, body = self.get("/logs")
        self.assertEqual(status, 200)
        self.assertIn("还没有日志", body.decode("utf-8"))

        status, _ctype, _body = self.get("/log?f=missing-log.log")
        self.assertEqual(status, 404)

    def test_unknown_path_is_404(self):
        status, _ctype, _body = self.get("/nope")
        self.assertEqual(status, 404)

    # -- 前端文件 --
    def test_frontend_files_exist(self):
        import 控制台
        for name in 控制台.UI_FILES:
            self.assertTrue((控制台.UI_DIR / name).is_file(), f"缺前端文件 {name}")

    def test_missing_frontend_reports_clearly(self):
        import 控制台
        with tempfile.TemporaryDirectory() as empty:
            old = 控制台.UI_DIR
            控制台.UI_DIR = Path(empty)
            try:
                with self.assertRaises(SystemExit) as caught:
                    控制台.load_assets()
            finally:
                控制台.UI_DIR = old
        message = str(caught.exception)
        self.assertIn("控制台前端资源缺失", message)
        self.assertIn("index.html", message)


if __name__ == "__main__":
    unittest.main()
