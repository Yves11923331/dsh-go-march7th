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

# 可点击候选：先收集可见、文字在按钮词里的元素，只留最内层的那个。
# 登录框里「获取验证码」的父容器 innerText 也是这四个字，按文档顺序先命中的会是它；
# 点父容器不会触发里面的 <button>（click 只冒泡向上），所以必须取最内层。
# 状态列表和点击共用这一份顺序，前端拿到的编号才对得上。
按钮候选JS = """(()=>{const words=%s;
  const all=Array.from(document.querySelectorAll('button,[role=button],a,span,div'));
  const cand=all.filter(el=>{
    const t=(el.innerText||'').trim();
    if(!t||t.length>12||!words.includes(t))return false;
    const r=el.getBoundingClientRect();
    if(!r.width||!r.height)return false;
    const s=getComputedStyle(el);
    return s.visibility!=='hidden'&&s.display!=='none';
  });
  const out=[],seen=new Set();
  for(const el of cand){
    if(cand.some(d=>d!==el&&el.contains(d)))continue;
    const t=(el.innerText||'').trim();
    if(seen.has(t))continue;
    seen.add(t);out.push(el);
  }
  return out;
})()"""

# 可见输入框：接口里的编号只按可见框排，别让隐藏 tab（例如密码登录）的 input
# 把编号顶偏、甚至把验证码填进隐藏密码框。
可见输入JS = """(()=>Array.from(document.querySelectorAll('input')).filter(el=>{
  const r=el.getBoundingClientRect();
  if(!r.width||!r.height)return false;
  const s=getComputedStyle(el);
  return s.visibility!=='hidden'&&s.display!=='none';
}))()"""

# 极验人机验证（「请在下图依次点击」）的框。只取可见框；拿不到就是没有验证。
# 坐标都相对登录 iframe，调用方再加 iframe 在主页面里的偏移。
验证码框JS = """(()=>{
  const box=document.querySelector('.geetest_box');
  if(!box||!box.getClientRects().length)return null;
  const R=e=>{if(!e)return null;const r=e.getBoundingClientRect();
    if(!r.width||!r.height)return null;
    return {x:r.x,y:r.y,w:r.width,h:r.height}};
  const imgs=Array.from(document.querySelectorAll('.geetest_header img'))
    .filter(e=>e.getClientRects().length);
  let icons=null;
  if(imgs.length){
    const rs=imgs.map(e=>e.getBoundingClientRect());
    const x=Math.min(...rs.map(r=>r.x)), y=Math.min(...rs.map(r=>r.y));
    const x2=Math.max(...rs.map(r=>r.right)), y2=Math.max(...rs.map(r=>r.bottom));
    icons={x,y,w:x2-x,h:y2-y};
  }
  const sub=document.querySelector('.geetest_submit');
  return {box:R(box), image:R(document.querySelector('.geetest_click')),
    icons:icons||R(document.querySelector('.geetest_header')),
    need:imgs.length,
    submit_disabled:!sub||sub.classList.contains('geetest_disable')};
})()"""

# 协议勾选框：只认登录页上那个「已阅读并同意」的 label 里的 checkbox。
协议框JS = """(()=>{const ls=Array.from(document.querySelectorAll('label'))
  .filter(l=>/已阅读并同意|用户协议|隐私政策/.test(l.innerText||''));
  return ls.map(l=>l.querySelector('input[type=checkbox]')).find(Boolean)||null})()"""


def 移框(框, dx, dy):
    """把 iframe 内的矩形平移到主页面坐标（四舍五入到 0.1）。"""
    if not isinstance(框, dict):
        return None
    return {"x": round(float(框.get("x", 0)) + dx, 1),
            "y": round(float(框.get("y", 0)) + dy, 1),
            "w": round(float(框.get("w", 0)), 1),
            "h": round(float(框.get("h", 0)), 1)}


