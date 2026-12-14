import os
import tempfile
import time
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401
from m7a import logs


class LatestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def _touch(self, name: str, mtime: float, text: str = "x\n") -> Path:
        p = self.dir / name
        p.write_text(text, encoding="utf-8")
        os.utime(p, (mtime, mtime))
        return p

    def test_picks_newest_and_skips_console(self):
        self._touch("控制台.log", 300)
        old = self._touch("0101-1200-routine.log", 100)
        new = self._touch("0102-1200-daily.log", 200)
        self.assertEqual(logs.latest(self.dir), new)
        self.assertNotEqual(logs.latest(self.dir), old)

    def test_only_console_means_none(self):
        self._touch("控制台.log", 300)
        self.assertIsNone(logs.latest(self.dir))

    def test_missing_dir(self):
        self.assertIsNone(logs.latest(self.dir / "nope"))


class TailTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / "a.log"

    def test_lines_and_truncation(self):
        self.file.write_text("\n".join(f"第{i}行" for i in range(500)) + "\n", encoding="utf-8")
        got = logs.tail(self.file, lines=3)
        self.assertEqual(got, ["第497行", "第498行", "第499行"])

    def test_long_line_is_cut(self):
        self.file.write_text("x" * 500 + "\n", encoding="utf-8")
        self.assertEqual(len(logs.tail(self.file, width=100)[0]), 100)

    def test_partial_first_line_dropped(self):
        self.file.write_text("A" * 3000 + "\n尾巴\n", encoding="utf-8")
        got = logs.tail(self.file, max_bytes=100)
        self.assertNotIn("A" * 3000, got)
        self.assertEqual(got[-1], "尾巴")

    def test_empty_lines_ignored(self):
        self.file.write_text("\n\n有内容\n\n", encoding="utf-8")
        self.assertEqual(logs.tail(self.file), ["有内容"])

    def test_missing_file(self):
        self.assertEqual(logs.tail(self.file), [])
        self.assertEqual(logs.tail(None), [])


class AttentionTest(unittest.TestCase):
    def test_markers(self):
        self.assertEqual(logs.attention(["需要你本人确认协议"]), "consent")
        self.assertEqual(logs.attention(["登录态失效：需要扫码"]), "login")
        self.assertEqual(logs.attention(["[没跑起来] 缺配置"]), "failed")
        self.assertEqual(logs.attention(["== 任务 日常 结束：成功 =="]), "done")
        self.assertEqual(logs.attention(["随便一行"]), "")

    def test_latest_line_wins(self):
        lines = ["登录态失效：需要扫码", "== 任务 日常 结束：成功 =="]
        self.assertEqual(logs.attention(lines), "done")


class FollowerTest(unittest.TestCase):
    def test_incremental_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.log"
            p.write_text("一\n二\n", encoding="utf-8")
            f = logs.Follower(p)
            self.assertEqual(f.read_new(), ["一", "二"])
            self.assertEqual(f.read_new(), [])
            with p.open("a", encoding="utf-8") as fh:
                fh.write("三\n")
            self.assertEqual(f.read_new(), ["三"])

    def test_truncated_file_restarts(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.log"
            p.write_text("第一版\n第二行\n", encoding="utf-8")
            f = logs.Follower(p)
            f.read_new()
            p.write_text("重来\n", encoding="utf-8")
            self.assertEqual(f.read_new(), ["重来"])

    def test_skip_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.log"
            p.write_text("旧的一行\n", encoding="utf-8")
            f = logs.Follower(p)
            f.skip_to_end()
            self.assertEqual(f.read_new(), [])
            with p.open("a", encoding="utf-8") as fh:
                fh.write("新的\n")
            self.assertEqual(f.read_new(), ["新的"])

    def test_missing_file(self):
        f = logs.Follower("/definitely/not/here.log")
        self.assertEqual(f.read_new(), [])


class 发给AITest(unittest.TestCase):
    """失败收尾那段「发给 AI」的块：它是给人整段复制的，格式别乱。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / "1209-1200-routine.log"

    def 写(self, *行):
        self.log.write_text("\n".join(行) + "\n", encoding="utf-8")

    def test_最后错误截图取最新一条(self):
        self.写(
            "错误截图已保存: /tmp/old.png",
            "INFO 还在跑",
            "\x1b[92mINFO\x1b[0m | 错误截图已保存: /tmp/new.png",
        )
        self.assertEqual(logs.最后错误截图(self.log), "/tmp/new.png")

    def test_没有截图就是空串(self):
        self.写("跑起来了", "== 任务 日常 结束：异常结束 ==")
        self.assertEqual(logs.最后错误截图(self.log), "")
        self.assertEqual(logs.最后错误截图(None), "")

    def test_块含任务码日志截图且贴在最后(self):
        行 = logs.发给AI块(self.log, "日常", 1, "异常结束")
        self.assertEqual(行[0], logs.发给AI标记)
        self.assertIn("日常", 行[1])
        self.assertIn("码 1", 行[1])
        self.assertIn(str(self.log), 行[2])
        self.assertTrue(行[3].startswith("截图: 无"))     # 没截图也要说清楚，别让 AI 去猜
        self.assertLessEqual(len(行), 5)

    def test_有截图时带上绝对路径(self):
        self.写("错误截图已保存: /tmp/e.png")
        行 = logs.发给AI块(self.log, "清体力", 124, "超时被停止")
        self.assertEqual(行[3], "截图: /tmp/e.png")

    def test_标记和插件里的一致(self):
        """Python 写、插件读同一个前缀：改一边忘了另一边，复制按钮就永远说「没有失败块」。"""
        插件源 = (Path(__file__).resolve().parents[1] / "插件" / "dsh-go-march7th" / "lib" / "repo.js")
        self.assertIn(f"AI_MARK = '{logs.发给AI前缀}'", 插件源.read_text(encoding="utf-8"))
        self.assertTrue(logs.发给AI标记.startswith(logs.发给AI前缀))


if __name__ == "__main__":
    unittest.main()
