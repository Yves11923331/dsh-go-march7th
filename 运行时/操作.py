#!/usr/bin/env python3
"""操作：给 AI 用的「手脚」——每个会改变状态的动作都要用户明确同意。

为什么单独一个脚本：
  出问题时 AI 能读状态、能查日志，但动手得有人负责。这里把「允许做的动作」
  收成一份白名单，每个动作只做一件事；改动状态前必须带 --同意 "<用户原话>"，
  脚本会把原话写进 运行时/日志/操作.log，事后能查是谁同意的。

允许的动作（固定，不能传任意命令）：
  python3 运行时/操作.py 状态
  python3 运行时/操作.py 停任务    --同意 "我同意停掉这次"
  python3 运行时/操作.py 关浏览器  --同意 "好，关掉吧"
  python3 运行时/操作.py 恢复登录态 --同意 "同意恢复登录态"
  python3 运行时/操作.py 跑 日常    --同意 "同意跑日常"
  python3 运行时/操作.py 清理      --同意 "同意清理"

规则：
  - 没有 --同意 一律拒绝，并告诉 AI 该先问用户什么
  - 「停任务 / 关浏览器」只发 SIGTERM，不 kill -9（会丢 cookie）
  - 跑任务、恢复登录态、清理都要求当前没有任务在跑
  - 这个脚本不点「同意」、不识别验证码、不碰账号
"""
import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
LOG = HERE / "日志" / "操作.log"
LOCK = HERE / ".运行锁"
TAG = "--march-7th-assistant-sr-cloud-game"


def 读配置():
    import 面板
    conf, 缺 = 面板.读配置()
    return conf, 缺


def 在跑():
    pid = 锁pid()
    return pid


