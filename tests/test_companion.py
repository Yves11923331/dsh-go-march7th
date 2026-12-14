"""陪跑.py 的可测核心：runid / 洗一行 / 去重 / 停滞与端口状态机 / 记录 / 自愈。

不起浏览器、不连 9222：CDP 只出现在假对象里。
"""
import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import tests.helpers  # noqa: F401  —— 把 运行时/ 放进 sys.path
from tests.helpers import RUNTIME
from m7a import logs, paths, state

import 陪跑


def 任务样例(log=None):
    return {"id": "daily", "号": 1, "名": "日常", "pid": 4321,
            "开始": 1_700_000_000, "来源": "ai",
            "日志": str(log) if log else ""}


class FakeWS:
    """假 CDP 会话：只记调用，不碰网络。"""

    def __init__(self, *, press=(True, "按键 Escape"), video=True):
        self.calls = []
        self.press = press
        self.video = video
        self.closed = False

    def press_key(self, name):
        self.calls.append(("press_key", name))
        return self.press

    def call(self, method, params=None):
        self.calls.append(("call", method, params))
        return {}

    def evaluate(self, expr):
        self.calls.append(("evaluate", expr))
        return self.video

    def close(self):
        self.closed = True


class 记录桩:
    def __init__(self):
        self.自愈 = []


class RunidTest(unittest.TestCase):
    def test_prefers_id_then_number(self):
        self.assertEqual(陪跑.runid({"开始": 1_700_000_000, "id": "daily"}),
                         "1700000000-daily")
        self.assertEqual(陪跑.runid({"号": 6}), "0-6")
        self.assertEqual(陪跑.runid({"id": "", "号": 18}), "0-18")
        self.assertEqual(陪跑.runid({}), "0-task")


class WashLineTest(unittest.TestCase):
    def test_strips_ansi_and_prefix(self):
        line = "\x1b[32m2026-01-02 03:04:05,678 | INFO | 未识别出任何界面\x1b[0m"
        self.assertEqual(陪跑.洗一行(line), "未识别出任何界面")

    def test_plain_line_is_stripped_only(self):
        self.assertEqual(陪跑.洗一行("  普通一行  "), "普通一行")

    def test_prefix_without_ansi(self):
        self.assertEqual(陪跑.洗一行("2026-01-02 03:04:05,678 | ERROR | 炸了"), "炸了")


class DedupeTest(unittest.TestCase):
    def test_same_symptom_same_line_only_once(self):
        d = 陪跑.去重器()
        self.assertTrue(d.命中("界面卡住", "未识别出任何界面"))
        self.assertFalse(d.命中("界面卡住", "未识别出任何界面"))
        self.assertEqual(len(d), 1)

    def test_same_line_different_type_is_new(self):
        d = 陪跑.去重器()
        self.assertTrue(d.命中("断连", "网络异常"))
        self.assertTrue(d.命中("脚本异常", "网络异常"))

    def test_key_is_first_60_chars(self):
        d = 陪跑.去重器()
        head = "x" * 60
        self.assertTrue(d.命中("断连", head + "-第一次"))
        self.assertFalse(d.命中("断连", head + "-第二次"))


