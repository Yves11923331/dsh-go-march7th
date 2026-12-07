import base64
import json
import socket
import unittest

import tests.helpers  # noqa: F401
from m7a import cdp


class FakeTransport:
    """把 send 变成「马上安排响应」，recv 按队列吐出来。"""

    def __init__(self, handler=None):
        self.handler = handler or (lambda msg: [{"id": msg["id"], "result": {}}])
        self.sent = []
        self.queue = []
        self.closed = False

    def send(self, payload):
        msg = json.loads(payload)
        self.sent.append(msg)
        for item in self.handler(msg):
            self.queue.append(json.dumps(item))

    def recv(self):
        return self.queue.pop(0)

    def settimeout(self, value):
        self.timeout = value

    def close(self):
        self.closed = True


def session_with(handler=None):
    return cdp.Session(FakeTransport(handler))


def evaluate_handler(values):
    def handle(msg):
        if msg["method"] == "Runtime.evaluate":
            expr = msg["params"]["expression"]
            for needle, value in values.items():
                if needle in expr:
                    return [{"id": msg["id"], "result": {"result": {"value": value}}}]
            return [{"id": msg["id"], "result": {"result": {"value": None}}}]
        return [{"id": msg["id"], "result": {}}]
    return handle


class RectTest(unittest.TestCase):
    def test_from_value(self):
        self.assertEqual(cdp.Rect.from_value({"x": 1, "y": 2, "w": 100, "h": 200}),
                         cdp.Rect(1, 2, 100, 200))
        self.assertIsNone(cdp.Rect.from_value({"w": 0, "h": 0}))
        self.assertIsNone(cdp.Rect.from_value(None))

    def test_point_clamps(self):
        r = cdp.Rect(10, 20, 100, 200)
        self.assertEqual(r.point(0.5, 0.5), (60, 120))
        self.assertEqual(r.point(-5, 9), (10, 220))


class CallTest(unittest.TestCase):
    def test_skips_unrelated_messages(self):
        def handle(msg):
            return [{"method": "Page.loadEventFired"}, {"id": msg["id"], "result": {"ok": 1}}]
        self.assertEqual(session_with(handle).call("X"), {"ok": 1})

    def test_errors_raise(self):
        def handle(msg):
            return [{"id": msg["id"], "error": {"message": "boom"}}]
        with self.assertRaises(cdp.CdpError):
            session_with(handle).call("X")

    def test_evaluate_exception(self):
        def handle(msg):
            return [{"id": msg["id"], "result": {"exceptionDetails": {"text": "bad"}}}]
        with self.assertRaises(cdp.CdpError):
            session_with(handle).evaluate("1")

    def test_transport_exceptions_become_cdp_error(self):
        class Boom:
            def send(self, payload):
                raise RuntimeError("socket gone")
        with self.assertRaises(cdp.CdpError):
            cdp.Session(Boom()).call("X")

    def test_evaluate_value(self):
        s = session_with(lambda msg: [{"id": msg["id"],
                                       "result": {"result": {"value": 42}}}])
        self.assertEqual(s.evaluate("x"), 42)


class InputTest(unittest.TestCase):
    def test_click_area_uses_video_rect(self):
        s = session_with(evaluate_handler({
            "getBoundingClientRect": {"x": 100, "y": 50, "w": 1000, "h": 500},
        }))
        ok, msg = s.click_area_ratio(0.25, 0.5)
        self.assertTrue(ok)
        presses = [m for m in s._t.sent
                   if m["method"] == "Input.dispatchMouseEvent"
                   and m["params"]["type"] == "mousePressed"]
        self.assertEqual((presses[0]["params"]["x"], presses[0]["params"]["y"]), (350, 300))

    def test_click_area_falls_back_to_viewport(self):
        s = session_with(evaluate_handler({
            "getBoundingClientRect": None,
            "innerWidth": {"x": 0, "y": 0, "w": 800, "h": 600},
        }))
        ok, _ = s.click_area_ratio(0.5, 0.5)
        self.assertTrue(ok)
        presses = [m for m in s._t.sent
                   if m["method"] == "Input.dispatchMouseEvent"
                   and m["params"]["type"] == "mousePressed"]
        self.assertEqual((presses[0]["params"]["x"], presses[0]["params"]["y"]), (400, 300))

    def test_click_viewport_ratio_is_separate_semantics(self):
        s = session_with(evaluate_handler({
            "innerWidth": {"x": 0, "y": 0, "w": 200, "h": 100},
            "getBoundingClientRect": {"x": 10, "y": 10, "w": 50, "h": 50},
        }))
        self.assertTrue(s.click_viewport_ratio([(0.5, 0.5)], gap=0))
        presses = [m for m in s._t.sent
                   if m["method"] == "Input.dispatchMouseEvent"
                   and m["params"]["type"] == "mousePressed"]
        self.assertEqual((presses[0]["params"]["x"], presses[0]["params"]["y"]), (100, 50))

    def test_press_key_whitelist(self):
        s = session_with()
        ok, _ = s.press_key("Escape")
        self.assertTrue(ok)
        kinds = [m["params"]["type"] for m in s._t.sent
                 if m["method"] == "Input.dispatchKeyEvent"]
        self.assertEqual(kinds, ["rawKeyDown", "keyUp"])
        ok, msg = s.press_key("Control")
        self.assertFalse(ok)
        self.assertIn("不支持", msg)

    def test_key_table_matches_legacy(self):
        self.assertEqual(set(cdp.KEYS),
                         {"Escape", "Enter", "Space", "Tab", "F", "W", "A", "S", "D",
                          "1", "2", "3"})


class ScreenshotTest(unittest.TestCase):
    def test_clip_and_decode(self):
        payload = base64.b64encode(b"jpeg-bytes").decode()

        def handle(msg):
            if msg["method"] == "Page.captureScreenshot":
                return [{"id": msg["id"], "result": {"data": payload}}]
            if "getBoundingClientRect" in msg["params"]["expression"]:
                return [{"id": msg["id"],
                         "result": {"result": {"value": {"x": 0, "y": 0, "w": 1920, "h": 1080}}}}]
            return [{"id": msg["id"], "result": {"result": {"value": None}}}]

        s = session_with(handle)
        self.assertEqual(s.screenshot_jpeg(max_width=960), b"jpeg-bytes")
        shot = [m for m in s._t.sent if m["method"] == "Page.captureScreenshot"][0]
        self.assertEqual(shot["params"]["clip"]["scale"], 0.5)

    def test_cdp_failure_returns_none(self):
        def handle(msg):
            return [{"id": msg["id"], "error": {"message": "no"}}]
        self.assertIsNone(session_with(handle).screenshot_jpeg())


class ConnectTest(unittest.TestCase):
    def test_no_browser_returns_none(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        self.assertIsNone(cdp.connect(ports=[port], timeout=0.05))


if __name__ == "__main__":
    unittest.main()
