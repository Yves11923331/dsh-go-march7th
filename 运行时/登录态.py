#!/usr/bin/env python3
"""会话管理：登录态快照 / 恢复 / 检测。

为什么单独做：
    Chrome 的 cookie 是延迟写入的，异常终止（kill -9、崩溃）会丢掉最近的登录凭证。
    云游戏登录一次成本不低（要扫码），所以登录成功后立刻快照，掉了就恢复。

覆盖的关键文件（只备份 Cookies 没用，解密密钥在 Local State 里）：
    Cookies（Default/Network/Cookies 或 Default/Cookies，不同版本位置不同）
    Local State、Default/Preferences、Local Storage（注意没有空格）

每个条目给一串**候选路径**，存在哪个用哪个，缺了会警告——以前写死单一路径，
Chrome 换版本后静默少备份两项，备份看着「成功」其实不完整。
"""
import os
import shutil
import sqlite3
from pathlib import Path

LOGIN_COOKIE_NAMES = ("ltuid_v2", "ltoken", "ltoken_v2", "account_mid_v2", "cookie_token")

# (说明, 候选相对路径)——按顺序取第一个存在的
KEY_ITEMS = [
    ("Cookies", ["Default/Network/Cookies", "Default/Cookies"]),
    ("Local State", ["Local State"]),
    ("Preferences", ["Default/Preferences"]),
    ("Local Storage", ["Default/Local Storage", "Default/LocalStorage"]),
]


def _cookie_files(profile: Path):
    for rel in ("Default/Network/Cookies", "Default/Cookies"):
        p = profile / rel
        if p.exists():
            yield p


def login_state(profile):
    """三态：True 有凭证 / False 确实没有 / None 读不出来（别拿它当没登录）。"""
    profile = Path(profile)
    names = ",".join("?" * len(LOGIN_COOKIE_NAMES))
    dbs = list(_cookie_files(profile))
    if not dbs:
        return False           # 连 cookie 库都没有，就是没登录
    errored = False
    for db in dbs:
        try:
            con = sqlite3.connect(f"file:{db}?immutable=1", uri=True)
            try:
                n = con.execute(
                    f"select count(*) from cookies where name in ({names})", LOGIN_COOKIE_NAMES
                ).fetchone()[0]
            finally:
                con.close()
            if n:
                return True
        except Exception as e:  # 库被锁/损坏/权限——是「读不到」，不是「没有」
            print(f"警告：读不了 {db}（{e}），别据此判断登录态", flush=True)
            errored = True
    return None if errored else False


def has_login_cookie(profile) -> bool:
    """只有明确读到凭证才算 True；读不出来返回 False（调用方要更细就自己用 login_state）。"""
    return login_state(profile) is True


def snapshot(profile, dest) -> int:
    """把关键文件复制到 dest。返回复制的条目数。"""
    profile, dest = Path(profile), Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    count = 0
    for 名, 候选 in KEY_ITEMS:
        rel = next((r for r in 候选 if (profile / r).exists()), None)
        if rel is None:
            print(f"警告：profile 里找不到 {名}（试过 {', '.join(候选)}），这项没备份", flush=True)
            continue
        src = profile / rel
        dst = dest / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("LOCK", "LOG", "LOG.old"))
        else:
            shutil.copy2(src, dst)
        count += 1
    return count


def restore(profile, dest) -> int:
    """把 dest 的关键文件写回 profile。返回复制的条目数。"""
    profile, dest = Path(profile), Path(dest)
    if not dest.exists():
        return 0
    count = 0
    for 名, 候选 in KEY_ITEMS:
        rel = next((r for r in 候选 if (dest / r).exists()), None)
        if rel is None:
            print(f"警告：备份里没有 {名}，跳过", flush=True)
            continue
        src = dest / rel
        dst = profile / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
        count += 1
    return count


def describe(profile, backup) -> dict:
    return {
        "profile": str(profile),
        "backup_exists": Path(backup).exists(),
        "profile_logged_in": login_state(profile),
        "backup_logged_in": login_state(backup) if Path(backup).exists() else False,
    }


def _本机路径():
    """从 运行时/本机路径.yaml 取默认的 profile / 备份目录。"""
    conf = {}
    p = Path(__file__).resolve().parent / "本机路径.yaml"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and ":" in line:
                k, v = line.split(":", 1)
                conf[k.strip()] = v.split("#")[0].strip()
    return conf.get("浏览器profile", ""), conf.get("登录态备份", "")


if __name__ == "__main__":
    import argparse
    import json

    默认profile, 默认备份 = _本机路径()
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default=默认profile,
                    help="浏览器 profile 目录（默认取 本机路径.yaml）")
    ap.add_argument("--backup", default=默认备份,
                    help="登录态备份目录（默认取 本机路径.yaml）")
    ap.add_argument("action", choices=["status", "snapshot", "restore"])
    a = ap.parse_args()
    if not a.profile or not a.backup:
        ap.error("缺 --profile / --backup：先 cp 运行时/本机路径.example.yaml 运行时/本机路径.yaml 并改好")

    if a.action == "status":
        print(json.dumps(describe(a.profile, a.backup), ensure_ascii=False, indent=1))
    elif a.action == "snapshot":
        print(f"已备份 {snapshot(a.profile, a.backup)} 项到 {a.backup}")
    else:
        print(f"已恢复 {restore(a.profile, a.backup)} 项到 {a.profile}")
