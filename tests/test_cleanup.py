"""清理规则的单测：只碰临时目录，不删任何真实产物。"""
import os
import tempfile
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401  (把 运行时/ 加入 sys.path)
import 清理


def touch(path: Path, size: int, mtime: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    os.utime(path, (mtime, mtime))
    return path


class PlanDirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "shots"
        self.old = touch(self.dir / "a.png", 10, 1000)
        self.mid = touch(self.dir / "b.png", 10, 2000)
        self.new = touch(self.dir / "c.png", 10, 3000)

    def test_over_limit_deletes_oldest_first(self):
        self.assertEqual(清理.plan_dir(self.dir, 清理.图片后缀, limit=20), [self.old])
        self.assertEqual(清理.plan_dir(self.dir, 清理.图片后缀, limit=0),
                         [self.old, self.mid])

    def test_keeps_minimum_versions(self):
        # 上限压到 0 也至少留最新的 keep_min 个
        self.assertEqual(清理.plan_dir(self.dir, 清理.图片后缀, limit=0, keep_min=2),
                         [self.old])
        self.assertEqual(清理.plan_dir(self.dir, 清理.图片后缀, limit=0, keep_min=9), [])

    def test_under_limit_deletes_nothing(self):
        self.assertEqual(清理.plan_dir(self.dir, 清理.图片后缀, limit=10_000), [])

    def test_suffix_filter_and_nested(self):
        log = touch(self.dir / "run.log", 10, 500)
        nested = touch(self.dir / "sub" / "d.png", 10, 400)
        plan = 清理.plan_dir(self.dir, 清理.图片后缀, limit=0)
        self.assertNotIn(log, plan)
        self.assertIn(nested, plan)
        self.assertNotIn(self.new, plan)

    def test_missing_or_empty_dir(self):
        self.assertEqual(清理.plan_dir(Path(self.tmp.name) / "nope", 清理.图片后缀, 0), [])
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        self.assertEqual(清理.plan_dir(empty, 清理.图片后缀, 0), [])

    def test_plan_is_read_only(self):
        before = sorted(p.name for p in self.dir.iterdir())
        清理.plan_dir(self.dir, 清理.图片后缀, limit=0)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), before)


class PlanRecordsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "介入记录"
        self.dir.mkdir()

    def _record(self, stem: str, linked: bool) -> dict:
        import json
        data = {"id": stem, "任务": "日常"}
        if linked:
            data["已生成链接"] = "2026-01-01 00:00:00"
        j = self.dir / f"{stem}.json"
        j.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        companions = {
            "jsonl": self.dir / f"{stem}.jsonl",
            "md": self.dir / f"{stem}.md",
            "求助": self.dir / f"求助-{stem}.md",
        }
        for p in companions.values():
            p.write_text("x", encoding="utf-8")
        return {"json": j, **companions}

    def test_only_linked_records_and_all_companions(self):
        linked = self._record("linked", True)
        unlinked = self._record("unlinked", False)
        plan = 清理.plan_records(self.dir)
        self.assertEqual(set(plan), set(linked.values()))
        self.assertNotIn(unlinked["json"], plan)

    def test_broken_json_skipped(self):
        (self.dir / "bad.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(清理.plan_records(self.dir), [])
        self.assertEqual(清理.plan_records(Path(self.tmp.name) / "nope"), [])

    def test_plan_does_not_delete(self):
        self._record("linked", True)
        plan = 清理.plan_records(self.dir)
        self.assertTrue(plan)
        self.assertTrue((self.dir / "linked.json").exists())


class DryRunTest(unittest.TestCase):
    def test_清目录_dry_run_keeps_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "shots"
            a = touch(d / "a.png", 10, 1000)
            touch(d / "b.png", 10, 2000)
            n, freed = 清理.清目录(d, 清理.图片后缀, limit=10, keep_min=1, dry=True)
            self.assertEqual((n, freed), (1, 10))
            self.assertTrue(a.exists())

    def test_清目录_real_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "shots"
            a = touch(d / "a.png", 10, 1000)
            b = touch(d / "b.png", 10, 2000)
            n, freed = 清理.清目录(d, 清理.图片后缀, limit=10, keep_min=1, dry=False)
            self.assertEqual((n, freed), (1, 10))
            self.assertFalse(a.exists())
            self.assertTrue(b.exists())


class 上限Test(unittest.TestCase):
    def test_cli_overrides_config(self):
        from types import SimpleNamespace
        args = SimpleNamespace(max_mb=3.0, 预设="日常")
        cfg = SimpleNamespace(shot_limit_mb=7.5)
        self.assertEqual(清理.上限(args, cfg, 50), 3.0)

    def test_daily_uses_config_shot_limit(self):
        from types import SimpleNamespace
        args = SimpleNamespace(max_mb=None, 预设="日常")
        cfg = SimpleNamespace(shot_limit_mb=7.5)
        self.assertEqual(清理.上限(args, cfg, 50), 7.5)

    def test_other_presets_keep_their_default(self):
        from types import SimpleNamespace
        args = SimpleNamespace(max_mb=None, 预设="彻底")
        cfg = SimpleNamespace(shot_limit_mb=7.5)
        self.assertEqual(清理.上限(args, cfg, 10), 10)
        self.assertEqual(清理.上限(args, None, 50), 50)


if __name__ == "__main__":
    unittest.main()
