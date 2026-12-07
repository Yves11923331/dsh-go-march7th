import unittest

import tests.helpers  # noqa: F401
from m7a import tasks


EXPECTED = [
    (1, "日常", "routine"), (2, "每日实训", "daily"), (3, "清体力", "power"),
    (4, "完整运行", "main"), (5, "模拟宇宙", "universe"), (6, "差分宇宙", "divergent"),
    (7, "模拟宇宙-不可知域", "unknowable"), (8, "锄大地", "fight"),
    (9, "混沌回忆", "forgottenhall"), (10, "虚构叙事", "purefiction"),
    (11, "末日幻影", "apocalyptic"), (12, "货币战争", "currencywars"),
    (13, "欢闹厨房", "kitchen"), (14, "启动游戏", "game"), (15, "兑换码", "redemption"),
    (16, "角色面板导出", "character_export"), (17, "界面自检", "screen_test"),
    (18, "消息推送测试", "notify"),
]


class TableTest(unittest.TestCase):
    def test_numbers_do_not_drift(self):
        """用户记住的是数字（6=差分宇宙）；改表必须同步改测试和 选任务.md。"""
        self.assertEqual([(t.no, t.name, t.task_id) for t in tasks.TASKS], EXPECTED)

    def test_unique(self):
        self.assertEqual(len({t.no for t in tasks.TASKS}), len(tasks.TASKS))
        self.assertEqual(len({t.name for t in tasks.TASKS}), len(tasks.TASKS))
        self.assertEqual(len({t.task_id for t in tasks.TASKS}), len(tasks.TASKS))

    def test_windowed_tasks_are_locked(self):
        for no in (5, 8):
            self.assertTrue(tasks.BY_NO[no].lock)
        for name in ("模拟宇宙原生界面", "锄大地原生界面"):
            self.assertTrue(tasks.EXTRA_LOCKS.get(name))

    def test_update_tasks_are_not_locked(self):
        """更新类任务不需要窗口（m7a 的 run_sub_task_update 不启动游戏），别凭空加锁。"""
        for name in ("模拟宇宙更新", "锄大地更新", "触屏模式更新"):
            task = tasks.resolve(name)
            self.assertIsNotNone(task, name)
            self.assertFalse(task.lock, name)


class ResolveTest(unittest.TestCase):
    def test_by_number(self):
        self.assertEqual(tasks.resolve("6").name, "差分宇宙")
        self.assertEqual(tasks.resolve(" 1 ").task_id, "routine")
        self.assertIsNone(tasks.resolve("99"))
        self.assertIsNone(tasks.resolve("0"))

    def test_by_name_and_id(self):
        self.assertEqual(tasks.resolve("日常").no, 1)
        self.assertEqual(tasks.resolve("divergent").no, 6)

    def test_extra_has_no_number(self):
        t = tasks.resolve("差分宇宙循环")
        self.assertIsNotNone(t)
        self.assertIsNone(t.no)
        self.assertEqual(t.task_id, "divergentloop")
        self.assertFalse(t.lock)

    def test_extra_lock(self):
        self.assertIn("云游戏", tasks.resolve("更新游戏").lock)

    def test_empty_and_unknown(self):
        self.assertIsNone(tasks.resolve(""))
        self.assertIsNone(tasks.resolve("不存在的任务"))

    def test_near_suggests(self):
        self.assertIn("日常", tasks.near("日长"))


class OutputTest(unittest.TestCase):
    def test_listing_marks_locks(self):
        text = tasks.listing()
        self.assertIn("6  差分宇宙", text)
        self.assertIn("✗", text)

    def test_json_shape_is_plugin_contract(self):
        data = tasks.as_json()
        self.assertEqual(len(data), 18)
        self.assertEqual(set(data[0]), {"no", "name", "id", "desc", "time", "lock"})
        self.assertEqual(data[5]["id"], "divergent")


if __name__ == "__main__":
    unittest.main()
