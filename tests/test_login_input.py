"""登录输入：步骤判断、按钮/输入框定位、协议与验证码动作的单测（不连着真浏览器）。"""
import base64
import unittest

import tests.helpers  # noqa: F401  (把 运行时/ 加入 sys.path)
import 登录输入


class 假WS:
    def __init__(self):
        self.点击 = []
        self.调用 = []

    def click_point(self, x, y, **_):
        self.点击.append((x, y))

    def call(self, method, params=None, timeout=None):
        self.调用.append((method, params))
        if method == "Page.getLayoutMetrics":
            return {"cssLayoutViewport": {"clientWidth": 200, "clientHeight": 100}}
        if method == "Page.captureScreenshot":
            from PIL import Image
            import io
            buf = io.BytesIO()
            Image.new("RGB", (200, 100), "white").save(buf, format="PNG")
            return {"data": base64.b64encode(buf.getvalue()).decode()}
        return {}

    def close(self):
        pass


def 假会话(提示=None, 输入=None, 按钮=None, 类型="tel", 点击="获取验证码",
         验证码框=None, 动作=None, 协议值=None, 偏移=(0, 0)):
    """用固定返回值顶掉 CDP：只验证 Python 这层的选择和提示。"""
    if 验证码框 is None:
            验证码框 = {
            "box": {"x": 790, "y": 247, "w": 340, "h": 386},
            "image": {"x": 809, "y": 307, "w": 302, "h": 261},
            "icons": {"x": 1040, "y": 268, "w": 72, "h": 24},
            "need": 3, "submit_disabled": True}

    class 假(登录输入.会话):
        def __init__(self):
            self.exprs = []
            self.提示 = 提示 if 提示 is not None else {}
            self.输入 = 输入 if 输入 is not None else []
            self.按钮 = 按钮 if 按钮 is not None else ["获取验证码", "登录"]
            self.类型 = 类型
            self.点击 = 点击
            self.验证码框 = 验证码框
            self.动作 = 动作
            self.协议值 = 协议值
            self.ws = 假WS()

        def 登录框(self):
            return "fid", 7, {"x": 偏移[0], "y": 偏移[1], "w": 1920, "h": 880}

        def ev(self, ctx, expr):
            self.exprs.append(expr)
            if "codeSent" in expr:
                return self.提示
            if "geetest_header" in expr:
                return self.验证码框
            if "r.x+r.width/2" in expr:
                return self.动作
            if "placeholder" in expr:
                return self.输入
            if "out.push(t)" in expr:
                return self.按钮
            if "el.closest('button" in expr:
                return self.点击
            if "return !!e.checked" in expr:
                return self.协议值
            if "e.click();return true" in expr:
                if self.协议值 is None:
                    return False
                self.协议值 = not self.协议值
                return True
            if "e.type||'text'" in expr:
                return self.类型
            if "set.call(e" in expr:
                return True
            raise AssertionError("没预料到的 eval：" + expr[:120])
    return 假()


class StepTest(unittest.TestCase):
    def test_captcha_wins_over_code(self):
        self.assertEqual(登录输入.判步骤({"captcha": True, "codeSent": True}), "captcha")

    def test_code_only_after_code_sent(self):
        self.assertEqual(登录输入.判步骤({"codeSent": True}), "code")

    def test_phone_when_not_sent(self):
        # 页面里一直有「获取验证码」四个字，旧写法会被误判成 code。
        self.assertEqual(登录输入.判步骤({}), "phone")

    def test_state_hints_follow_step(self):
        s = 假会话(提示={"agree": True})
        with s:
            st = s.状态()
        self.assertEqual(st["step"], "phone")
        self.assertIn("获取验证码", st["hint"])
        for 提示, 步骤, 关键词 in (
            ({"codeSent": True, "agree": True}, "code", "填进来"),
            ({"captcha": True, "agree": True}, "captcha", "图标"),
        ):
            with 假会话(提示=提示) as t:
                got = t.状态()
            self.assertEqual(got["step"], 步骤)
            self.assertIn(关键词, got["hint"])

    def test_captcha_box_is_moved_into_page_coordinates(self):
        with 假会话(提示={"captcha": True, "agree": True}, 偏移=(10, 20)) as s:
            got = s.状态()
        cap = got["captcha"]
        self.assertEqual(cap["box"]["x"], 800.0)
        self.assertEqual(cap["box"]["y"], 267.0)
        self.assertEqual(cap["need"], 3)
        self.assertIs(cap["submit_disabled"], True)
        self.assertEqual(got["登录"], {"i": 1, "可用": False})

    def test_unchecked_agreement_is_called_out(self):
        with 假会话(提示={"agree": False}) as s:
            st = s.状态()
        self.assertIs(st["协议已勾"], False)
        self.assertTrue(st["hint"].startswith("协议还没勾选"))


