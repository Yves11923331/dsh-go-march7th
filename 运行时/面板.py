#!/usr/bin/env python3
"""面板：给手机 App 本地插件读的只读 JSON 快照。

插件是 Node 写的，不该自己解析中文日志、cookie 库、目录体积；
这里把仓库状态汇总成一份稳定 JSON。**不启动浏览器、不删文件、不改配置。**

输出形状是插件契约（`lib/status.js` / `lib/view.js` 依赖），改字段等于破坏插件。
"""
import contextlib
import io
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from m7a import config as confmod  # noqa: E402
from m7a import locks, logs, paths, state, tasks, version  # noqa: E402


def _paths(p: paths.Paths | None = None) -> paths.Paths:
    return p or paths.default()


def 体积MB(path: Path | None, deadline: float | None = None) -> float:
    """目录体积（MB）；给截止时间，避免大 profile 拖住面板。"""
    if path is None or not path.exists():
        return 0.0
    total = 0
    for root, _dirs, files in os.walk(path):
        if deadline and time.time() > deadline:
            break
        for name in files:
            try:
                total += os.stat(os.path.join(root, name)).st_size
            except OSError:
                continue
    return round(total / 1024 / 1024, 1)


def 登录信息(cfg: confmod.Config | None, p: paths.Paths | None = None) -> dict:
    if cfg is None:
        return {"profile": None, "backup": None, "backup_exists": False}
    try:
        import 登录态
        with contextlib.redirect_stdout(io.StringIO()):   # 它会把警告打到 stdout，别污染 JSON
            d = 登录态.describe(cfg.profile, cfg.backup, p=p)
        return {
            "profile": d.get("profile_logged_in"),
            "backup": d.get("backup_logged_in"),
            "backup_exists": bool(d.get("backup_exists")),
            "profile_login_expires": d.get("profile_login_expires", 0),
            "backup_login_expires": d.get("backup_login_expires", 0),
            "backup_before_login": d.get("backup_before_login", False),
            "verified_at": d.get("verified_at", 0),
            "verified_source": d.get("verified_source", ""),
        }
    except Exception as e:                                # 读不出来 ≠ 没登录
        return {"profile": None, "backup": None, "backup_exists": False,
                "error": str(e)[:120]}


def 存储信息(cfg: confmod.Config | None, p: paths.Paths) -> dict:
    deadline = time.time() + 2.0
    shots = 体积MB(p.probe_shots, deadline)
    log_mb = 体积MB(p.logs, deadline)
    if cfg is not None:
        shots = round(shots
                      + 体积MB(cfg.m7a_dir / "userdata" / "logs" / "screenshots", deadline)
                      + 体积MB(cfg.m7a_dir / "userdata" / "logs" / "runs", deadline), 1)
    cache = 0.0
    if cfg is not None:
        cache = round(sum(体积MB(cfg.profile / sub, deadline) for sub in
                          ("Default/Cache", "Default/Code Cache", "GrShaderCache",
                           "Default/Service Worker", "Default/GPUCache")), 1)
    return {"shotsMB": shots, "logsMB": log_mb, "cacheMB": cache}


def 运行信息(probe: locks.Probe, task_state: dict) -> dict:
    """在不在跑听 flock 的；pid / 名字只是补充，pid 对不上就不认名字。"""
    known = probe.running and bool(task_state) and probe.pid is not None \
        and task_state.get("pid") == probe.pid
    return {
        "running": probe.running,
        "pid": probe.pid,
        "no": task_state.get("号") if known else None,
        "name": task_state.get("名") if known else None,
        "startedAt": task_state.get("开始") if known else None,
        "source": task_state.get("来源") if known else None,
    }


def 上次结果(task_state: dict) -> dict | None:
    """最近一次真跑过的结果；没拿到锁的启动失败不写这些字段，不会误报。"""
    if not task_state.get("结束") or task_state.get("号") is None:
        return None
    return {"no": task_state.get("号"), "name": task_state.get("名"),
            "code": task_state.get("码"), "at": task_state.get("结束")}


def 快照(p: paths.Paths | None = None) -> dict:
    paths_ = _paths(p)
    cfg, missing, warnings = confmod.load_optional(paths=paths_)
    log = logs.latest(paths_.logs)
    tail = logs.tail(log)
    probe = locks.probe(paths_.lock)
    task_state = state.read_object(paths_.task_state)
    last = 上次结果(task_state)
    login = 登录信息(cfg, paths_)
    attention = "running" if probe.running else logs.attention(tail)
    # 已登录后的“需要重新登录”是登录前的旧结果；新的页面确认要能盖住它。
    if attention == "login" and login.get("profile") is True:
        verified = int(login.get("verified_at") or 0)
        last_at = int(last.get("at") or 0) if last else 0
        if verified > last_at:
            attention = ""
    return {
        "ok": True,
        "repo": str(paths_.repo),
        # 版本从 package.json 读，面板和 npm 包永远指向同一版（排障第一条）。
        "version": version.describe(paths_.repo),
        "config": {"ok": not missing, "missing": missing, "warnings": warnings},
        "tasks": tasks.as_json(),
        "run": 运行信息(probe, task_state),
        "last": last,
        "log": {"name": log.name if log else "",
                "mtime": int(log.stat().st_mtime) if log else 0,
                "tail": tail},
        "login": login,
        "storage": 存储信息(cfg, paths_),
        "attention": attention,
        "now": int(time.time()),
    }


def main() -> int:
    try:
        print(json.dumps(快照(), ensure_ascii=False, separators=(",", ":")))
        return 0
    except Exception as e:                                # 面板坏了也要给插件一个 JSON
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"[:200]},
                         ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
