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


if __name__ == "__main__":
    unittest.main()
