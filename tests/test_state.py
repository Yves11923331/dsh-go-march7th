import json
import tempfile
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401
from m7a import state


class JsonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.file = self.dir / "a" / "b.json"

    def test_write_read_roundtrip_creates_parent(self):
        self.assertTrue(state.write_json(self.file, {"名": "差分宇宙", "n": 1}))
        self.assertEqual(state.read_json(self.file), {"名": "差分宇宙", "n": 1})

    def test_no_temp_files_left(self):
        state.write_json(self.file, {"a": 1})
        self.assertEqual([p.name for p in self.file.parent.iterdir()], ["b.json"])

    def test_corrupt_returns_default(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text("{not json", encoding="utf-8")
        self.assertEqual(state.read_json(self.file, {"x": 1}), {"x": 1})
        self.assertEqual(state.read_object(self.file), {})

    def test_non_object_is_not_an_object(self):
        state.write_json(self.file, [1, 2])
        self.assertEqual(state.read_object(self.file), {})

    def test_update_merges_and_keeps_keys(self):
        store = state.JsonStore(self.file)
        store.write({"号": 1, "名": "日常"})
        store.update(结束=100, 码=0)
        self.assertEqual(store.read(), {"号": 1, "名": "日常", "结束": 100, "码": 0})

    def test_write_failure_is_swallowed_by_default(self):
        blocker = self.dir / "file"
        blocker.write_text("x", encoding="utf-8")
        bad = blocker / "sub" / "x.json"      # 父路径是文件，建不出目录
        self.assertFalse(state.write_json(bad, {"a": 1}))
        with self.assertRaises(OSError):
            state.write_json(bad, {"a": 1}, strict=True)

    def test_task_state_fields_match_contract(self):
        store = state.TaskState(self.file)
        store.begin(no=6, name="差分宇宙", task_id="divergent", pid=42,
                    started=1_700_000_000, source="ai", log="/l.log", argv=["6"])
        data = store.read()
        self.assertEqual(
            {k: data[k] for k in ("号", "名", "id", "pid", "开始", "来源", "日志", "参数")},
            {"号": 6, "名": "差分宇宙", "id": "divergent", "pid": 42,
             "开始": 1_700_000_000, "来源": "ai", "日志": "/l.log", "参数": ["6"]})
        store.finish(code=0, at=1_700_000_100)
        self.assertEqual((store.read()["结束"], store.read()["码"]), (1_700_000_100, 0))

    def test_power_mode(self):
        store = state.PowerMode(self.file)
        self.assertEqual(store.get(), "standard")
        self.assertEqual(store.set("low"), "low")
        self.assertEqual(store.get(), "low")
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), {"mode": "low"})
        store.set("bogus")
        self.assertEqual(store.get(), "standard")

    def test_clear(self):
        store = state.JsonStore(self.file)
        store.write({"a": 1})
        self.assertTrue(store.clear())
        self.assertTrue(store.clear())


if __name__ == "__main__":
    unittest.main()
