"""云游戏页面的领域动作：认页面状态、点掉客户端弹窗。

这些 JS 片段以前散在 跑任务.py / 画面.py / 预热.py 里，改页面就要满仓库找。
放在这里，测试用假 Session 就能覆盖。

安全边界（不是仓库自嗨，是法律意义上的本人确认）：
「同意 / 我同意 / 接受」这类按钮只允许**检测**，绝不由程序点击。
"""
from __future__ import annotations

from dataclasses import dataclass

from .cdp import CdpError, Session


@dataclass(frozen=True, slots=True)
class PageState:
    lobby: bool = False
    login: bool = False
    queue: bool = False
    consent: bool = False
    terms: bool = False

    @property
    def needs_consent(self) -> bool:
        return self.consent


_STATE_JS = (
    "(()=>{const t=document.body?document.body.innerText:'';"
    "const lf=document.querySelector('#mihoyo-login-platform-iframe');"
    # 登录框要看「可见」才算，登录后 iframe 可能还留在 DOM 里
    "const lv=!!(lf&&lf.getClientRects().length);"
    "const bs=document.querySelectorAll('button,a,[role=\"button\"],span');"
    "let ag=false;"
    "for(const e of bs){const s=(e.innerText||'').trim();"
    "if(/^(我同意|同意|同意并继续|同意并接受|接受|我已知晓)$/.test(s)"
    "&&e.getClientRects().length){ag=true;break;}}"
    "return {lobby:/进入游戏/.test(t),login:lv,"
    "queue:/排队|预计等待/.test(t),consent:ag,"
    "terms:/用户协议|隐私政策|服务条款|个人信息保护/.test(t)}})()"
)

_NOTICE_JS = (
    "(()=>{const b=[...document.querySelectorAll('button,div,span,a')]"
    ".find(e=>/^(我知道了|知道了)$/.test((e.innerText||'').trim())"
    "&&e.getClientRects().length);if(b){b.click();return true}return false})()"
)


def page_state(session: Session | None) -> PageState:
    """当前页面状态；连不上/读不出就全 False（调用方按「还没好」处理）。"""
    if session is None:
        return PageState()
    try:
        value = session.evaluate(_STATE_JS, timeout=5.0)
    except CdpError:
        return PageState()
    if not isinstance(value, dict):
        return PageState()
    return PageState(
        lobby=bool(value.get("lobby")),
        login=bool(value.get("login")),
        queue=bool(value.get("queue")),
        consent=bool(value.get("consent")),
        terms=bool(value.get("terms")),
    )


def dismiss_notice(session: Session | None) -> bool:
    """点云游戏客户端自己的 DOM 弹窗（网络恢复 / 我知道了）；游戏画面是视频流，碰不到。"""
    if session is None:
        return False
    try:
        return bool(session.evaluate(_NOTICE_JS, timeout=3.0))
    except CdpError:
        return False
