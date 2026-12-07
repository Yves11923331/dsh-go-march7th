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
        for 变量, 相对 in (("PKG_DIR", "插件/dsh-go-march7th"),
                          ("CHANGELOG", "CHANGELOG.md")):
            self.assertIn(f'{变量}="{相对}"', 脚本)
            self.assertTrue((REPO / 相对).exists(), f"{相对} 不存在")

    def test_release_script_refuses_other_branches(self):
        """tag 只打在 main 上：这条规矩写在脚本里，不能只写在文档里。"""
        脚本 = (REPO / "发版.sh").read_text(encoding="utf-8")
        self.assertIn('[ "$BRANCH" = main ]', 脚本)

    def test_release_script_accepts_handwritten_notes(self):
        """稳定版的变更说明是人写的：脚本必须支持 --正文=文件，否则只能发自动提交列表。"""
        脚本 = (REPO / "发版.sh").read_text(encoding="utf-8")
        self.assertIn("--正文=*)", 脚本)
        self.assertIn('cp "$NOTES" /tmp/发版正文.md', 脚本)

    def test_shell_and_workflows_use_ascii_identifiers(self):
        """bash 不认中文标识符：`包名=xxx` 会被当成命令，一跑就 127。

        真踩过两次：发版.sh 干跑一次就炸；workflow 里 `标题=` 让 GitHub 判失败。
        所以拿测试钉住所有 shell 脚本和 workflow 里的 run 块，别再写回去。
        """
        import re
        坏的: list[str] = []
        文件 = sorted(REPO.glob("*.sh")) + sorted((REPO / ".github/workflows").glob("*.yml"))
        for 路径 in 文件:
            文本 = 路径.read_text(encoding="utf-8")
            # heredoc 里的 Python 允许中文变量名，先剔掉
            代码 = re.sub(r"<<'PY'.*?\nPY\n", "", 文本, flags=re.S)
            for 行号, 行 in enumerate(代码.splitlines(), 1):
                if re.match(r"^\s*[^\x00-\x7F][^=:()]*=", 行):
                    坏的.append(f"{路径.name}:{行号}: {行.strip()}")
        self.assertEqual(坏的, [], f"这些行在用中文变量名：\n" + "\n".join(坏的))


if __name__ == "__main__":
    unittest.main()
