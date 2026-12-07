#!/usr/bin/env python3
"""巡检：给定时任务（AI 巡检）做确定性兜底，避免它一直提醒、一直跑。

为什么单独一个脚本：
  定时任务每次唤醒都要花一次 AI 调用。只靠提示词「有异常才报」不够稳：
  同一个失败会被反复报，任务结束后巡检也不会自己停。这里把判断收成代码：
  输出只有三种结论，定时任务的提示词只管照做。

输出（一行）：
    静默: <原因>          → 回「正常」，立刻结束
    提醒: <一句话>        → 原样转给用户，不展开
    收工: <原因>          → 调用 schedule 工具删掉本巡检任务

规则：
  - 同一状态 30 分钟内只报一次；同一件事最多报 3 次
  - 只在「本次巡检开始之后」出现的结果才报，历史旧账不翻
  - 任务结束后只输出一次「收工」，之后一直静默
  - 巡检自己绝不动手：不停任务、不点同意、不恢复登录态
"""
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = HERE / ".巡检.json"
提醒冷却 = 30 * 60        # 同一指纹的重复提醒间隔（秒）
超时长 = 90 * 60          # 在跑超过这么久就提醒
最多提醒 = 3              # 同一件事最多报几次


def 读快照():
    r = subprocess.run([sys.executable, str(HERE / "面板.py")],
                       capture_output=True, text=True, timeout=90)
    return json.loads(r.stdout)


def 读状态():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def 写状态(d):
    try:
        STATE.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def 指纹(s):
    run = s.get("run") or {}
    if run.get("running"):
        return f"run:{run.get('no')}:{run.get('startedAt')}"
    a = s.get("attention") or ""
    last = s.get("last") or {}
    if a in ("consent", "login", "failed"):
        return f"{a}:{last.get('no')}:{last.get('at')}"
    return "idle"


def 说(结论, 原因=""):
    print(f"{结论}: {原因}".rstrip(": ").rstrip())
    return 0


def main():
    now = int(time.time())
    s = 读快照()
    if not s.get("ok"):
        return 说("静默", "面板状态读不到")

    st = 读状态()
    if not st.get("开始"):
        st["开始"] = now
    run = s.get("run") or {}
    last = s.get("last") or {}
    a = s.get("attention") or ""

    # 收工之后就一直静默：万一定时任务没被删掉，也不再反复提醒
    if st.get("已收工") and not run.get("running"):
        写状态(st)
        return 说("静默", "已收工，等停巡检")

    if run.get("running"):
        st["已收工"] = False
        st["曾见在跑"] = True
        已跑 = now - (run.get("startedAt") or now)
        if 已跑 > 超时长 and now - (st.get("上次超时") or 0) > 提醒冷却:
            st["上次超时"] = now
            写状态(st)
            return 说("提醒", f"「{run.get('name') or '任务'}」已跑 "
                            f"{已跑 // 60} 分钟还没结束，要不要停？")
        写状态(st)
        return 说("静默", f"在跑（{run.get('name') or '任务'}，{已跑 // 60} 分）")

    if st.get("曾见在跑") and not st.get("已收工"):
        st["已收工"] = True
        写状态(st)
        结果 = ""
        if last.get("name"):
            结果 = f"（「{last['name']}」退出码 {last.get('code')}）"
        return 说("收工", f"任务已结束{结果}，巡检可以停了")

    # 历史旧账不翻：只报巡检开始之后出现的结果
    发生 = last.get("at") or 0
    if 发生 < (st.get("开始") or 0) - 60:
        写状态(st)
        return 说("静默", "没有新结果")

    fp = 指纹(s)
    if fp == "idle":
        写状态(st)
        return 说("静默", "空闲")

    已报 = st.get("报过") or {}
    if 已报.get("fp") != fp:
        st["报过"] = {"fp": fp, "次数": 0}
        st["上次提醒"] = 0
    次数 = (st.get("报过") or {}).get("次数", 0)
    if 次数 >= 最多提醒:
        写状态(st)
        return 说("静默", "同一件事已报够")
    if not 冷却到(st, fp):
        写状态(st)
        return 说("静默", "刚报过")

    文案 = {"consent": "停在协议页：需要你本人点「同意」",
            "login": "登录态失效：需要你本人扫码",
            "failed": f"「{last.get('name') or '任务'}」上次失败（退出码 {last.get('code')}）"}.get(a)
    if not 文案:
        写状态(st)
        return 说("静默", "没有要报的")

    st["报过"] = {"fp": fp, "次数": 次数 + 1}
    st["上次提醒"] = now
    写状态(st)
    return 说("提醒", 文案)


def 冷却到(st, fp):
    if st.get("报过", {}).get("fp") != fp:
        return True
    return time.time() - (st.get("上次提醒") or 0) > 提醒冷却


if __name__ == "__main__":
    raise SystemExit(main())
