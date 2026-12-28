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

默认 profile / 备份目录从 `m7a.paths` + `m7a.config` 取，脚本自己不再解析 YAML。
"""
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from m7a import config, paths, state  # noqa: E402

LOGIN_COOKIE_NAMES = ("ltuid_v2", "ltoken", "ltoken_v2", "account_mid_v2", "cookie_token")
_CHROME_EPOCH_OFFSET = 11644473600          # 1601-01-01 → 1970-01-01 的秒数
SNAPSHOT_INFO = ".snapshot.json"

# (说明, 候选相对路径)——按顺序取第一个存在的
KEY_ITEMS = [
    ("Cookies", ["Default/Network/Cookies", "Default/Cookies"]),
    ("Local State", ["Local State"]),
    ("Preferences", ["Default/Preferences"]),
    ("Local Storage", ["Default/Local Storage", "Default/LocalStorage"]),
]


def _cookie_files(profile: Path):
    for rel in ("Default/Network/Cookies", "Default/Cookies"):
        p = Path(profile) / rel
        if p.exists():
            yield p


def _cookie_uri(db: Path) -> str:
    """cookie 库的 sqlite URI。

    用 `as_uri()` 而不是裸拼 `file:{路径}`：安卓上的 profile 常在
    `/root/手机存储/...` 这类带中文/空格的路径里，裸拼会把 URI 弄坏。
    `immutable=1` 保证只读、不加锁。
    """
    return Path(db).resolve().as_uri() + "?immutable=1"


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
            con = sqlite3.connect(_cookie_uri(db), uri=True)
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


def login_expires(profile) -> int:
    """登录 cookie 里最晚到期时间（Unix 秒）；没有/读不出来返回 0。

    只用于判断本地已知的到期时间；正常续期也会改变它，不能据此判断是否重新登录。
    """
    profile = Path(profile)
    paths_db = list(_cookie_files(profile))
    if not paths_db:
        return 0
    names = ",".join("?" * len(LOGIN_COOKIE_NAMES))
    expires = 0
    for db in paths_db:
        try:
            con = sqlite3.connect(_cookie_uri(db), uri=True)
            try:
                try:
                    rows = con.execute(
                        f"select expires_utc from cookies where name in ({names})",
                        LOGIN_COOKIE_NAMES).fetchall()
                except sqlite3.OperationalError:
                    rows = []          # 旧库/测试库没有 expires_utc 列，只是没有更细信息
            finally:
                con.close()
            for (e,) in rows:
                if e and int(e) > 0:
                    expires = max(expires, int(e) // 1_000_000 - _CHROME_EPOCH_OFFSET)
        except Exception as e:  # noqa: BLE001 —— 读不出来只是没有更细的信息
            print(f"警告：读不了 {db} 的登录 cookie（{e}）", flush=True)
    return expires


def _timestamp(value) -> int:
    return value if type(value) is int and value > 0 else 0


def 读验证(p=None) -> dict:
    d = state.read_object((p or paths.default()).login_verified)
    at = _timestamp(d.get("时间"))
    return {"at": at, "source": str(d.get("来源") or "")[:40] if at else ""}


def 标记待登录(*, p=None, now=None):
    """只在任务实际看到登录框时记录。重试、轮询大厅都不是新登录。"""
    store = state.JsonStore((p or paths.default()).login_verified)
    store.update(待登录=int(time.time() if now is None else now))


def 标记已验证(来源="", *, 最小间隔=0, now=None, p=None) -> int:
    """记下「刚刚页面确认登录了」。最小间隔用于轮询时少写盘。"""
    paths_ = p or paths.default()
    now = int(time.time() if now is None else now)
    store = state.JsonStore(paths_.login_verified)
    old = store.read()
    at = _timestamp(old.get("时间"))
    pending = _timestamp(old.get("待登录"))
    # 登录框 → 大厅只记一次。用登录框出现时刻划界，避免晚到的页面确认
    # 把用户刚做的快照算成上一次登录；普通大厅轮询只能刷新验证时间。
    confirmed = 0 < pending <= now and 来源 in ("console", "console-cli", "handoff", "qr")
    fresh = confirmed or 来源 == "qr"
    if not fresh and at and 0 <= now - at < max(0, int(最小间隔)):
        return at
    boundary = (pending if confirmed else now) if fresh else _timestamp(old.get("登录分界"))
    store.write({"时间": now, "来源": str(来源)[:40], "登录分界": boundary})
    return now


def has_login_cookie(profile) -> bool:
    """只有明确读到凭证才算 True；读不出来返回 False（调用方要更细就自己用 login_state）。"""
    return login_state(profile) is True


def snapshot(profile, dest) -> int:
    """把关键文件复制到 dest。返回复制的条目数。"""
    profile, dest = Path(profile), Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    count = 0
    copied_at = 0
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
            if 名 == "Cookies":
                copied_at = int(time.time())
        count += 1
    if copied_at and has_login_cookie(dest):
        # copy2 保留源文件修改时间，不能拿 mtime 当快照时间。
        state.write_json(dest / SNAPSHOT_INFO, {"at": copied_at}, strict=True)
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


def _snapshot_time(backup: Path) -> int:
    info = backup / SNAPSHOT_INFO
    if info.exists():
        return _timestamp(state.read_object(info).get("at"))
    # 旧版没有快照记录。仅当文件最后一次元数据变更都早于登录框时，
    # 才有证据说它是旧备份；不把这个时间当作准确的创建时间展示。
    try:
        return max((int(db.stat().st_ctime) for db in _cookie_files(backup)), default=0)
    except OSError:
        return 0


def describe(profile, backup, verified=None, *, p=None) -> dict:
    profile, backup = Path(profile), Path(backup)
    p_expires = login_expires(profile)
    b_expires = login_expires(backup) if backup.exists() else 0
    paths_ = p or paths.default()
    v = 读验证(paths_) if verified is None else verified
    if not isinstance(v, dict):
        v = {}
    boundary = _timestamp(state.read_object(paths_.login_verified).get("登录分界"))
    backup_at = _snapshot_time(backup)
    return {
        "profile": str(profile),
        "backup_exists": backup.exists(),
        "profile_logged_in": login_state(profile),
        "backup_logged_in": login_state(backup) if backup.exists() else False,
        "profile_login_expires": p_expires,
        "backup_login_expires": b_expires,
        "backup_before_login": 0 < backup_at < boundary <= time.time(),
        "verified_at": int(v.get("at") or 0),
        "verified_source": str(v.get("来源") or v.get("source") or "")[:40],
    }


def 默认位置(p: paths.Paths | None = None) -> tuple[str, str]:
    """从 运行时/本机路径.yaml 取默认的 profile / 备份目录；读不到就空串。"""
    cfg, _缺项, _警告 = config.load_optional(paths=p or paths.default())
    if cfg is None:
        return "", ""
    return str(cfg.profile), str(cfg.backup)


def main() -> int:
    import argparse

    默认profile, 默认备份 = 默认位置()
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default=默认profile,
                    help="浏览器 profile 目录（默认取 本机路径.yaml）")
    ap.add_argument("--backup", default=默认备份,
                    help="登录态备份目录（默认取 本机路径.yaml）")
    ap.add_argument("action", choices=["status", "snapshot", "restore"])
    a = ap.parse_args()
    if not a.profile or not a.backup:
        ap.error("缺 --profile / --backup：先 cp 运行时/本机路径.example.yaml 运行时/本机路径.yaml 并改好")

    if not Path(a.profile).is_dir():
        print(f"警告：profile 目录不存在：{a.profile}（先确认 本机路径.yaml）", flush=True)
    if a.action in ("status", "restore") and not Path(a.backup).exists():
        print(f"警告：备份目录不存在：{a.backup}（还没快照过，或路径不对）", flush=True)

    if a.action == "status":
        print(json.dumps(describe(a.profile, a.backup), ensure_ascii=False, indent=1))
    elif a.action == "snapshot":
        print(f"已备份 {snapshot(a.profile, a.backup)} 项到 {a.backup}")
    else:
        print(f"已恢复 {restore(a.profile, a.backup)} 项到 {a.profile}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