def 锁pid():
    try:
        pid = int(LOCK.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        return None
    return pid if "跑任务.py" in cmd else None


def 记同意(动作, 原话):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%F %T')} | {动作} | 用户明示同意：{原话.strip()}\n")
    except OSError:
        pass
    print(f"用户明示同意：{原话.strip()}")


def 要同意(动作, 原话, 问什么):
    """没有用户原话就不让动手；返回 True 才能继续。"""
    if not 原话 or len(原话.strip()) < 4:
        print(f"没有用户原话，不能{动作}。")
        print(f"先问用户：{问什么}")
        return False
    记同意(动作, 原话)
    return True


def 动作_状态(_):
    import 面板
    s = 面板.快照()
    run = s.get("run") or {}
    last = s.get("last") or {}
    login = s.get("login") or {}
    if run.get("running"):
        已跑 = int(time.time()) - (run.get("startedAt") or time.time())
        print(f"在跑：{run.get('name') or '任务'}（{已跑 // 60} 分钟，来源 {run.get('source') or '?'}）")
    else:
        尾巴 = ""
        if last.get("name"):
            尾巴 = f"；上次：{last['name']} 退出码 {last.get('code')}（{time.strftime('%m-%d %H:%M', time.localtime(last.get('at') or 0))}）"
        print(f"空闲{尾巴}")
    登录 = "有" if login.get("profile") is True else ("没有" if login.get("profile") is False else "读不出来")
    print(f"关注点：{s.get('attention') or '无'}；登录态：{登录}"
          f"；备份：{'有' if login.get('backup_exists') else '无'}")
    return 0


def 动作_停任务(args):
    if not 要同意("停任务", args.同意, "要不要停掉现在这次任务？会正常关浏览器、cookie 落盘。"):
        return 1
    pid = 在跑()
    if not pid:
        print("没有任务在跑，不用停。")
        return 0
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as e:
        print(f"停止失败：{e}")
        return 1
    print(f"已发送 SIGTERM 给 pid {pid}，等它自己退（别 kill -9）。")
    for _ in range(8):
        time.sleep(5)
        if 在跑() is None:
            print("已停止。")
            return 0
    print("信号已发，但进程还在收尾；过一会儿用「状态」看，别强杀。")
    return 0


def 动作_关浏览器(args):
    if not 要同意("关浏览器", args.同意, "要不要关掉云游戏浏览器？会正常退出，cookie 落盘。"):
        return 1
    n = 0
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ")
        except OSError:
            continue
        if TAG.encode() not in cmd or b"chrome" not in cmd:
            continue
        try:
            os.kill(int(d.name), signal.SIGTERM)
            n += 1
        except OSError:
            pass
    print(f"已给 {n} 个云游戏浏览器进程发 SIGTERM。" if n else "没找到云游戏浏览器。")
    return 0


def 动作_恢复登录态(args):
    conf, 缺 = 读配置()
    if "浏览器profile" in 缺 or "登录态备份" in 缺:
        print(f"配置缺：{'、'.join(缺)}")
        return 1
    if 在跑():
        print("有任务在跑，先停任务再恢复，避免覆盖正在用的 Cookie。")
        return 1
    if not 要同意("恢复登录态", args.同意, "要不要用备份恢复登录态？会覆盖 profile 里的 Cookies。"):
        return 1
    r = subprocess.run([sys.executable, str(HERE / "登录态.py"),
                        "--profile", conf["浏览器profile"], "--backup", conf["登录态备份"], "restore"],
                       cwd=REPO)
    return r.returncode


def 动作_跑(args):
    if 在跑():
        print("已经有任务在跑，先停掉或等它结束。")
        return 1
    if not 要同意("跑任务", args.同意, f"要不要跑「{args.任务}」？云游戏按时长计费。"):
        return 1
    import 任务表
    结果 = 任务表.定位(args.任务)
    if not 结果:
        print(f"任务表里没有「{args.任务}」。")
        return 1
    名, tid, 锁原因 = 结果
    if 锁原因:
        print(f"「{名}」跑不了：{锁原因}")
        return 1
    log = HERE / "日志" / f"{time.strftime('%m%d-%H%M')}-{tid}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("ab") as fh:
        p = subprocess.Popen([sys.executable, str(HERE / "跑任务.py"), str(args.任务), "--来源", "ai"],
                             cwd=REPO, stdout=fh, stderr=subprocess.STDOUT,
                             start_new_session=True)
    print(f"已开始「{名}」（pid {p.pid}）。日志：{log}")
    return 0


def 动作_清理(args):
    if 在跑():
        print("有任务在跑，先停掉再清理。")
        return 1
    if not 要同意("清理", args.同意, "要不要清理截图和日志？不删登录态。"):
        return 1
    return subprocess.run([sys.executable, str(HERE / "清理.py")], cwd=REPO).returncode


def main():
    ap = argparse.ArgumentParser(description="AI 的受控操作入口（要用户同意）")
    sub = ap.add_subparsers(dest="动作", required=True)
    sub.add_parser("状态", help="只读：在跑什么、上次结果、登录态")
    sub.add_parser("列表", help="看支持哪些动作")
    for 名, 说 in (("停任务", "停掉当前任务（SIGTERM）"),
                   ("关浏览器", "正常关掉云游戏浏览器")):
        p = sub.add_parser(名, help=说)
        p.add_argument("--同意", default="", help="用户原话")
    p = sub.add_parser("恢复登录态", help="用备份恢复 cookie")
    p.add_argument("--同意", default="", help="用户原话")
    p = sub.add_parser("跑", help="开始一个任务")
    p.add_argument("任务", help="序号或名字")
    p.add_argument("--同意", default="", help="用户原话")
    p = sub.add_parser("清理", help="清理截图/日志（不删登录态）")
    p.add_argument("--同意", default="", help="用户原话")
    args = ap.parse_args()
    if args.动作 == "列表":
        print(__doc__)
        return 0
    if args.动作 == "状态":
        return 动作_状态(args)
    return {"停任务": 动作_停任务, "关浏览器": 动作_关浏览器,
            "恢复登录态": 动作_恢复登录态, "跑": 动作_跑, "清理": 动作_清理}[args.动作](args)


if __name__ == "__main__":
    raise SystemExit(main())
