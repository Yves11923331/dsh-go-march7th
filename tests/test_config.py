import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from tests.helpers import make_runtime  # noqa: F401  (把运行时/加入 sys.path)

from m7a import config, paths


class ParseFlatTest(unittest.TestCase):
    def test_basic_and_comments(self):
        got = config.parse_flat(
            "\ufeff# 注释\n\nchromium: /a/b\n"
            "浏览器profile: /p # 行尾注释\n"
            "三月七目录: /x #y\n")
        self.assertEqual(got["chromium"], "/a/b")
        self.assertEqual(got["浏览器profile"], "/p")
        self.assertEqual(got["三月七目录"], "/x")      # 「空白+#」才算注释

    def test_hash_inside_path_is_kept(self):
        self.assertEqual(config.parse_flat("chromium: /a#b\n")["chromium"], "/a#b")

    def test_colon_and_quotes(self):
        got = config.parse_flat('a: "x: y # z"\nb: \'#not comment\'\n')
        self.assertEqual(got["a"], "x: y # z")
        self.assertEqual(got["b"], "#not comment")

    def test_unclosed_quote(self):
        with self.assertRaises(config.ConfigError):
            config.parse_flat('a: "oops\n')

    def test_malformed_line(self):
        with self.assertRaises(config.ConfigError) as ctx:
            config.parse_flat("chromium /a/b\n")
        self.assertIn("第 1 行", str(ctx.exception))

    def test_empty_key(self):
        with self.assertRaises(config.ConfigError):
            config.parse_flat(": v\n")


class LoadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = make_runtime(Path(self.tmp.name))
        self.paths = paths.Paths(self.repo)
        self.cfg_path = self.paths.config

    def test_load_ok(self):
        cfg = config.load(self.cfg_path)
        self.assertTrue(cfg.chromium.exists())
        self.assertEqual(cfg.shot_limit_mb, 10.0)
        self.assertEqual(cfg.path_issues(), [])

    def test_missing_file_says_how_to_copy(self):
        self.cfg_path.unlink()
        with self.assertRaises(config.ConfigError) as ctx:
            config.load(self.cfg_path)
        self.assertIn("cp", str(ctx.exception))
        self.assertIn("本机路径.example.yaml", str(ctx.exception))

    def test_missing_keys(self):
        self.cfg_path.write_text("chromium: /a\n", encoding="utf-8")
        with self.assertRaises(config.ConfigError) as ctx:
            config.load(self.cfg_path)
        self.assertIn("chromedriver", str(ctx.exception))

    def test_bad_shot_limit_is_warning_not_failure(self):
        text = self.cfg_path.read_text(encoding="utf-8").replace("10", "abc", 1)
        self.cfg_path.write_text(text, encoding="utf-8")
        cfg = config.load(self.cfg_path)
        self.assertEqual(cfg.shot_limit_mb, config.DEFAULT_SHOT_LIMIT_MB)
        self.assertTrue(cfg.warnings)

    def test_path_issues(self):
        cfg = config.load(self.cfg_path)
        broken = replace(cfg, chromium=Path("/definitely/not/here"))
        self.assertEqual(broken.path_issues(), ["chromium（路径不对）"])

    def test_load_optional_reports_missing_file(self):
        self.cfg_path.unlink()
        cfg, issues, warnings = config.load_optional(paths=self.paths)
        self.assertIsNone(cfg)
        self.assertTrue(issues)
        self.assertEqual(warnings, [])

    def test_load_optional_missing_keys_are_short_names(self):
        self.cfg_path.write_text("chromium: /a\n", encoding="utf-8")
        cfg, issues, _ = config.load_optional(paths=self.paths)
        self.assertIsNone(cfg)
        self.assertIn("chromedriver", issues)
        self.assertIn("三月七目录", issues)
        self.assertNotIn("缺少：", " ".join(issues))

    def test_load_optional_ok(self):
        cfg, issues, _ = config.load_optional(paths=self.paths)
        self.assertIsNotNone(cfg)
        self.assertEqual(issues, [])


class PathsTest(unittest.TestCase):
    def test_properties_and_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = paths.Paths(tmp)
            self.assertEqual(p.runtime, Path(tmp).resolve() / "运行时")
            self.assertEqual(p.lock, p.runtime / ".运行锁")
            self.assertEqual(p.plugin, p.repo / "插件" / "dsh-go-march7th")
            with mock.patch.dict(os.environ, {"M7A_HOME": tmp}):
                self.assertEqual(paths.default().repo, Path(tmp).resolve())

    def test_empty_env_falls_back_to_repo(self):
        with mock.patch.dict(os.environ, {"M7A_HOME": "  "}):
            self.assertEqual(paths.default().repo, paths.Paths(paths.default().repo).repo)
            self.assertTrue((paths.default().repo / "运行时").is_dir())

    def test_ensure_runtime_creates(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = paths.Paths(Path(tmp) / "r")
            p.ensure_runtime()
            self.assertTrue(p.runtime.is_dir())


if __name__ == "__main__":
    unittest.main()