class TargetTest(unittest.TestCase):
    def test_button_candidates_drop_outer_containers(self):
        # 「获取验证码」的父容器 innerText 也是这四个字；必须留给最内层，点父容器没反应。
        js = 登录输入.按钮候选JS
        self.assertIn("el.contains(d)", js)
        self.assertIn("cand.some", js)

    def test_click_uses_real_button(self):
        s = 假会话(点击="获取验证码")
        with s:
            out = s.点(1)
        self.assertEqual(out["clicked"], "获取验证码")
        joining = [x for x in s.exprs if "el.closest('button" in x]
        self.assertEqual(len(joining), 1)
        self.assertIn("closest('button,a,[role=button]')", joining[0])
        self.assertIn("els[1]", joining[0])

    def test_fill_numbers_only_visible_inputs(self):
        s = 假会话(类型="tel")
        with s:
            s.填(1, "123456")
        evs = [x for x in s.exprs if "set.call(e" in x]
        self.assertEqual(len(evs), 1)
        self.assertIn("visibility!=='hidden'", evs[0])
        self.assertNotIn("querySelectorAll('input')[", evs[0])

    def test_fill_refuses_password(self):
        with 假会话(类型="password") as s:
            with self.assertRaises(登录输入.参数不对):
                s.填(0, "secret")

    def test_fill_rejects_control_chars_and_too_long(self):
        with 假会话(类型="tel") as s:
            with self.assertRaises(登录输入.参数不对):
                s.填(0, "1" * 41)
            with self.assertRaises(登录输入.参数不对):
                s.填(0, "12\n34")

    def test_fill_allows_empty_to_clear(self):
        with 假会话(类型="tel") as s:
            self.assertEqual(s.填(0, ""), {"ok": True})
        sets = [x for x in s.exprs if "set.call(e" in x]
        self.assertIn('set.call(e,"")', sets[0])


class AgreementTest(unittest.TestCase):
    def test_only_the_agreement_checkbox_is_toggled(self):
        with 假会话(协议值=True) as s:
            out = s.设协议(False)
        self.assertEqual(out, {"ok": True, "checked": False})
        clicks = [x for x in s.exprs if "click();return true" in x]
        self.assertEqual(len(clicks), 1)
        self.assertIn("已阅读并同意", clicks[0])
        self.assertIn("用户协议", clicks[0])

    def test_noop_when_already_in_sync(self):
        with 假会话(协议值=False) as s:
            s.设协议(False)
        self.assertFalse([x for x in s.exprs if "click();return true" in x])

    def test_missing_checkbox_is_an_error(self):
        with 假会话(协议值=None) as s:
            with self.assertRaises(登录输入.参数不对):
                s.设协议(True)

    def test_non_bool_is_refused(self):
        with 假会话(协议值=True) as s:
            with self.assertRaises(登录输入.参数不对):
                s.设协议("false")


class CaptchaActionTest(unittest.TestCase):
    def test_disabled_submit_is_refused(self):
        with 假会话(动作={"x": 40.0, "y": 50.0, "disabled": True}) as s:
            with self.assertRaises(登录输入.参数不对):
                s.验证码动作("确定")
        self.assertEqual(s.ws.点击, [])

    def test_submit_uses_real_mouse_and_frame_offset(self):
        with 假会话(动作={"x": 40.0, "y": 50.0, "disabled": False}, 偏移=(10, 20)) as s:
            out = s.验证码动作("确定")
        self.assertEqual(out, {"ok": True, "clicked": "确定"})
        self.assertEqual(s.ws.点击, [(50.0, 70.0)])

    def test_unknown_action_is_refused(self):
        with 假会话() as s:
            with self.assertRaises(登录输入.参数不对):
                s.验证码动作("乱点")


class ScreenshotTest(unittest.TestCase):
    def test_crop_is_done_locally_not_with_cdp_clip(self):
        from PIL import Image
        import io
        with 假会话() as s:
            data, w, h = s.截图({"x": 10, "y": 20, "w": 50, "h": 30}, scale=2)
        self.assertEqual((w, h), (100, 60))
        self.assertEqual(Image.open(io.BytesIO(data)).size, (100, 60))
        shots = [p for m, p in s.ws.调用 if m == "Page.captureScreenshot"]
        self.assertNotIn("clip", shots[0])

    def test_full_shot_has_no_clip(self):
        with 假会话() as s:
            data, w, h = s.截图()
        self.assertEqual((w, h), (200, 100))
        self.assertTrue(data.startswith(b"\x89PNG"))
        shots = [p for m, p in s.ws.调用 if m == "Page.captureScreenshot"]
        self.assertNotIn("clip", shots[0])


if __name__ == "__main__":
    unittest.main()
