"""退出码：脚本、文档、插件三处共用一套解释。

0 成功 / 1 异常 / 3 没跑起来 / 4 要扫码 / 5 要本人同意 / 124 超时 /
130 用户中断 / 143 被终止。改这里的值等于改对外契约，插件 `结果文案` 同步。
"""
from __future__ import annotations

OK = 0
ERROR = 1
NOT_STARTED = 3
LOGIN_REQUIRED = 4
CONSENT_REQUIRED = 5
TIMEOUT = 124
INTERRUPTED = 130
TERMINATED = 143

MEANINGS: dict[int, str] = {
    OK: "成功",
    ERROR: "异常结束",
    NOT_STARTED: "没跑起来",
    LOGIN_REQUIRED: "需要扫码登录",
    CONSENT_REQUIRED: "需要本人确认协议",
    TIMEOUT: "超时被停止",
    INTERRUPTED: "被中断",
    TERMINATED: "被终止",
}

# 信号退出码归一：subprocess 拿到 -15/-2，shell 折成 241/130。
_SIGNAL_MAP = {-15: TERMINATED, -2: INTERRUPTED}


def normalize(raw: int) -> int:
    return _SIGNAL_MAP.get(raw, raw)


def describe(code: int | None) -> str:
    if code is None:
        return "未结束"
    if code in MEANINGS:
        return MEANINGS[code]
    if code in (241, -15):
        return MEANINGS[TERMINATED]
    if code == -2:
        return MEANINGS[INTERRUPTED]
    return f"退出码 {code}"


def interrupted(code: int | None) -> bool:
    return code in (INTERRUPTED, TERMINATED, 241, -15, -2)
