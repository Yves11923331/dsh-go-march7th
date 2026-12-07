#!/usr/bin/env python3
"""面板：给手机 App 本地插件读的只读 JSON 快照。

为什么单独一个脚本：
  插件是 Node 写的，不该自己解析中文日志、cookie 库、目录体积；
  这些本仓库已经有实现（任务表 / 登录态 / 清理），这里只做一次汇总，
  输出一份稳定的 JSON。**不启动浏览器、不删文件、不改配置。**

数据只读；真正跑任务/清理/登录态动作仍走原来的脚本，插件直接调它们。

用法:
    python3 运行时/面板.py        # 全量 JSON（一行）
"""
import contextlib
import fcntl
import io
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

import 任务表 as 表  # noqa: E402

必需键 = ("chromium", "chromedriver", "浏览器profile", "登录态备份", "三月七目录")
LOCK = HERE / ".运行锁"
任务状态 = HERE / ".当前任务.json"
探针截图 = REPO / "探针" / "截图"


def 读配置():
    """只读本机路径.yaml；缺文件/缺键都不抛，交给调用方提示。"""
    p = HERE / "本机路径.yaml"
    conf = {}
    if p.exists():
        try:
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or ":" not in line:
                    continue
                k, v = line.split(":", 1)
                conf[k.strip()] = v.split("#")[0].strip()
        except OSError:
            pass
    缺 = []
    for k in 必需键:
        v = conf.get(k)
        if not v:
            缺.append(k)
            continue
        # 抄了 example 没改的情况：值非空但路径不存在。profile / 备份允许还没生成，
        # 这三个是硬依赖：浏览器、驱动、上游目录。
        if k in ("chromium", "chromedriver", "三月七目录") and not Path(v).exists():
            缺.append(f"{k}（路径不对）")
    return conf, 缺


def 体积MB(path, 截止=None):
    """目录体积（MB），给个截止时间免得大 profile 拖太久。"""
    path = Path(path)
    if not path.exists():
        return 0.0
    total = 0
    for root, dirs, files in os.walk(path):
        if 截止 and time.time() > 截止:
            break
        for name in files:
            try:
                total += os.stat(os.path.join(root, name)).st_size
            except OSError:
                continue
    return round(total / 1024 / 1024, 1)


def 读锁():
    """在不在跑只看 flock，不看文件里写着什么。

    为什么改：锁文件会留旧 pid、两个进程抢锁时还可能被清空，
    拿文件内容当真相就会误报「空闲」或「永远在跑」。
    抢得到锁 = 没人在跑；抢不到 = 真有人在跑（和 控制台.py 一个口径）。

    只以只读方式打开：这个脚本承诺不写任何东西，锁文件不存在就是没人在跑。
    """
    if not LOCK.exists():
        return {"running": False, "pid": None}
    try:
        fd = os.open(LOCK, os.O_RDONLY)
    except OSError:
        return {"running": False, "pid": None}
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return {"running": False, "pid": None}
    except OSError:
        pass
    finally:
        os.close(fd)
    return {"running": True, "pid": 锁里的pid()}


def 锁里的pid():
    """pid 只用来显示「谁在跑」，读不到就不显示——running 已经由 flock 定了。"""
    try:
        pid = int((HERE / ".运行锁").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        return None
    return pid if "跑任务.py" in cmd else None


def 最新日志():
    d = HERE / "日志"
    if not d.exists():
        return None
    logs = [p for p in d.glob("*.log") if p.name not in ("控制台.log",)]
    if not logs:
        return None
    try:
        return max(logs, key=lambda p: p.stat().st_mtime)
    except OSError:
        return None


def 读尾(log, 行数=60, 上限=256 * 1024):
    """只读日志尾部：几十 MB 的日志也不整份读进来。"""
    if log is None:
        return []
    try:
        with log.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 上限))
            data = fh.read()
    except OSError:
        return []
    行 = data.decode("utf-8", "replace").splitlines()
    if size > 上限 and 行:
        行 = 行[1:]                 # 第一行可能从中间截断
    return [ln.rstrip("\r")[:200] for ln in 行 if ln.strip()][-行数:]


