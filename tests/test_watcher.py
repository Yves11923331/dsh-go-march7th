import tempfile
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401
from m7a import watcher


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class Actions:
    def __init__(self, click_ok=True, press_ok=True, notice=False):
        self.clicks = []
        self.keys = []
        self.notices = 0
        self.click_ok = click_ok
        self.press_ok = press_ok
        self.notice = notice

    def click_viewport(self, points):
        self.clicks.append(list(points))
        return self.click_ok

    def press_key(self, name):
        self.keys.append(name)
        return (self.press_ok, "ok" if self.press_ok else "no cdp")

    def dismiss_notice(self):
        self.notices += 1
        return self.notice


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / "run.log"
        self.log.write_text("", encoding="utf-8")
        self.clock = Clock()
        self.actions = Actions()
        self.said = []
        self.fb = watcher.Fallback(self.log, "divergent", self.said.append,
                                   self.actions, clock=self.clock, sleep=lambda _s: None)

    def write(self, *lines):
        with self.log.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")


class TitleTest(Base):
    def test_clicks_at_most_three_and_respects_interval(self):
        self.write("当前界面 标题页 点击进入")
        self.fb.tick()
        self.assertEqual(self.actions.clicks, [[watcher.TITLE_ENTER]])

        self.write("当前界面 标题页 点击进入")
        self.fb.tick()                       # 20 秒内不重复点
        self.assertEqual(len(self.actions.clicks), 1)

        for _ in range(5):
            self.clock.advance(21)
            self.write("当前界面 标题页 点击进入")
            self.fb.tick()
        self.assertEqual(len(self.actions.clicks), 3, "标题页最多点 3 次")
        self.assertIn("标题页", self.said[0])

    def test_cdp_failure_is_reported_not_raised(self):
        self.actions.click_ok = False
        self.write("当前界面 标题页 点击进入")
        self.fb.tick()
        self.assertTrue(any("连不上浏览器" in s for s in self.said))


class BlindTest(Base):
    def test_three_blind_lines_press_escape_once(self):
        self.write("未识别出任何界面", "未识别出任何界面", "未识别出任何界面")
        self.fb.tick()
        self.assertEqual(self.actions.keys, ["Escape"])
        self.assertTrue(any("按 ESC 第 1 次" in s for s in self.said))

    def test_escape_has_gap_and_cap(self):
        for _ in range(3):
            self.write("未识别", "未识别", "未识别")
            self.fb.tick()                   # 同一秒内只触发一次
        self.assertEqual(self.actions.keys, ["Escape"])

        self.clock.advance(16)
        self.write("未识别", "未识别", "未识别")
        self.fb.tick()
        self.assertEqual(len(self.actions.keys), 2)

        self.clock.advance(16)
        self.write("未识别", "未识别", "未识别")
        self.fb.tick()
        self.assertEqual(len(self.actions.keys), 2, "一次运行最多按 2 次")

    def test_normal_line_resets_blind_counter(self):
        self.write("未识别", "未识别", "当前界面 主界面")
        self.write("未识别")
        self.fb.tick()
        self.assertEqual(self.actions.keys, [])


class TeamTest(Base):
    def test_quiet_after_battle_start_triggers_team_fix(self):
        self.write("开始对局")
        self.fb.tick()
        self.assertEqual(self.actions.clicks, [])

        self.clock.advance(100)
        self.fb.tick()
        self.assertEqual(len(self.actions.clicks), 3)
        self.assertEqual(self.actions.clicks[0], watcher.TEAM_SLOTS)
        self.assertEqual(self.actions.clicks[2], [watcher.TEAM_START])
        self.assertTrue(any("配队页" in s for s in self.said))

    def test_team_fix_retries_once_then_stops(self):
        self.write("开始对局")
        self.fb.tick()
        for _ in range(3):
            self.clock.advance(100)
            self.fb.tick()
        self.assertEqual(len(self.actions.clicks), 6, "两轮，每轮 3 组点击")

    def test_detected_line_cancels_team_fix(self):
        self.write("开始对局")
        self.fb.tick()
        self.clock.advance(50)
        self.write("检测到 主界面")
        self.clock.advance(100)
        self.fb.tick()
        self.assertEqual(self.actions.clicks, [])

    def test_only_configured_tasks(self):
        fb = watcher.Fallback(self.log, "routine", self.said.append,
                              self.actions, clock=self.clock, sleep=lambda _s: None)
        self.write("开始对局")
        self.clock.advance(200)
        fb.tick()
        self.assertEqual(self.actions.clicks, [])


class DiffStartTest(Base):
    def test_mode_select_timeout_clicks_start_game(self):
        self.write("2026-12-07 16:24:41 | WARNING | 切换到 差分宇宙-模式选择 超时，准备重试")
        self.fb.tick()
        self.assertEqual(self.actions.clicks, [[watcher.DIFF_START]])
        self.assertTrue(any("开始游戏" in s for s in self.said))

        self.write("2026-12-07 16:24:45 | WARNING | 切换到 差分宇宙-模式选择 超时，准备重试")
        self.fb.tick()
        self.assertEqual(len(self.actions.clicks), 1, "8 秒内不重复点")

        self.clock.advance(9)
        self.write("2026-12-07 16:24:55 | WARNING | 切换到 差分宇宙-模式选择 超时，准备重试")
        self.fb.tick()
        self.assertEqual(len(self.actions.clicks), 2)


class NoticeTest(Base):
    def test_notice_polled_every_three_seconds(self):
        self.actions.notice = True
        self.fb.tick()
        self.assertEqual(self.actions.notices, 1)
        self.assertTrue(any("我知道了" in s for s in self.said))

        self.clock.advance(2)
        self.fb.tick()
        self.assertEqual(self.actions.notices, 1)

        self.clock.advance(2)
        self.fb.tick()
        self.assertEqual(self.actions.notices, 2)

    def test_switch_timeout_dismisses_notice_immediately(self):
        """m7a 正在重试界面切换时，弹窗必须马上清掉，不能等下一轮定时器。"""
        self.actions.notice = True
        self.fb.notice_last = self.clock()
        self.write("2026-12-07 16:05:01 | WARNING | 切换到 差分宇宙-主界面 超时，执行超时操作后重新检测")
        self.fb.tick()
        self.assertEqual(self.actions.notices, 1)
        self.assertTrue(any("我知道了" in s for s in self.said))


if __name__ == "__main__":
    unittest.main()
