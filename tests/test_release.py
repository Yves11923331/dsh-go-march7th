"""发版配套的一致性检查。

发版脚本本身是 bash（编排 git/gh/npm，不好在单测里跑），
但「它依赖的东西还在不在」可以在离线用例里守住：
改名的目录、被删的标记行、和版本模块分叉的 package.json，都会在这里红。
"""
import json
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401
from m7a import version

REPO = Path(__file__).resolve().parents[1]


class ReleaseAssetsTest(unittest.TestCase):
    def test_changelog_has_insert_marker(self):
        text = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("<!-- 新版本插入到这里 -->", text)

    def test_package_json_matches_version_module(self):
        """两处版本必须一致：发版脚本改的是 package.json，面板读的也是它。"""
        data = json.loads(version.package_file(REPO).read_text(encoding="utf-8"))
        self.assertEqual(version.version(REPO), data["version"])

    def test_release_script_points_at_real_files(self):
        脚本 = (REPO / "发版.sh").read_text(encoding="utf-8")
        for 变量, 相对 in (("包路径", "插件/dsh-go-march7th"),
                          ("变更记录", "CHANGELOG.md")):
            self.assertIn(f'{变量}="{相对}"', 脚本)
            self.assertTrue((REPO / 相对).exists(), f"{相对} 不存在")

    def test_release_script_refuses_other_branches(self):
        """tag 只打在 main 上：这条规矩写在脚本里，不能只写在文档里。"""
        脚本 = (REPO / "发版.sh").read_text(encoding="utf-8")
        self.assertIn('[ "$当前分支" = main ]', 脚本)


if __name__ == "__main__":
    unittest.main()