def 关注点(尾行):
    """从日志尾巴判断用户需不需要动手（同意 / 扫码 / 失败 / 完成）。"""
    标记 = [
        ("需要你本人确认协议", "consent"),
        ("登录态失效：需要扫码", "login"),
        ("[没跑起来]", "failed"),
        ("结束：", "done"),
    ]
    for line in reversed(尾行):
        for 词, 值 in 标记:
            if 词 in line:
                return 值
    return ""


def 登录信息(conf):
    if not (conf.get("浏览器profile") and conf.get("登录态备份")):
        return {"profile": None, "backup": None, "backup_exists": False}
    try:
        import 登录态
        with contextlib.redirect_stdout(io.StringIO()):   # 它会把警告打到 stdout，别污染 JSON
            d = 登录态.describe(conf["浏览器profile"], conf["登录态备份"])
        return {
            "profile": d.get("profile_logged_in"),
            "backup": d.get("backup_logged_in"),
            "backup_exists": bool(d.get("backup_exists")),
        }
    except Exception as e:                                # 读不出来 ≠ 没登录
        return {"profile": None, "backup": None, "backup_exists": False, "error": str(e)[:120]}


def 存储信息(conf):
    截止 = time.time() + 2.0
    上游 = Path(conf["三月七目录"]) if conf.get("三月七目录") else None
    截图MB = 体积MB(探针截图, 截止)
    日志MB = 体积MB(HERE / "日志", 截止)
    if 上游:
        截图MB = round(截图MB + 体积MB(上游 / "userdata" / "logs" / "screenshots", 截止)
                       + 体积MB(上游 / "userdata" / "logs" / "runs", 截止), 1)
    profile = Path(conf["浏览器profile"]) if conf.get("浏览器profile") else None
    缓存MB = 0.0
    if profile:
        缓存MB = round(sum(体积MB(profile / sub, 截止) for sub in
                          ("Default/Cache", "Default/Code Cache", "GrShaderCache",
                           "Default/Service Worker", "Default/GPUCache")), 1)
    return {"shotsMB": 截图MB, "logsMB": 日志MB, "cacheMB": 缓存MB}


def 读任务状态():
    """跑任务.py 写的「谁在跑、跑的是哪个」。只补名字，不判定在不在跑。"""
    if not 任务状态.exists():
        return {}
    try:
        v = json.loads(任务状态.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


def 运行信息(锁, 状态):
    """在不在跑听 flock 的；pid / 名字只是补充，pid 对不上就不认名字。"""
    在跑 = 锁["running"]
    pid = 锁["pid"]
    # 锁里的 pid 读不出来时不拿状态文件的 pid 猜名字：那可能是上一次的。
    认 = 在跑 and bool(状态) and pid is not None and 状态.get("pid") == pid
    return {
        "running": 在跑,
        "pid": pid,
        "no": 状态.get("号") if 认 else None,
        "name": 状态.get("名") if 认 else None,
        "startedAt": 状态.get("开始") if 认 else None,
        "source": 状态.get("来源") if 认 else None,
    }


def 上次结果(状态):
    """最近一次真跑过的结果；启动失败（没拿到锁）不会写这个文件，所以不会误报。"""
    if not 状态.get("结束") or 状态.get("号") is None:
        return None
    return {"no": 状态.get("号"), "name": 状态.get("名"),
            "code": 状态.get("码"), "at": 状态.get("结束")}


def 快照():
    conf, 缺 = 读配置()
    log = 最新日志()
    尾 = 读尾(log)
    锁 = 读锁()
    状态 = 读任务状态()
    任务 = [{"no": t["号"], "name": t["名"], "id": t["id"], "desc": t["说明"],
             "time": t["耗时"], "lock": t["锁"]} for t in 表.任务]
    return {
        "ok": True,
        "repo": str(REPO),
        "config": {"ok": not 缺, "missing": 缺},
        "tasks": 任务,
        "run": 运行信息(锁, 状态),
        "last": 上次结果(状态),
        "log": {"name": log.name if log else "",
                "mtime": int(log.stat().st_mtime) if log else 0,
                "tail": 尾},
        "login": 登录信息(conf),
        "storage": 存储信息(conf),
        "attention": "running" if 锁["running"] else 关注点(尾),
        "now": int(time.time()),
    }


def main():
    try:
        print(json.dumps(快照(), ensure_ascii=False, separators=(",", ":")))
        return 0
    except Exception as e:
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"[:200]}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
