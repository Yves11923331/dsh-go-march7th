import unittest

import tests.helpers  # noqa: F401
from m7a import exitcodes as ec


class ExitCodeTest(unittest.TestCase):
    def test_normalize_signals(self):
        self.assertEqual(ec.normalize(-15), 143)
        self.assertEqual(ec.normalize(-2), 130)
        self.assertEqual(ec.normalize(0), 0)
        self.assertEqual(ec.normalize(4), 4)

    def test_describe(self):
        self.assertEqual(ec.describe(0), "成功")
        self.assertEqual(ec.describe(4), "需要扫码登录")
        self.assertEqual(ec.describe(5), "需要本人确认协议")
        self.assertEqual(ec.describe(124), "超时被停止")
        self.assertEqual(ec.describe(None), "未结束")
        self.assertIn("7", ec.describe(7))

    def test_interrupted(self):
        for code in (130, 143, 241, -15, -2):
            self.assertTrue(ec.interrupted(code), code)
        for code in (0, 1, 3, 4, 5, 124, None):
            self.assertFalse(ec.interrupted(code), code)

    def test_constant_values_are_contract(self):
        self.assertEqual(
            (ec.OK, ec.ERROR, ec.NOT_STARTED, ec.LOGIN_REQUIRED,
             ec.CONSENT_REQUIRED, ec.TIMEOUT, ec.INTERRUPTED, ec.TERMINATED),
            (0, 1, 3, 4, 5, 124, 130, 143))


if __name__ == "__main__":
    unittest.main()
