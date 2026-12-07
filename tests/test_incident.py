"""介入记录：脱敏规则与 id 校验的单测（不读真实记录目录）。

敏感样例一律在源码里拆成几段再拼，免得 `自查.py` 把测试数据当成真凭证报出来。
"""
import unittest

import tests.helpers  # noqa: F401  (把 运行时/ 加入 sys.path)
import 介入


def 拼(*parts: str) -> str:
    return "".join(parts)


class 脱敏Test(unittest.TestCase):
    def redact(self, text):
        out, n = 介入.脱敏(text)
        self.assertGreater(n, 0, f"没有替换：{text!r}")
        return out

    def test_phone(self):
        phone = 拼("138", "0013", "8000")
        out = self.redact(f"手机号 {phone} 收验证码")
        self.assertIn("<手机号>", out)
        self.assertNotIn(phone, out)

    def test_uid(self):
        self.assertIn("uid=<uid>", self.redact(拼("UID", ": ", "123456789")))
        self.assertIn("<uid>", self.redact(拼("账号 ", "123456789", " 的信息")))

    def test_token_fields(self):
        for text in (拼("ltoken", "=abcdef123456"), "stoken: abcdef",
                     拼("cookie_token", "=xyz"), "session_id=deadbeef"):
            with self.subTest(text=text):
                self.assertIn("<凭证>", self.redact(text))

    def test_absolute_paths(self):
        for text, box in ((拼("/root/", "workspace/dsh-go-march7th/运行时/日志/x.log"),
                           "<本机路径>"),
                          ("/sdcard/Download/DSH-Go/a.zip", "<手机路径>"),
                          ("/tmp/abc/def.png", "<临时路径>"),
                          ("/storage/emulated/0/DCIM/a.png", "<手机路径>")):
            with self.subTest(text=text):
                self.assertIn(box, self.redact(text))

    def test_email_and_ip(self):
        self.assertIn("<邮箱>", self.redact(拼("联系 someone", "@", "example.com")))
        self.assertIn("<IP>", self.redact("连 192.168.1.10 失败"))

    def test_long_secrets(self):
        self.assertIn("<长串>", self.redact("token " + "A" * 60))
        self.assertIn("<API密钥>", self.redact(拼("sk-", "abcdefghijklmnop")))

    def test_headers_and_url_credentials(self):
        for text, box in (
                (拼("Authorization", ": Bearer abcdefghijk"), "<凭证头>"),
                (拼("cookie", ": ", "ltoken", "=abcdef"), "<Cookie>"),
                ("Bearer abcdefghijk", "Bearer <凭证>"),
                (拼("https://user", ":pass@", "example.com/x"), "<带账号的URL>")):
            with self.subTest(text=text):
                self.assertIn(box, self.redact(text))

    def test_normal_chinese_untouched(self):
        text = "界面卡在登录页，重试 3 次都不行。中文标点，。！还有一句普通的话。"
        out, n = 介入.脱敏(text)
        self.assertEqual(out, text)
        self.assertEqual(n, 0)

    def test_rules_only_grow(self):
        """老规则（路径 / 手机号 / uid / 凭证 / 长串 / IP / 邮箱）一条都不能少。"""
        flags = [p.pattern for p, _ in 介入.规则]
        for needle in (r"/root/", r"/sdcard/", r"/tmp/", "1[3-9]\\d{9}",
                       "uid", "ltoken", "48,", "\\d{1,3}", "@"):
            with self.subTest(needle=needle):
                self.assertTrue(any(needle in f for f in flags), needle)


class 正文Test(unittest.TestCase):
    def test_tolerates_bad_event_fields(self):
        phone = 拼("138", "0013", "8000")
        data = {"号": 1, "任务": "日常", "事件": [
            {"时间": None, "类型": "界面卡住", "说明": f"手机号 {phone} 卡住"},
            "不是字典",
        ], "自愈": [None, 1]}
        body = 介入.正文(data, "")
        self.assertIn("### 脱敏确认", body)
        self.assertIn("已自动脱敏", body)
        self.assertNotIn(phone, body)

    def test_original_keeps_text(self):
        data = {"事件": [{"时间": "2026-01-01 12:00:00", "类型": "停滞", "说明": "x"}]}
        body = 介入.正文(data, "", 原文=True)
        self.assertNotIn("已自动脱敏", body)


class 安全idTest(unittest.TestCase):
    def test_accepts_normal_ids(self):
        self.assertTrue(介入._安全id("250101-1200-日常"))
        self.assertTrue(介入._安全id("20260101T120000"))

    def test_rejects_traversal(self):
        for bad in ("", "..", ".", "../x", "a/b", "a\\b", "/etc/passwd", "x\x00y"):
            with self.subTest(bad=bad):
                self.assertFalse(介入._安全id(bad))


if __name__ == "__main__":
    unittest.main()