class StateMachineTest(unittest.TestCase):
    def test_stagnation_reports_once_until_new_output(self):
        s = 陪跑.陪跑状态(1000.0)
        self.assertFalse(s.该报停滞(1300.0))      # 恰好 300 秒还不算「超过」
        self.assertTrue(s.该报停滞(1300.1))
        self.assertFalse(s.该报停滞(2000.0))      # 报过就等新输出
        s.有输出(2100.0)
        self.assertTrue(s.该报停滞(2400.1))

    def test_port_needs_grace_then_cooldown(self):
        s = 陪跑.陪跑状态(0.0)
        self.assertFalse(s.该报端口(90.0))        # 90 秒宽限
        self.assertTrue(s.该报端口(91.0))
        self.assertFalse(s.该报端口(691.0))       # 10 分钟冷却
        self.assertTrue(s.该报端口(691.1))

    def test_custom_intervals(self):
        s = 陪跑.陪跑状态(0.0, 停滞秒=10, 端口宽限=1, 端口间隔=2)
        self.assertTrue(s.该报停滞(10.1))
        self.assertTrue(s.该报端口(2.1))
        self.assertFalse(s.该报端口(4.1))
        self.assertTrue(s.该报端口(4.2))

    def test_repeated_line_is_not_progress(self):
        """同一句循环刷屏不算新输出，停滞计时不能被它重置。"""
        s = 陪跑.陪跑状态(1000.0)
        self.assertTrue(s.见行(1100.0, "当前页面：未识别画面"))
        self.assertFalse(s.见行(1200.0, "当前页面：未识别画面"))
        self.assertTrue(s.该报停滞(1400.1))

    def test_new_line_still_resets_progress(self):
        s = 陪跑.陪跑状态(1000.0)
        self.assertTrue(s.见行(1100.0, "第 1 步"))
        self.assertTrue(s.见行(1200.0, "第 2 步"))
        self.assertFalse(s.该报停滞(1400.1))

    def test_reconnect_needs_to_persist(self):
        s = 陪跑.陪跑状态(0.0, 重连持续秒=60.0)
        self.assertFalse(s.见重连(0.0, "正在努力重连"))
        self.assertFalse(s.见重连(30.0, "正在努力重连"))
        self.assertTrue(s.见重连(60.1, "正在努力重连"))
        self.assertFalse(s.见重连(70.0, "正在努力重连"))     # 报过一次了
        self.assertFalse(s.见重连(80.0, ""))               # 字样消失，下次重新计时
        self.assertFalse(s.见重连(90.0, "正在重连"))
        self.assertTrue(s.见重连(150.1, "正在努力重连"))

    def test_reconnect_read_failure_keeps_timer(self):
        """CDP 抖动读不到页面（None）不能当成「字样消失」把计时清零。"""
        s = 陪跑.陪跑状态(0.0, 重连持续秒=60.0)
        self.assertFalse(s.见重连(0.0, "正在重连"))
        self.assertFalse(s.见重连(30.0, None))
        self.assertTrue(s.见重连(60.1, "正在重连"))

    def test_window_is_64_lines(self):
        s = 陪跑.陪跑状态(0.0)
        for i in range(65):
            s.见行(float(i), f"第{i}行")
        self.assertTrue(s.见行(100.0, "第0行"))     # 已滑出窗口，算新内容
        self.assertFalse(s.见行(101.0, "第63行"))   # 还在窗口里，算重复


class RecordTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.记录根 = self.dir / "介入记录"
        self.状态文件 = self.dir / ".陪跑.json"
        self.log = self.dir / "任务.log"

    def _new(self):
        return 陪跑.记录(任务样例(self.log), self.记录根, self.状态文件)

    def _quiet(self, fn, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            return fn(*args)

    def test_init_writes_observing_state(self):
        r = self._new()
        d = state.read_object(self.状态文件)
        self.assertEqual(set(d), {"id", "任务", "pid", "开始", "状态", "自愈",
                                  "事件", "记录", "求助", "更新"})
        self.assertEqual(d["id"], "1700000000-daily")
        self.assertEqual(d["任务"], "日常")
        self.assertEqual(d["pid"], 4321)
        self.assertEqual(d["状态"], "观察中")
        self.assertEqual((d["事件"], d["自愈"]), (0, 0))
        self.assertEqual(d["求助"], "")
        self.assertEqual(Path(d["记录"]), r.md)
        self.assertTrue(self.记录根.is_dir())

    def test_add_appends_jsonl_and_summary_and_state(self):
        r = self._new()
        with contextlib.redirect_stdout(io.StringIO()):
            e = r.加("界面卡住", "未识别出任何界面")
        self.assertEqual(e["类型"], "界面卡住")
        lines = r.jsonl.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["说明"], "未识别出任何界面")
        md = r.md.read_text(encoding="utf-8")
        self.assertIn("## 时间线", md)
        self.assertIn("界面卡住：未识别出任何界面", md)
        d = state.read_object(self.状态文件)
        self.assertEqual((d["事件"], d["状态"]), (1, "观察中"))

    def test_add_keeps_action_and_result(self):
        r = self._new()
        r.自愈.append("Escape")
        with contextlib.redirect_stdout(io.StringIO()):
            r.加("自愈", "按了 Escape", "Escape", "成功")
        e = json.loads(r.jsonl.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual((e["动作"], e["结果"]), ("Escape", "成功"))
        d = state.read_object(self.状态文件)
        self.assertEqual(d["自愈"], 1)
        self.assertIn("（Escape成功）", r.md.read_text(encoding="utf-8"))

    def test_escalation_writes_brief_and_flips_state(self):
        r = self._new()
        self._quiet(r.要人, "界面卡住", "卡在加载")
        self.assertTrue(r.需介入)
        brief = Path(r.求助).read_text(encoding="utf-8")
        self.assertTrue(brief.startswith("# 求助：日常 · 1700000000-daily"))
        self.assertIn("- 任务：1 日常", brief)
        self.assertIn("- 症状：界面卡住 — 卡在加载", brief)
        self.assertIn("- 已试过：无", brief)
        self.assertIn("## 最近日志", brief)
        self.assertIn("（日志读不到）", brief)     # 这轮没有日志文件
        self.assertIn("## 怎么办", brief)
        self.assertIn("操作.py <动作> --同意", brief)
        d = state.read_object(self.状态文件)
        self.assertEqual(d["状态"], "需介入")
        self.assertEqual(d["求助"], str(Path(self.记录根 / "求助-1700000000-daily.md")))

    def test_brief_includes_tail_and_attempts(self):
        self.log.write_text("\n".join(f"第{i}行" for i in range(100)), encoding="utf-8")
        r = self._new()
        r.自愈.append("Escape")
        self._quiet(r.要人, "断连", "网络异常")
        brief = Path(r.求助).read_text(encoding="utf-8")
        self.assertIn("- 已试过：Escape", brief)
        self.assertIn("第99行", brief)
        self.assertNotIn("第0行", brief)

    def test_finish_clean_marks_done(self):
        r = self._new()
        self._quiet(r.加, "开始", "跟着跑")
        self._quiet(r.收尾, 0)
        self.assertEqual(state.read_object(self.状态文件)["状态"], "收工")
        result = json.loads((self.记录根 / "1700000000-daily.json").read_text(encoding="utf-8"))
        self.assertEqual(set(result), {"id", "任务", "号", "来源", "开始", "结束",
                                       "退出码", "需介入", "自愈", "事件"})
        self.assertEqual(result["退出码"], 0)
        self.assertFalse(result["需介入"])
        self.assertEqual(result["事件"][-1]["类型"], "收尾")

    def test_finish_after_escalation_keeps_needs_human(self):
        r = self._new()
        self._quiet(r.要人, "脚本异常", "Traceback")
        self._quiet(r.收尾, 1)
        self.assertEqual(state.read_object(self.状态文件)["状态"], "需介入")
        result = json.loads((self.记录根 / "1700000000-daily.json").read_text(encoding="utf-8"))
        self.assertTrue(result["需介入"])
        self.assertEqual(result["退出码"], 1)

    def test_finish_without_code(self):
        r = self._new()
        self._quiet(r.收尾)
        result = json.loads((self.记录根 / "1700000000-daily.json").read_text(encoding="utf-8"))
        self.assertIsNone(result["退出码"])
        self.assertIn("任务结束", result["事件"][-1]["说明"])


class SelfHealTest(unittest.TestCase):
    def setUp(self):
        self.r = 记录桩()

    def test_escape_presses_and_counts(self):
        ws = FakeWS()
        ok, 细节 = 陪跑.自愈(self.r, "Escape", ws)
        self.assertTrue(ok)
        self.assertEqual(细节, "按了 Escape")
        self.assertEqual(self.r.自愈, ["Escape"])
        self.assertEqual(ws.calls, [("press_key", "Escape")])

    def test_action_capped_at_two(self):
        ws = FakeWS()
        陪跑.自愈(self.r, "Escape", ws)
        陪跑.自愈(self.r, "Escape", ws)
        ok, 细节 = 陪跑.自愈(self.r, "Escape", ws)
        self.assertFalse(ok)
        self.assertIn("试满", 细节)
        self.assertEqual(len(self.r.自愈), 2)

    def test_press_failure_is_not_counted(self):
        ws = FakeWS(press=(False, "不支持的键"))
        ok, 细节 = 陪跑.自愈(self.r, "Escape", ws)
        self.assertFalse(ok)
        self.assertIn("不支持的键", 细节)
        self.assertEqual(self.r.自愈, [])

    def test_reload_uses_page_reload(self):
        ws = FakeWS()
        ok, 细节 = 陪跑.自愈(self.r, "重开页面", ws)
        self.assertTrue(ok)
        self.assertEqual(细节, "已刷新页面")
        self.assertEqual(ws.calls, [("call", "Page.reload", {"ignoreCache": False})])

    def test_wait_is_free(self):
        ok, 细节 = 陪跑.自愈(self.r, "等", None)
        self.assertTrue(ok)
        self.assertEqual(细节, "先等它自己走")
        self.assertEqual(self.r.自愈, [])

    def test_unknown_action_is_refused(self):
        ok, 细节 = 陪跑.自愈(self.r, "点击", None)
        self.assertFalse(ok)
        self.assertIn("不认识", 细节)

    def test_without_connection(self):
        with mock.patch.object(陪跑, "连页面", lambda: None):
            ok, 细节 = 陪跑.自愈(self.r, "Escape", None)
        self.assertFalse(ok)
        self.assertIn("9222", 细节)
        self.assertEqual(self.r.自愈, [])

    def test_temporary_connection_is_closed(self):
        ws = FakeWS()
        with mock.patch.object(陪跑, "连页面", lambda: ws):
            ok, _ = 陪跑.自愈(self.r, "重开页面", None)
        self.assertTrue(ok)
        self.assertTrue(ws.closed)


class VideoTest(unittest.TestCase):
    def test_detects_video(self):
        self.assertTrue(陪跑.有视频(FakeWS(video=True)))
        self.assertFalse(陪跑.有视频(FakeWS(video=False)))
        self.assertFalse(陪跑.有视频(None))

    def test_errors_mean_no_video(self):
        class Bad:
            def evaluate(self, _expr):
                raise RuntimeError("连接断了")

        self.assertFalse(陪跑.有视频(Bad()))


class SampleTest(unittest.TestCase):
    """`_采样` 的一轮：读新行 → 归类 → 去重 → 白名单自愈。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.log = self.dir / "任务.log"
        self.args = argparse.Namespace(只观察=False)

    def _记录器(self):
        return 陪跑.记录(任务样例(self.log), self.dir / "记录", self.dir / "陪跑.json")

    def _采样(self, r, follower, 状态, ws, args=None, 去重=None):
        if 去重 is None:
            去重 = 陪跑.去重器()
        with contextlib.redirect_stdout(io.StringIO()):
            return 陪跑._采样(r, follower, 状态, 去重, args or self.args, ws,
                              任务样例(self.log))

    def test_hint_triggers_whitelisted_heal(self):
        self.log.write_text("2026-01-02 03:04:05,678 | INFO | 未识别出任何界面\n",
                            encoding="utf-8")
        r = self._记录器()
        状态 = 陪跑.陪跑状态(time.time())
        ws = FakeWS()
        new_ws = self._采样(r, logs.Follower(self.log), 状态, ws)
        self.assertIs(new_ws, ws)
        self.assertEqual([e["类型"] for e in r.事件], ["界面卡住", "自愈"])
        self.assertEqual(r.自愈, ["Escape"])

    def test_same_line_is_deduped_within_run(self):
        self.log.write_text("2026-01-02 03:04:05,678 | INFO | 未识别出任何界面\n",
                            encoding="utf-8")
        r = self._记录器()
        ws = FakeWS()
        状态 = 陪跑.陪跑状态(time.time())
        去重 = 陪跑.去重器()
        self._采样(r, logs.Follower(self.log), 状态, ws, 去重=去重)
        # 新 Follower 从头再读同一行：共享的去重器应该把它压掉
        self._采样(r, logs.Follower(self.log), 状态, ws, 去重=去重)
        self.assertEqual(len(r.事件), 2)

    def test_dedupe_ignores_log_timestamps(self):
        """同一句错日志时间戳不同，也还是同一个症状，只记一次。"""
        def 写(*秒):
            self.log.write_text("".join(
                f"2026-01-02 03:04:{s:02d},678 | INFO | 未识别出任何界面\n" for s in 秒),
                encoding="utf-8")
        写(5)
        r = self._记录器()
        ws = FakeWS()
        状态 = 陪跑.陪跑状态(time.time())
        去重 = 陪跑.去重器()
        self._采样(r, logs.Follower(self.log), 状态, ws, 去重=去重)
        条数 = len(r.事件)
        写(5, 6)
        self._采样(r, logs.Follower(self.log), 状态, ws, 去重=去重)
        self.assertEqual(len(r.事件), 条数)

    def test_repeated_lines_stall_escalates_without_reload(self):
        """日志一直在刷但全是重复句：按停滞求助，不刷新页面。"""
        r = self._记录器()
        now = time.time()
        状态 = 陪跑.陪跑状态(now - 400.0, 停滞秒=300)
        状态.见行(now - 400.0, "当前页面：未识别画面")
        状态.见行(now - 10.0, "当前页面：未识别画面")
        ws = FakeWS(video=True)
        self._采样(r, None, 状态, ws)
        self.assertIn("只有重复内容", r.事件[-1]["说明"])
        self.assertNotIn("Page.reload", [c[1] for c in ws.calls if c[0] == "call"])
        self.assertTrue(r.需介入)

    def test_observe_mode_does_not_heal(self):
        self.log.write_text("2026-01-02 03:04:05,678 | INFO | 未识别出任何界面\n",
                            encoding="utf-8")
        r = self._记录器()
        状态 = 陪跑.陪跑状态(time.time())
        ws = FakeWS()
        self._采样(r, logs.Follower(self.log), 状态, ws,
                   argparse.Namespace(只观察=True))
        self.assertEqual([e["类型"] for e in r.事件], ["界面卡住"])
        self.assertEqual([c for c in ws.calls if c[0] != "evaluate"], [])
        self.assertEqual(r.自愈, [])

    def test_human_line_is_not_double_logged(self):
        self.log.write_text("2026-01-02 03:04:05,678 | ERROR | 网络异常，连接已断开\n",
                            encoding="utf-8")
        r = self._记录器()
        状态 = 陪跑.陪跑状态(time.time())
        self._采样(r, logs.Follower(self.log), 状态, FakeWS())
        self.assertEqual([e["类型"] for e in r.事件], ["求助"])
        self.assertTrue(r.需介入)

    def test_stagnation_without_video_escalates(self):
        r = self._记录器()
        状态 = 陪跑.陪跑状态(time.time() - 1000.0, 停滞秒=300)
        ws = FakeWS(video=False)
        self._采样(r, None, 状态, ws)
        self.assertIn("断连", r.事件[-1]["说明"])
        self.assertTrue(r.需介入)

    def test_stagnation_without_connection_escalates(self):
        r = self._记录器()
        状态 = 陪跑.陪跑状态(time.time() - 1000.0, 停滞秒=300)
        with mock.patch.object(陪跑, "连页面", lambda: None):
            self._采样(r, None, 状态, None)
        types = [e["类型"] for e in r.事件]
        self.assertIn("停滞", types)
        self.assertTrue(r.需介入)

    def test_unrecognized_screen_is_recorded_without_escaping(self):
        """「未识别画面」只记账不按 ESC（正常过场也会闪），持续没新内容才走停滞。"""
        self.log.write_text("2026-01-02 03:04:05,678 | INFO | 当前页面：未识别画面\n",
                            encoding="utf-8")
        r = self._记录器()
        状态 = 陪跑.陪跑状态(time.time())
        ws = FakeWS()
        self._采样(r, logs.Follower(self.log), 状态, ws)
        self.assertEqual([e["类型"] for e in r.事件], ["界面卡住"])
        self.assertEqual(r.自愈, [])

    def test_reconnect_text_escalates(self):
        class 重连WS(FakeWS):
            def evaluate(self, expr):
                self.calls.append(("evaluate", expr))
                return "正在努力重连" if "正在努力重连" in expr else True

        r = self._记录器()
        状态 = 陪跑.陪跑状态(time.time(), 重连持续秒=60.0)
        状态.见重连(time.time() - 70.0, "正在努力重连")     # 70 秒前就看见过
        self._采样(r, None, 状态, 重连WS())
        types = [e["类型"] for e in r.事件]
        self.assertIn("求助", types)
        self.assertIn("重连", r.事件[-1]["说明"])
        self.assertTrue(r.需介入)

    def test_video_query_ignores_bool_text(self):
        self.assertIsNone(陪跑.重连中(FakeWS()))

    def test_reconnect_text_reader(self):
        class 字WS:
            def evaluate(self, _expr):
                return "正在努力重连"
        self.assertEqual(陪跑.重连中(字WS()), "正在努力重连")

        class 坏WS:
            def evaluate(self, _expr):
                raise RuntimeError("断了")
        self.assertIsNone(陪跑.重连中(坏WS()))


class ExitCodeTest(unittest.TestCase):
    def test_reads_only_same_pid(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = paths.Paths(tmp)
            task = 任务样例()
            state.write_json(p.task_state, {"pid": 4321, "码": 0})
            self.assertEqual(陪跑.读退出码(p, task), 0)
            state.write_json(p.task_state, {"pid": 9999, "码": 3})
            self.assertIsNone(陪跑.读退出码(p, task))
            state.write_json(p.task_state, {"pid": 4321})
            self.assertIsNone(陪跑.读退出码(p, task))


class ProcessTest(unittest.TestCase):
    def test_bad_pid(self):
        self.assertFalse(陪跑.进程在(None))
        self.assertFalse(陪跑.进程在("abc"))
        self.assertFalse(陪跑.进程在(0))

    def test_test_process_is_not_the_runner(self):
        self.assertFalse(陪跑.进程在(os.getpid()))


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.p = paths.Paths(self.dir)

    def _run(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = 陪跑.main(argv, self.p)
        return code, out.getvalue()

    def test_status_without_file(self):
        code, out = self._run(["status"])
        self.assertEqual(code, 0)
        self.assertIn("现在没有陪跑", out)

    def test_help_does_not_need_a_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, str(RUNTIME / "陪跑.py"), "--help"],
                               capture_output=True, text=True, timeout=60,
                               env=dict(os.environ, M7A_HOME=tmp))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("attach", r.stdout)
        self.assertIn("status", r.stdout)

    def test_attach_without_task(self):
        code, out = self._run(["attach"])
        self.assertEqual(code, 2)
        self.assertIn("没有在跑的任务", out)

    def test_status_done(self):
        state.write_json(self.p.companion, {"任务": "日常", "状态": "收工",
                                            "更新": time.time(), "记录": "/tmp/x.md"})
        code, out = self._run(["status"])
        self.assertEqual(code, 0)
        self.assertIn("上次陪跑已结束（日常）", out)

    def test_status_stale_counts_as_finished(self):
        now = time.time()
        state.write_json(self.p.companion, {"任务": "日常", "状态": "观察中",
                                            "更新": now - 601, "开始": now - 700})
        code, out = self._run(["status"])
        self.assertEqual(code, 0)
        self.assertIn("上次陪跑已结束", out)

    def test_status_running(self):
        now = time.time()
        state.write_json(self.p.companion, {
            "任务": "日常", "状态": "观察中", "更新": now, "开始": now - 180,
            "事件": 3, "自愈": 1, "求助": "/tmp/求助.md", "记录": "/tmp/x.md"})
        code, out = self._run(["status"])
        self.assertEqual(code, 0)
        self.assertIn("观察中：日常", out)
        self.assertIn("3 分钟", out)
        self.assertIn("事件 3 条，自愈 1 次", out)
        self.assertIn("求助简报：/tmp/求助.md", out)
        self.assertIn("记录：/tmp/x.md", out)


if __name__ == "__main__":
    unittest.main()
