#!/usr/bin/env python3
"""操作：给 AI 用的「手脚」——每个会改变状态的动作都要用户明确同意。

允许的动作（固定白名单，不能传任意命令）：
  python3 运行时/操作.py 状态
  python3 运行时/操作.py 停任务    --同意 "我同意停掉这次"
  python3 运行时/操作.py 关浏览器  --同意 "好，关掉吧"
  python3 运行时/操作.py 恢复登录态 --同意 "同意恢复登录态"
  python3 运行时/操作.py 跑 日常    --同意 "同意跑日常"
  python3 运行时/操作.py 清理      --同意 "同意清理"

规则：
  - 没有 --同意 一律拒绝，并告诉 AI 该先问用户什么；原话写进 日志/操作.log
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
sys.path.insert(0, str(HERE))

from m7a import config, locks, paths, procs, tasks  # noqa: E402


def _p() -> paths.Paths:
    return paths.default()


def 在跑() -> bool:
    """以 flock 为准：锁文件里的 pid 可能被系统复用，不能当真相。"""
    return locks.probe(_p().lock).running


def 跑任务pid() -> int | None:
    return locks.probe(_p().lock).pid


def 记同意(动作: str, 原话: str) -> None:
    log = _p().logs / "操作.log"
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%F %T')} | {动作} | 用户明示同意：{原话.strip()}\n")
    except OSError:
        pass
    print(f"用户明示同意：{原话.strip()}")


def 要同意(动作: str, 原话: str, 问什么: str) -> bool:
    """没有用户原话就不让动手；返回 True 才能继续。"""
    if not 原话 or len(原话.strip()) < 4:
        print(f"没有用户原话，不能{动作}。")
        print(f"先问用户：{问什么}")
        return False
    记同意(动作, 原话)
    return True


def 动作_状态(_args) -> int:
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
            尾巴 = (f"；上次：{last['name']} 退出码 {last.get('code')}"
                    f"（{time.strftime('%m-%d %H:%M', time.localtime(last.get('at') or 0))}）")
        print(f"空闲{尾巴}")
    登录 = "有" if login.get("profile") is True else ("没有" if login.get("profile") is False else "读不出来")
    print(f"关注点：{s.get('attention') or '无'}；登录态：{登录}"
          f"；备份：{'有' if login.get('backup_exists') else '无'}")
    return 0


def 动作_停任务(args) -> int:
    if not 要同意("停任务", args.同意, "要不要停掉现在这次任务？会正常关浏览器、cookie 落盘。"):
        return 1
    pid = 跑任务pid()
    if not pid:
        print("没有任务在跑，不用停。" if not 在跑() else "有任务在跑，但读不出 pid；先看状态。")
        return 0 if not 在跑() else 1
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as e:
        print(f"停止失败：{e}")
        return 1
    print(f"已发送 SIGTERM 给 pid {pid}，等它自己退（别 kill -9）。")
    for _ in range(8):
        time.sleep(5)
        if not 在跑():
            print("已停止。")
            return 0
    print("信号已发，但进程还在收尾；过一会儿用「状态」看，别强杀。")
    return 0


def 动作_关浏览器(args) -> int:
    if not 要同意("关浏览器", args.同意, "要不要关掉云游戏浏览器？会正常退出，cookie 落盘。"):
        return 1
    n = 0
    for pid in procs.tagged_browser_pids():
        try:
            os.kill(pid, signal.SIGTERM)
            n += 1
        except OSError:
            pass
    print(f"已给 {n} 个云游戏浏览器进程发 SIGTERM。" if n else "没找到云游戏浏览器。")
    return 0


def 动作_恢复登录态(args) -> int:
    P = _p()
    try:
        cfg = config.load(paths=P)
    except config.ConfigError as e:
        print(str(e))
        return 1
    if 在跑():
        print("有任务在跑，先停任务再恢复，避免覆盖正在用的 Cookie。")
        return 1
    if not 要同意("恢复登录态", args.同意, "要不要用备份恢复登录态？会覆盖 profile 里的 Cookies。"):
        return 1
    r = subprocess.run([sys.executable, str(P.runtime / "登录态.py"),
                        "--profile", str(cfg.profile), "--backup", str(cfg.backup), "restore"],
                       cwd=P.repo)
    return r.returncode


def 动作_跑(args) -> int:
    P = _p()
    if 在跑():
        print("已经有任务在跑，先停掉或等它结束。")
        return 1
    task = tasks.resolve(args.任务)
    if task is None:
        建议 = tasks.near(args.任务)
        hint = f"你是不是想跑：{'、'.join(建议)}" if 建议 else ""
        print(f"任务表里没有「{args.任务}」。{hint}")
        return 1
    if task.lock:
        print(f"「{task.name}」跑不了：{task.lock}")
        return 1
    if not 要同意("跑任务", args.同意, f"要不要跑「{task.name}」？云游戏按时长计费。"):
        return 1
    log = P.logs / f"{time.strftime('%m%d-%H%M')}-{task.task_id}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("ab") as fh:
        p = subprocess.Popen(
            [sys.executable, str(P.runtime / "跑任务.py"), str(args.任务), "--来源", "ai"],
            cwd=P.repo, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
    print(f"已开始「{task.name}」（pid {p.pid}）。日志：{log}")
    return 0


def 动作_清理(args) -> int:
    P = _p()
    if 在跑():
        print("有任务在跑，先停掉再清理。")
        return 1
    if not 要同意("清理", args.同意, "要不要清理截图和日志？不删登录态。"):
        return 1
    return subprocess.run([sys.executable, str(P.runtime / "清理.py")], cwd=P.repo).returncode


def main() -> int:
    ap = argparse.ArgumentParser(description="AI 的受控操作入口（要用户同意）")
    sub = ap.add_subparsers(dest="动作", required=True)
    sub.add_parser("状态", help="只读：在跑什么、上次结果、登录态")
    sub.add_parser("列表", help="看支持哪些动作")
    for 名, 说明 in (("停任务", "停掉当前任务（SIGTERM）"),
                     ("关浏览器", "正常关掉云游戏浏览器")):
        p = sub.add_parser(名, help=说明)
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
