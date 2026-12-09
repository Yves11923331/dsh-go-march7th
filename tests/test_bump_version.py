"""改版本.py：只改本地文件，不提交不推。

`发版.sh` 第 3 步调的就是它，所以这里钉住三件事：
就地改 package.json（保留缩进、只有一处变）、在 CHANGELOG 标记行下面插一节、
同一版不许插两次。谁把逻辑搬回 shell 里，`ReleaseScriptUsesBumpScript` 会红。
"""
import contextlib
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def 加载():
    spec = importlib.util.spec_from_file_location("改版本", REPO / "改版本.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


改版本 = 加载()


class BumpVersionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.pkg = self.dir / "package.json"
        self.pkg.write_text('{\n  "name": "x",\n  "version": "0.5.0",\n  "private": false\n}\n',
                            encoding="utf-8")
        self.changelog = self.dir / "CHANGELOG.md"
        self.changelog.write_text(
            "# 变更\n\n" + 改版本.MARKER + "\n\n## v0.5.0 · 2026-12-01\n\n- 上一版\n",
            encoding="utf-8")
        self.notes = self.dir / "notes.md"
        self.notes.write_text("- 面板显示版本号\n", encoding="utf-8")
        # 必须把模块里的真路径挪走：main() 认的是这两个变量，
        # 初版没挪，跑一次单测就把真仓库从 0.5.1 改成了 0.5.0。
        self.真包 = 改版本.PKG_JSON
        self.真日志 = 改版本.CHANGELOG
        改版本.PKG_JSON = self.pkg
        改版本.CHANGELOG = self.changelog
        self.addCleanup(self._还原)

    def _还原(self):
        改版本.PKG_JSON = self.真包
        改版本.CHANGELOG = self.真日志

    def test_改版本号只动那一行且保留缩进(self):
        self.assertEqual(改版本.当前版本(self.pkg), "0.5.0")
        改版本.改版本号("0.5.1", self.pkg)
        self.assertEqual(json.loads(self.pkg.read_text(encoding="utf-8"))["version"], "0.5.1")
        # 缩进和键顺序别被打乱，否则 diff 里整份文件都变了
        self.assertIn('  "name": "x",\n  "version": "0.5.1",\n  "private": false\n',
                      self.pkg.read_text(encoding="utf-8"))

    def test_写变更插在标记行下面且只插一次(self):
        改版本.写变更("0.5.1", "- 面板显示版本号", self.changelog)
        文本 = self.changelog.read_text(encoding="utf-8")
        self.assertLess(文本.index(改版本.MARKER), 文本.index("## v0.5.1"))
        self.assertLess(文本.index("## v0.5.1"), 文本.index("## v0.5.0"))
        self.assertIn("- 面板显示版本号", 文本)
        with self.assertRaises(SystemExit):
            改版本.写变更("0.5.1", "- 重复", self.changelog)

    def test_没有标记行就报错(self):
        self.changelog.write_text("# 变更\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            改版本.写变更("0.5.1", "- x", self.changelog)

    def test_版本号格式(self):
        self.assertTrue(改版本.SEMVER.match("0.5.1"))
        self.assertTrue(改版本.SEMVER.match("0.5.1-beta.2"))
        for 坏 in ("0.5", "v0.5.1", "0.5.1.1", "abc"):
            self.assertIsNone(改版本.SEMVER.match(坏), 坏)

    def test_版本没变就停(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(io.StringIO()):
            改版本.main(["0.5.0"])
        self.assertEqual(改版本.当前版本(self.pkg), "0.5.0")

    def test_main只动临时目录的文件(self):
        """单测不能碰真仓库：跑完 main()，真 package.json 的版本必须原样。"""
        真版本 = 改版本.当前版本(self.真包)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(改版本.main(["0.5.2", "--正文", str(self.notes)]), 0)
        self.assertEqual(json.loads(self.pkg.read_text(encoding="utf-8"))["version"], "0.5.2")
        self.assertIn("## v0.5.2", self.changelog.read_text(encoding="utf-8"))
        self.assertEqual(改版本.当前版本(self.真包), 真版本, "真仓库的版本号被单测改了")

    def test_发版中被调用时不再提示去发版(self):
        """发版.sh 里已经在发版流程中，再刷「没有提交、要发版再跑 发版.sh」会误导人。"""
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(
                改版本.main(["0.5.2", "--正文", str(self.notes), "--发版中"]), 0)
        文本 = out.getvalue()
        self.assertIn("已改：0.5.0 → 0.5.2", 文本)
        self.assertNotIn("没有提交", 文本)
        self.assertNotIn("要发版再跑", 文本)
        self.assertEqual(json.loads(self.pkg.read_text(encoding="utf-8"))["version"], "0.5.2")


class ReleaseScriptUsesBumpScript(unittest.TestCase):
    """发版脚本不许再自己写一份改版本逻辑：两处各一份迟早分叉。"""

    def test_发版sh调的是改版本py(self):
        脚本 = (REPO / "发版.sh").read_text(encoding="utf-8")
        self.assertIn('python3 改版本.py "$VER"', 脚本)
        # 发版时让 改版本.py 闭嘴的部分：它已经在流程里了，不能再提示「去发版」
        self.assertIn("--发版中", 脚本)
        self.assertNotIn("package.json 里没找到唯一的 version 字段", 脚本)
        self.assertTrue((REPO / "改版本.py").is_file())

    def test_改版本py不碰git写操作(self):
        """它只读 git log；commit / tag / push 必须留在发版.sh。"""
        源码 = (REPO / "改版本.py").read_text(encoding="utf-8")
        for 写 in ("git commit", "git tag", "git push"):
            self.assertNotIn(写, 源码)
        self.assertIsNone(re.search(r"subprocess\.run\(\[[^\]]*\"commit\"", 源码))


if __name__ == "__main__":
    unittest.main()
