#!/usr/bin/env python3
"""控制台「登录」页的后端：手机号 / 短信验证码 / 人机验证点图。

和 `扫码登录.py` 的分工：那个负责「切到扫码并导出二维码」，这个负责「在登录框里
填字、点按钮、按坐标点图」。两者都只碰云游戏的登录 iframe，CDP 连接与收发包
统一走 `m7a.cdp.Session`。

**安全边界（改代码前先读）**：
  - 只操作 URL 含 `login-platform` 的登录框，不碰游戏画面和主页面。
  - 只填 tel/text/number/search 输入框；password 直接拒绝（账号密码不走控制台）。
  - **不回读输入框的值**：状态里只有「填没填过」，没有内容；手机号和验证码只在
    内存里经过一次，不写日志、不落盘。
  - 不识别验证码、不自动过验证：点图必须人看人点，页面上有声明。
  - 控制台的所有路由本来就要访问码；这里不额外放宽。

给 `控制台.py` 用，不单独跑。命令行入口只用于自测：
    python3 运行时/登录输入.py status
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from m7a import paths as paths_mod  # noqa: E402

最多字符 = 40
允许类型 = {"tel", "text", "number", "search", ""}
# 只点登录流程里认得的按钮；认不出的让用户用「点图」，避免这里变成任意点击器。
按钮词 = (
    "获取验证码", "发送验证码", "重新获取", "重新发送", "下一步", "登录", "确认登录",
    "短信登录", "验证码登录", "切换", "完成", "确定", "确认", "刷新", "重试",
)


class 无浏览器(Exception):
    pass


class 无登录框(Exception):
    pass


class 参数不对(Exception):
    pass


class 会话:
    """一次请求一个会话；用完就关，不跨请求缓存输入内容。"""

    def __init__(self):
        import 扫码登录 as q  # 复用它的连接与登录框定位（CDP 收发在 m7a.cdp）
        session = q.连()
        if session is None:
            raise 无浏览器()
        self.q = q
        self.ws = session

    def __enter__(self):
        return self

    def __exit__(self, *a):
        try:
            self.ws.close()
        except Exception:                # noqa: BLE001 —— 关不上不影响请求
            pass

    # ---------- 底层 ----------
    def ev0(self, expr):
        """主页面（登录框的宿主页面）里求值。"""
        r = self.ws.call("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": True})
        return (r.get("result") or {}).get("value")

    def 登录框(self):
        """返回 (frameId, ctx, iframe 在主页面里的矩形)；没有就抛 无登录框。"""
        矩形 = self.ev0("(()=>{const f=document.querySelector('#mihoyo-login-platform-iframe');"
                         "if(!f)return null;const r=f.getBoundingClientRect();"
                         "if(r.width<10||r.height<10)return null;"
                         "return {x:r.x,y:r.y,w:r.width,h:r.height}})()")
        fid, ctx = self.q.登录框(self.ws)
        if ctx is None or not 矩形:
            raise 无登录框()
        return fid, ctx, 矩形

    def ev(self, ctx, expr):
        r = self.ws.call("Runtime.evaluate", {
            "expression": expr, "contextId": ctx,
            "returnByValue": True, "awaitPromise": True})
        return (r.get("result") or {}).get("value")

    # ---------- 状态 ----------
    def 状态(self):
        try:
            _, ctx, 矩形 = self.登录框()
        except 无登录框:
            return {"open": False,
                    "hint": "没检测到登录框：可能已经登录，或者游戏还没打开。"}
        输入 = self.ev(ctx, """(()=>{const out=[];document.querySelectorAll('input').forEach(el=>{
          const r=el.getBoundingClientRect();if(!r.width||!r.height)return;
          const s=getComputedStyle(el);if(s.visibility==='hidden'||s.display==='none')return;
          out.push({t:(el.type||'text').toLowerCase(),p:(el.placeholder||'').slice(0,40),
                    n:(el.name||'').slice(0,40),m:el.maxLength||0,
                    v:!!(el.value&&el.value.length)})});return out})()""") or []
        按钮 = self.ev(ctx, "(()=>{const words=%s;const out=[];const seen=new Set();"
                            "document.querySelectorAll('button,[role=button],a,span,div').forEach(el=>{"
                            "const t=(el.innerText||'').trim();if(!t||t.length>12||!words.includes(t))return;"
                            "const r=el.getBoundingClientRect();if(!r.width||!r.height)return;"
                            "if(seen.has(t))return;seen.add(t);out.push(t)});return out})()"
                      % json.dumps(按钮词, ensure_ascii=False)) or []
        提示 = self.ev(ctx, "(()=>{const t=document.body?document.body.innerText:'';"
                            "const ex=document.querySelector('div.qr-expired');"
                            "const qr=document.querySelector('img.qr-loaded');"
                            "return {captcha:/人机验证|请依次点击|点击图中的|点选/.test(t),"
                            "code:/验证码/.test(t),"
                            "scanned:/扫码成功/.test(t),"
                            "qr: (ex&&ex.offsetParent)?'expired':(qr?'shown':'none')}})()") or {}
        if 提示.get("captcha"):
            步骤 = "captcha"
        elif 提示.get("code"):
            步骤 = "code"
        else:
            步骤 = "phone"
        return {"open": True, "step": 步骤,
                "qr": "scanned" if 提示.get("scanned") else 提示.get("qr", "none"),
                "frame": {"w": int(矩形["w"]), "h": int(矩形["h"])},
                "inputs": 输入[:8], "buttons": 按钮[:10],
                "有密码框": any(x["t"] == "password" for x in 输入),
                "hint": {"phone": "填手机号，再点「获取验证码」。",
                         "code": "验证码发到手机后，填进来再点「登录」。",
                         "captcha": "出现了人机验证：用下面的点图，人看人点。"}[步骤]}

    # ---------- 动作 ----------
    def 填(self, i, 值):
        if not isinstance(值, str) or not 值:
            raise 参数不对("没有内容")
        if len(值) > 最多字符 or any(ord(c) < 32 for c in 值):
            raise 参数不对("内容太长或含控制字符")
        _, ctx, _ = self.登录框()
        类型 = self.ev(ctx, "(()=>{const e=document.querySelectorAll('input')[%d];"
                            "return e?(e.type||'text').toLowerCase():null})()" % int(i))
        if 类型 is None:
            raise 参数不对("没有这个输入框")
        if 类型 == "password" or 类型 not in 允许类型:
            raise 参数不对("不通过控制台填密码")
        ok = self.ev(ctx, """(()=>{const e=document.querySelectorAll('input')[%d];if(!e)return false;
          const set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
          set.call(e,%s);
          e.dispatchEvent(new Event('input',{bubbles:true}));
          e.dispatchEvent(new Event('change',{bubbles:true}));
          return true})()""" % (int(i), json.dumps(值)))
        if not ok:
            raise 参数不对("没找到输入框，页面可能变了")
        return {"ok": True}

    def 点(self, i):
        _, ctx, _ = self.登录框()
        文本 = self.ev(ctx, "(()=>{const words=%s;const out=[];const seen=new Set();"
                            "document.querySelectorAll('button,[role=button],a,span,div').forEach(el=>{"
                            "const t=(el.innerText||'').trim();if(!t||t.length>12||!words.includes(t))return;"
                            "const r=el.getBoundingClientRect();if(!r.width||!r.height)return;"
                            "if(seen.has(t))return;seen.add(t);out.push(t)});"
                            "return out[%d]||null})()" % (json.dumps(按钮词, ensure_ascii=False), int(i)))
        if not 文本:
            raise 参数不对("没有这个按钮")
        ok = self.ev(ctx, "(()=>{const t=%s;const el=Array.from("
                          "document.querySelectorAll('button,[role=button],a,span,div'))"
                          ".find(e=>(e.innerText||'').trim()===t&&e.getClientRects().length);"
                          "if(!el)return false;el.click();return true})()"
                  % json.dumps(文本, ensure_ascii=False))
        if not ok:
            raise 参数不对("按钮点不到，页面可能变了")
        return {"ok": True, "clicked": 文本}

    def 点坐标(self, x, y):
        x, y = int(x), int(y)
        视口 = self.ev0("(()=>({w:innerWidth,h:innerHeight}))()") or {}
        if not (0 <= x <= 视口.get("w", 0) and 0 <= y <= 视口.get("h", 0)):
            raise 参数不对("坐标不在页面里")
        自检 = self.ev0("(()=>{const f=document.querySelector('#mihoyo-login-platform-iframe');"
                        "return !!(f&&f.getClientRects().length)})()")
        if not 自检:
            raise 无登录框()
        self.ws.click_point(float(x), float(y))
        return {"ok": True}

    def 截图(self):
        """整页视口截图（含登录框），用于人机验证点图。返回 (PNG bytes, 宽, 高)。"""
        import base64
        视口 = self.ws.call("Page.getLayoutMetrics").get("cssLayoutViewport") or {}
        r = self.ws.call("Page.captureScreenshot", {
            "format": "png", "fromSurface": True,
            "captureBeyondViewport": False}, timeout=15.0)
        return (base64.b64decode(r["data"]),
                int(视口.get("clientWidth") or 0), int(视口.get("clientHeight") or 0))


def 命令行():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        with 会话() as s:
            if cmd == "status":
                print(json.dumps(s.状态(), ensure_ascii=False, indent=1))
                return 0
            if cmd == "shot":
                data, w, h = s.截图()
                out = Path(sys.argv[2]) if len(sys.argv) > 2 else \
                    paths_mod.default().logs / "登录页.png"
                out.parent.mkdir(parents=True, exist_ok=True)
                with out.open("wb") as f:
                    f.write(data)
                print(f"{out} {w}x{h}")
                return 0
    except 无浏览器:
        print("没找到运行中的浏览器（9222/9223）", file=sys.stderr)
        return 3
    except (无登录框, 参数不对) as e:
        print(str(e), file=sys.stderr)
        return 4
    return 2


if __name__ == "__main__":
    sys.exit(命令行())
