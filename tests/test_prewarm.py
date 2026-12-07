"""预热.py 的契约：注入键/值一字不差、BASE_FLAGS 顺序、接管 TAG、三态登录恢复。"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401  —— 把 运行时/ 放进 sys.path
from tests.helpers import RUNTIME
from m7a import procs

import 预热

SETTINGS_KEY = "clgm_web_app_settings_hkrpg_cn"
CLIENT_KEY = "clgm_web_app_client_store_config_hkrpg_cn"

# 手写的 JSON 文本：和 json.dumps 的默认输出逐字对齐。改注入值必须同步这里，
# 这就是「键和 JSON 值一字不差」的锁。
EXPECTED_SETTINGS_TEXT = (
    '{"kickoutMinMigratedFromUseConfig": true, '
    '"showGameMenuSettingGuideMigratedFromUseConfig": true, '
    '"showGameMenuSettingGuide": false, '
    '"gameLang": "zh-CN", '
    '"videoModeSmoothFirstToggleConfirmed": true, '
    '"videoMode": 0}'
)
EXPECTED_CLIENT_TEXT = (
    '{"showGameMenuGuide": false, '
    '"volume": 1, '
    '"showGameStatBar": false, '
    '"gameStatBarType": "verbose", '
    '"speedLimitGearId": "__QUALITY__", '
    '"fabPosition": {"x": 0.0, "y": 0.35}, '
    '"showMouseStatusGuide": false, '
    '"enableVolume": true}'
)

SETITEM = re.compile(r"localStorage\.setItem\('([^']+)',(\"(?:\\.|[^\"\\])*\")\);")

EXPECTED_BASE_FLAGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--mute-audio",
    "--disable-extensions",
    "--disable-background-networking",
    "--disable-sync",
    "--no-first-run",
    "--js-flags=--max-old-space-size=256",
    "--lang=zh-CN",
    "--force-device-scale-factor=1.0",
    "--disable-blink-features=AutomationControlled",
]


def payloads(script):
    """从注入脚本里取出 {键: JSON 文本}；取不到就是注入被改坏了。"""
    pairs = SETITEM.findall(script)
    return {k: json.loads(v) for k, v in pairs}


class StorageScriptTest(unittest.TestCase):
    def test_wrapper_is_unchanged(self):
        script = 预热.storage_init_script("2")
        self.assertTrue(script.startswith("try{localStorage.setItem('" + SETTINGS_KEY + "',"))
        self.assertTrue(script.endswith("}catch(e){}"))
        self.assertIn(f"localStorage.setItem('{CLIENT_KEY}',", script)

    def test_json_text_is_byte_exact(self):
        got = payloads(预热.storage_init_script("2"))
        self.assertEqual(sorted(got), sorted([SETTINGS_KEY, CLIENT_KEY]))
        self.assertEqual(got[SETTINGS_KEY], EXPECTED_SETTINGS_TEXT)
        self.assertEqual(got[CLIENT_KEY], EXPECTED_CLIENT_TEXT.replace("__QUALITY__", "2"))

    def test_values_are_parsable_and_semantic(self):
        got = payloads(预热.storage_init_script("0"))
        settings = json.loads(got[SETTINGS_KEY])
        client = json.loads(got[CLIENT_KEY])
        self.assertEqual(settings["gameLang"], "zh-CN")
        self.assertEqual(settings["videoMode"], 0)       # 整数，不是 "0"
        self.assertIsInstance(settings["videoMode"], int)
        self.assertIs(settings["videoModeSmoothFirstToggleConfirmed"], True)
        self.assertIs(client["showGameMenuGuide"], False)
        self.assertEqual(client["speedLimitGearId"], "0")  # 档位是字符串
        self.assertEqual(client["fabPosition"], {"x": 0.0, "y": 0.35})

    def test_quality_goes_through_all_gears(self):
        for q in ("0", "1", "2", "3"):
            client = json.loads(payloads(预热.storage_init_script(q))[CLIENT_KEY])
            self.assertEqual(client["speedLimitGearId"], q)

    def test_quality_names_cover_all_gears(self):
        self.assertEqual(sorted(预热.QUALITY_NAME), ["0", "1", "2", "3"])
        self.assertIn("超清", 预热.QUALITY_NAME.values())

    def test_page_state_js_keeps_the_contract_keys(self):
        self.assertIn(SETTINGS_KEY, 预热.PAGE_STATE_JS)
        self.assertIn(CLIENT_KEY, 预热.PAGE_STATE_JS)
        self.assertIn("#mihoyo-login-platform-iframe", 预热.PAGE_STATE_JS)
        self.assertIn("进入游戏", 预热.PAGE_STATE_JS)


class BaseFlagsTest(unittest.TestCase):
    def test_order_and_content(self):
        self.assertEqual(预热.BASE_FLAGS, EXPECTED_BASE_FLAGS)

    def test_tag_matches_core(self):
        self.assertEqual(预热.TAG, "--march-7th-assistant-sr-cloud-game")
        self.assertEqual(预热.TAG, procs.BROWSER_TAG)

    def test_base_flags_do_not_hardcode_session_specifics(self):
        for flag in 预热.BASE_FLAGS:
            self.assertFalse(flag.startswith("--headless"), flag)
            self.assertFalse(flag.startswith("--user-data-dir"), flag)
            self.assertFalse(flag.startswith("--remote-debugging-port"), flag)

    def test_browser_flags_add_tag_profile_and_port(self):
        flags = 预热.browser_flags("/tmp/profile", no_headless=False)
        self.assertEqual(flags[:len(EXPECTED_BASE_FLAGS)], EXPECTED_BASE_FLAGS)
        self.assertEqual(flags.index(预热.TAG), len(EXPECTED_BASE_FLAGS) + 1)
        self.assertIn("--user-data-dir=/tmp/profile", flags)
        self.assertIn("--remote-debugging-port=9222", flags)
        self.assertIn("--headless=new", flags)

    def test_headless_is_opt_out(self):
        flags = 预热.browser_flags("/tmp/profile", no_headless=True)
        self.assertNotIn("--headless=new", flags)
        self.assertIn(预热.TAG, flags)          # 不带 headless 也必须带 TAG，接管靠它


class TaggedBrowserTest(unittest.TestCase):
    def test_reads_fake_proc_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pid, cmd in (
                ("123", b"chrome\0--march-7th-assistant-sr-cloud-game\0"),
                ("456", b"chrome\0--no-sandbox\0"),
            ):
                (root / pid).mkdir()
                (root / pid / "cmdline").write_bytes(cmd)
            (root / "notapid").mkdir()
            self.assertEqual(预热.已有浏览器(proc_root=root), ["123"])

    def test_none_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(预热.已有浏览器(proc_root=Path(tmp)), [])


class RestoreDecisionTest(unittest.TestCase):
    """三态：True 有凭证 / False 确实没有 / None 读不出来（绝不恢复）。"""

    def test_false_and_backup_true_restores(self):
        self.assertTrue(预热.需要恢复(False, True))

    def test_true_never_restores(self):
        self.assertFalse(预热.需要恢复(True, True))

    def test_unknown_never_restores(self):
        self.assertFalse(预热.需要恢复(None, True))

    def test_no_backup_does_not_restore(self):
        self.assertFalse(预热.需要恢复(False, False))
        self.assertFalse(预热.需要恢复(False, None))

    def test_no_restore_flag_wins(self):
        self.assertFalse(预热.需要恢复(False, True, no_restore=True))


class FakeDriver:
    def __init__(self, results):
        self._results = list(results)
        self.calls = 0

    def execute_script(self, *_args, **_kwargs):
        self.calls += 1
        value = self._results.pop(0) if self._results else False
        if isinstance(value, Exception):
            raise value
        return value

    def execute_cdp_cmd(self, *_args, **_kwargs):
        return {}


class PageReadyTest(unittest.TestCase):
    def test_retries_after_script_errors(self):
        driver = FakeDriver([RuntimeError("页面还没导航完"), False, True])
        slept = []
        self.assertTrue(预热.等页面就绪(driver, 次数=5, 间隔=0, sleep=slept.append))
        self.assertEqual(driver.calls, 3)
        self.assertEqual(len(slept), 2)

    def test_gives_up_after_budget(self):
        driver = FakeDriver([])
        slept = []
        self.assertFalse(预热.等页面就绪(driver, 次数=3, 间隔=0, sleep=slept.append))
        self.assertEqual(driver.calls, 3)
        self.assertEqual(len(slept), 3)          # 旧实现最后一次失败后也 sleep

    def test_read_page_state_tolerates_garbage(self):
        class Bad:
            def execute_script(self, *_a, **_k):
                raise RuntimeError("x")

        self.assertEqual(预热.读页面状态(Bad()), {})
        self.assertEqual(预热.读页面状态(FakeDriver([None])), {})
        self.assertEqual(预热.读页面状态(FakeDriver([{"settings": None}])), {"settings": None})


class CliTest(unittest.TestCase):
    def test_help_does_not_start_anything(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, M7A_HOME=tmp)
            r = subprocess.run([sys.executable, str(RUNTIME / "预热.py"), "--help"],
                               capture_output=True, text=True, timeout=60, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        for flag in ("--chromium", "--driver", "--profile", "--quality", "--hold", "--backup"):
            self.assertIn(flag, r.stdout)


if __name__ == "__main__":
    unittest.main()
