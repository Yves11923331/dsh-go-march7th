"""上游漂移检查：解析与比较全是纯函数，这里只喂字符串和假数据，不联网。"""
import tempfile
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401
from 查上游 import Pin, 上游最新提交, 报告, 正文, 漂移, 读pip清单, 读小助手版本

清单样例 = """
python:
  min: "3.12"
packages:
  pip:
    - ruamel.yaml==0.19.1
    - "requests[socks]==2.34.2"
    - python-socks[asyncio]==2.8.1
  check: python3 -c "import {module}"

browser:
  chromium:
    version: "159.0.8154.6"
upstream:
  repo: https://github.com/moesnow/March7thAssistant
"""


class PipParseTest(unittest.TestCase):
    def test_only_pip_section(self):
        pins = 读pip清单(清单样例)
        self.assertEqual([p.name for p in pins], ["ruamel.yaml", "requests", "python-socks"])
        self.assertEqual(pins[1].version, "2.34.2")

    def test_browser_version_not_mixed_in(self):
        """`browser:` 里也有 version，混进来就会报一堆假漂移。"""
        names = [p.name for p in 读pip清单(清单样例)]
        self.assertNotIn("chromium", names)

    def test_real_manifest_is_parsed(self):
        仓库 = Path(__file__).resolve().parents[1]
        pins = 读pip清单((仓库 / "依赖清单.yaml").read_text(encoding="utf-8"))
        self.assertEqual(len(pins), 17)
        self.assertIn(Pin("selenium", "4.44.0"), pins)

    def test_empty_section(self):
        self.assertEqual(读pip清单("packages:\n  pip:\n  check: x\n"), [])


class UpstreamFileTest(unittest.TestCase):
    def test_reads_commit_and_date(self):
        text = "# 注释\ncommit: c2ec1b2   # 行尾注释\ndate: 2026-12-02\n"
        data = 读小助手版本(text)
        self.assertEqual(data["commit"], "c2ec1b2")
        self.assertEqual(data["date"], "2026-12-02")

    def test_prefix_compare(self):
        self.assertFalse(漂移("c2ec1b2", "c2ec1b2aabbccdd"))
        self.assertTrue(漂移("c2ec1b2", "9aad5be0011"))
        self.assertFalse(漂移("", "9aad5be"))
        self.assertFalse(漂移("c2ec1b2", ""))

    def test_url_parsed_for_api(self):
        取到 = {}

        def 假取json(url, timeout=20.0):
            取到["url"] = url
            return [{"sha": "abc1234"}]

        self.assertEqual(上游最新提交("https://github.com/moesnow/March7thAssistant", 假取json),
                         "abc1234")
        self.assertIn("api.github.com/repos/moesnow/March7thAssistant", 取到["url"])

    def test_bad_url(self):
        with self.assertRaises(ValueError):
            上游最新提交("https://example.com/nope", lambda url, timeout=20.0: [])


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        (self.repo / "依赖清单.yaml").write_text(清单样例, encoding="utf-8")
        rt = self.repo / "运行时"
        rt.mkdir()
        (rt / "小助手版本.yaml").write_text("commit: c2ec1b2\ndate: 2026-12-02\n",
                                          encoding="utf-8")

    def 假取json(self, *, 提交="c2ec1b2ffff", 版本=None):
        def 取(url, timeout=20.0):
            if "api.github.com" in url:
                return [{"sha": 提交}]
            name = url.split("/pypi/")[1].split("/")[0]
            return {"info": {"version": (版本 or {}).get(name, "老版本")}}
        return 取

    def test_no_drift(self):
        r = 报告(self.repo, 取json=self.假取json(版本={"ruamel.yaml": "0.19.1",
                                                    "requests": "2.34.2",
                                                    "python-socks": "2.8.1"}))
        self.assertFalse(r["drift"])
        self.assertEqual(len(r["pins"]), 3)

    def test_drift_detected(self):
        r = 报告(self.repo, 取json=self.假取json(提交="9aad5be",
                                              版本={"ruamel.yaml": "0.19.2",
                                                    "requests": "2.34.2",
                                                    "python-socks": "2.8.1"}))
        self.assertTrue(r["drift"])
        self.assertTrue(r["upstream"]["drifted"])
        变了的 = [p["name"] for p in r["pins"] if p["drifted"]]
        self.assertEqual(变了的, ["ruamel.yaml"])

    def test_network_error_is_recorded_not_raised(self):
        def 炸(url, timeout=20.0):
            raise OSError("断网")

        r = 报告(self.repo, 取json=炸)
        self.assertFalse(r["drift"])
        self.assertTrue(r["errors"])
        self.assertIn("取上游提交失败", r["errors"][0])

    def test_offline_skips_network(self):
        def 不该被调用(url, timeout=20.0):
            raise AssertionError("离线模式不该联网")

        r = 报告(self.repo, 取json=不该被调用, 联网=False)
        self.assertEqual(r["upstream"]["latest"], "")
        self.assertFalse(r["drift"])


class IssueBodyTest(unittest.TestCase):
    def test_body_lists_only_drifted_pins(self):
        报告数据 = {
            "upstream": {"repo": "x", "recorded": "c2ec1b2", "recordedDate": "",
                         "latest": "9aad5beaaa", "drifted": True},
            "pins": [{"name": "selenium", "recorded": "4.44.0", "latest": "4.54.0",
                      "drifted": True},
                     {"name": "numpy", "recorded": "2.4.6", "latest": "2.4.6", "drifted": False}],
            "drift": True,
            "errors": [],
        }
        文 = 正文(报告数据)
        self.assertIn("`9aad5be`", 文)
        self.assertIn("selenium", 文)
        self.assertNotIn("numpy", 文)            # 没变的依赖不该进表格
        self.assertIn("1/2", 文)
        self.assertIn("改代码前必读.md", 文)       # 必须指回处理流程

    def test_body_without_drift_has_no_table(self):
        文 = 正文({"upstream": {"recorded": "a", "latest": "a", "drifted": False},
                  "pins": [], "drift": False, "errors": []})
        self.assertNotIn("| 依赖 |", 文)


if __name__ == "__main__":
    unittest.main()