def 判步骤(提示):
    """captcha > code（验证码已发出）> phone。

    不能用「页面里有没有验证码三个字」判断：「获取验证码」按钮一直都在，
    那样永远会被当成已发送，前端也就不会自动切到点图。
    """
    if 提示.get("captcha"):
        return "captcha"
    if 提示.get("codeSent"):
        return "code"
    return "phone"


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
            try:
                已进大厅 = bool(self.ev0(
                    "(()=>{const f=document.querySelector('#mihoyo-login-platform-iframe');"
                    "const loginShown=!!(f&&f.getClientRects().length);"
                    "const enter=Array.from(document.querySelectorAll('div,button,a'))"
                    ".some(e=>/进入游戏/.test((e.innerText||'').trim())&&e.getClientRects().length);"
                    "return !loginShown&&enter})()"))
            except Exception:                # noqa: BLE001 —— 页面读不到就当没确认
                已进大厅 = False
            return {"open": False,
                    "logged_in": 已进大厅,
                    "hint": ("已登录：可以直接跑任务。要手动快照，请先正常关浏览器。"
                             if 已进大厅 else
                             "没检测到登录框：可能已经登录，或者游戏还没打开。")}
        输入 = self.ev(ctx, """(()=>{const out=[];const els=%s;
          els.forEach(el=>out.push({t:(el.type||'text').toLowerCase(),
                    p:(el.placeholder||'').slice(0,40),
                    n:(el.name||'').slice(0,40),m:el.maxLength||0,
                    v:!!(el.value&&el.value.length)}));return out})()""" % 可见输入JS) or []
        按钮 = self.ev(ctx, """(()=>{const els=%s;const out=[];const seen=new Set();
          els.forEach(e=>{const t=(e.innerText||'').trim();if(seen.has(t))return;
            seen.add(t);out.push(t)});return out})()"""
                      % (按钮候选JS % json.dumps(按钮词, ensure_ascii=False))) or []
        提示 = self.ev(ctx, """(()=>{const t=document.body?document.body.innerText:'';
          const ex=document.querySelector('div.qr-expired');
          const qr=document.querySelector('img.qr-loaded');
          const send=Array.from(document.querySelectorAll('button'))
            .find(b=>/获取验证码|重新获取|重新发送|发送验证码/.test((b.innerText||'').trim()));
          const agree=%s;
          const gt=document.querySelector('.geetest_box');
          const lb=Array.from(document.querySelectorAll('button,[role=button]'))
            .find(b=>/^(登录|确认登录)$/.test((b.innerText||'').trim()));
          return {captcha:!!(gt&&gt.getClientRects().length)
                    || /人机验证|请依次点击|点击图中的|点选|拖动滑块|滑块验证|安全验证|依次点击/.test(t),
                  codeSent:(!!send&&/重新|重发|\\d+\\s*(s|秒)/i.test((send.innerText||'').trim()))
                    || /验证码已发送|已发送验证码/.test(t),
                  scanned:/扫码成功/.test(t),
                  agree:agree?!!agree.checked:null,
                  loginReady:!!lb&&!lb.disabled&&!lb.classList.contains('is-disabled')
                    &&lb.getAttribute('aria-disabled')!=='true',
                  qr: (ex&&ex.offsetParent)?'expired':(qr?'shown':'none')}})()"""
                      % 协议框JS) or {}
        步骤 = 判步骤(提示)
        提示语 = {"phone": "填手机号、勾选协议，再点「获取验证码」。",
                  "code": "验证码已发到手机：填进来，6 位填满会自动登录。",
                  "captcha": "人机验证：按提示顺序点下面的图标，再按「确定」（你本人点）。"}[步骤]
        if 提示.get("agree") is False:
            提示语 = "协议还没勾选：在下面的复选框里由你本人勾选。" + 提示语
        登录 = next((i for i, t in enumerate(按钮) if t in ("登录", "确认登录")), None)
        验证码 = None
        if 步骤 == "captcha":
            raw = self.ev(ctx, 验证码框JS) or None
            if raw:
                dx, dy = float(矩形.get("x", 0)), float(矩形.get("y", 0))
                验证码 = {k: 移框(raw.get(k), dx, dy)
                          for k in ("box", "image", "icons")}
                验证码["need"] = int(raw.get("need") or 0)
                验证码["submit_disabled"] = bool(raw.get("submit_disabled"))
        return {"open": True, "step": 步骤,
                "qr": "scanned" if 提示.get("scanned") else 提示.get("qr", "none"),
                "frame": {"x": 矩形.get("x", 0), "y": 矩形.get("y", 0),
                          "w": int(矩形["w"]), "h": int(矩形["h"])},
                "inputs": 输入[:8], "buttons": 按钮[:10],
                "有密码框": any(x["t"] == "password" for x in 输入),
                "协议已勾": 提示.get("agree"),
                "登录": {"i": 登录, "可用": bool(提示.get("loginReady"))},
                "captcha": 验证码,
                "logged_in": False,
                "hint": 提示语}

    # ---------- 动作 ----------
    def 填(self, i, 值):
        if not isinstance(值, str):
            raise 参数不对("没有内容")
        if len(值) > 最多字符 or any(ord(c) < 32 for c in 值):
            raise 参数不对("内容太长或含控制字符")
        _, ctx, _ = self.登录框()
        类型 = self.ev(ctx, """(()=>{const els=%s;const e=els[%d];
          return e?(e.type||'text').toLowerCase():null})()""" % (可见输入JS, int(i)))
        if 类型 is None:
            raise 参数不对("没有这个输入框")
        if 类型 == "password" or 类型 not in 允许类型:
            raise 参数不对("不通过控制台填密码")
        ok = self.ev(ctx, """(()=>{const els=%s;const e=els[%d];if(!e)return false;
          const set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
          set.call(e,%s);
          e.dispatchEvent(new Event('input',{bubbles:true}));
          e.dispatchEvent(new Event('change',{bubbles:true}));
          return true})()""" % (可见输入JS, int(i), json.dumps(值)))
        if not ok:
            raise 参数不对("没找到输入框，页面可能变了")
        return {"ok": True}

    def 设协议(self, 勾):
        """由用户在控制台勾选/取消；只动登录页上的协议复选框，别的不碰。"""
        if not isinstance(勾, bool):
            raise 参数不对("勾选值不对")
        _, ctx, _ = self.登录框()
        # 原生 checkbox 可能被 Element UI 隐藏成 0×0；看它外层 label 是否还在。
        查 = "(()=>{const e=%s;if(!e)return null;const b=e.closest('label')||e;" \
             "const r=b.getBoundingClientRect();if(!r.width||!r.height)return null;" \
             "return !!e.checked})()" % 协议框JS
        当前 = self.ev(ctx, 查)
        if 当前 is None:
            raise 参数不对("登录页上没找到协议勾选框")
        if 当前 == 勾:
            return {"ok": True, "checked": 勾}
        点了 = self.ev(ctx, "(()=>{const e=%s;if(!e)return false;e.click();return true})()"
                        % 协议框JS)
        if not 点了:
            raise 参数不对("协议勾选框点不到，页面可能变了")
        新 = self.ev(ctx, 查)
        if 新 != 勾:
            raise 参数不对("协议勾选框没有变化，可能页面变了")
        return {"ok": True, "checked": 新}

    def 验证码动作(self, 名字):
        """人机验证的「确定 / 刷新 / 关闭」：用真实鼠标事件点验证框里的按钮。"""
        选择 = {"确定": ".geetest_submit", "刷新": ".geetest_refresh",
                "关闭": ".geetest_close"}.get(名字)
        if 选择 is None:
            raise 参数不对("不认识的验证码动作")
        _, ctx, 矩形 = self.登录框()
        就绪 = self.ev(ctx, """(()=>{const box=document.querySelector('.geetest_box');
          if(!box||!box.getClientRects().length)return null;
          const e=document.querySelector(%s);if(!e)return null;
          const r=e.getBoundingClientRect();if(!r.width||!r.height)return null;
          return {x:r.x+r.width/2,y:r.y+r.height/2,
            disabled:%s&&(e.classList.contains('geetest_disable')
              ||e.getAttribute('aria-disabled')==='true')}})()"""
                      % (json.dumps(选择), "true" if 名字 == "确定" else "false"))
        if not 就绪:
            raise 参数不对("验证框不在了")
        if 就绪.get("disabled"):
            raise 参数不对("还没点完图标，先按顺序点图，再按「确定」")
        self.ws.click_point(float(矩形.get("x", 0)) + float(就绪["x"]),
                            float(矩形.get("y", 0)) + float(就绪["y"]))
        return {"ok": True, "clicked": 名字}

    def 点(self, i):
        _, ctx, _ = self.登录框()
        文本 = self.ev(ctx, """(()=>{const els=%s;const el=els[%d];if(!el)return null;
          const t=(el.innerText||'').trim();
          (el.closest('button,a,[role=button]')||el).click();
          return t})()"""
                  % (按钮候选JS % json.dumps(按钮词, ensure_ascii=False), int(i)))
        if not 文本:
            raise 参数不对("没有这个按钮")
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

    def 截图(self, 框=None, scale=1.0):
        """整页视口截图；要局部就用 Pillow 在本地裁，不用 CDP 的 clip。

        CDP 的 clip 截图在这台 headless Chrome 上会把浏览器视口改小成裁剪尺寸
        （实测 1920x880 → 604x523 → 216x72），之后整页和登录框都跟着坏掉。
        所以这里永远只抓整页，再在 Python 里裁 / 放大。返回 (PNG, 宽, 高)。
        """
        import base64
        import io
        from PIL import Image
        视口 = self.ws.call("Page.getLayoutMetrics").get("cssLayoutViewport") or {}
        宽, 高 = int(视口.get("clientWidth") or 0), int(视口.get("clientHeight") or 0)
        r = self.ws.call("Page.captureScreenshot", {
            "format": "png", "fromSurface": True,
            "captureBeyondViewport": False}, timeout=15.0)
        data = base64.b64decode(r["data"])
        if not 框:
            return data, 宽, 高
        x, y = float(框["x"]), float(框["y"])
        cw, ch = float(框["w"]), float(框["h"])
        if x < 0 or y < 0 or cw < 1 or ch < 1:
            raise 参数不对("截图区域不对")
        im = Image.open(io.BytesIO(data)).convert("RGB")
        # 截图可能是 devicePixelRatio 倍：按 CSS 视口和图片像素的比例换算坐标。
        sx = im.width / max(宽, 1)
        sy = im.height / max(高, 1)
        box = (max(0, round(x * sx)), max(0, round(y * sy)),
               min(im.width, round((x + cw) * sx)),
               min(im.height, round((y + ch) * sy)))
        if box[2] <= box[0] or box[3] <= box[1]:
            raise 参数不对("截图区域不在页面里")
        im = im.crop(box)
        k = min(max(float(scale or 1), 1.0), 3.0)
        if k != 1:
            im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))),
                           Image.LANCZOS)
        out = io.BytesIO()
        im.save(out, format="PNG")
        return out.getvalue(), im.width, im.height


def 命令行():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        with 会话() as s:
            if cmd == "status":
                st = s.状态()
                if st.get("logged_in"):
                    import 登录态
                    登录态.标记已验证("console-cli", 最小间隔=20)
                print(json.dumps(st, ensure_ascii=False, indent=1))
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
