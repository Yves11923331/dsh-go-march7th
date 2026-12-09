"""版本模块：从插件 package.json 读，读不到就是 unknown。

这些用例保证一件事：面板/体检在「没 git、没 package.json、JSON 坏了」的环境里
也不会抛异常——它们是最先被跑起来的东西，不能因为版本号挂掉。
"""
import json
import tempfile
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401
from m7a import version


class PackageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)

    def 写(self, data):
        p = version.package_file(self.repo)
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            p.write_text(data, encoding="utf-8")
        else:
            p.write_text(json.dumps(data), encoding="utf-8")
        return p

    def test_reads_version(self):
        self.写({"name": "dsh-go-march7th", "version": "0.5.0-beta.6"})
        self.assertEqual(version.version(self.repo), "0.5.0-beta.6")

    def test_missing_file_is_unknown(self):
        self.assertEqual(version.version(self.repo), version.UNKNOWN)

    def test_broken_json_is_unknown(self):
        self.写("{ 这不是 json")
        self.assertEqual(version.version(self.repo), version.UNKNOWN)

    def test_empty_or_non_string_version_is_unknown(self):
        self.写({"version": ""})
        self.assertEqual(version.version(self.repo), version.UNKNOWN)
        self.写({"version": 5})
        self.assertEqual(version.version(self.repo), version.UNKNOWN)

    def test_hash_matches_git(self):
        """真实仓库里读到的短 sha 应该是 7 位十六进制；不是就说明 git 调用坏了。"""
        here = version.commit(Path(__file__).resolve().parents[1])
        self.assertRegex(here, r"^[0-9a-f]{7,}$")

    def test_not_a_repo_has_no_commit(self):
        self.assertEqual(version.commit(self.repo), "")

    def test_describe_without_commit_is_just_version(self):
        self.写({"version": "1.2.3"})
        self.assertEqual(version.describe(self.repo), "1.2.3")

    def test_prerelease_flag(self):
        self.assertTrue(version.is_prerelease("0.5.0-beta.6"))
        self.assertFalse(version.is_prerelease("0.5.0"))

    def test_label_hides_unknown(self):
        """界面用它：读不到就返回空串，别让「vunknown」印到表头上。"""
        self.写({"version": "0.5.1"})
        self.assertEqual(version.label(self.repo), "v0.5.1")
        self.assertEqual(version.label(Path(self.tmp.name) / "空仓库"), "")


if __name__ == "__main__":
    unittest.main()
