#!/usr/bin/env python3
"""冷启动预热：页面加载前注入语言/画质配置，再打开云游戏；负责会话快照/恢复。

为什么要"加载前"：
    云游戏客户端在页面初始化时读取 localStorage。小助手是在页面加载完之后才写，
    客户端已经初始化完毕，所以语言/画质每次都被重置。用 CDP 的
    Page.addScriptToEvaluateOnNewDocument 可以在文档创建、客户端脚本执行之前写入。

为什么要"快照"：
    Chrome 的 cookie 是延迟写入的，kill -9 会丢掉登录凭证。登录成功后立刻快照，
    下次启动发现登录态没了就先从备份恢复，避免反复扫码。

用法:
    python3 运行时/预热.py --chromium <chrome> --driver <chromedriver> \
        --profile <dir> [--quality 0-3] [--hold] [--backup <dir>]
"""
import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import 登录态 as sess  # noqa: E402

URL = "https://sr.mihoyo.com/cloud/"
TAG = "--march-7th-assistant-sr-cloud-game"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BACKUP = ROOT / ".session-backup"

BASE_FLAGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--mute-audio",
    "--disable-extensions",
    "--disable-background-networking",
    "--disable-sync",
    "--no-first-run",
    "--js-flags=--max-old-space-size=256",
    "--lang=zh-CN",
    "--force-device-scale-factor=1.0",
    # 沿用小助手上游 module/game/cloud.py 的默认参数。上游那边的注释是
    # 「去除自动化痕迹，防止被人机验证」——照抄它只为和上游接管时行为一致。
    # 本项目**不保证**它有任何效果，也**不靠**它通过验证：遇到验证一律人工扫码/点图
    # （见 人工验证.md）。介意的话删掉这一行即可，其余逻辑不依赖它。
    "--disable-blink-features=AutomationControlled",
]

QUALITY_NAME = {"0": "超清", "1": "高清", "2": "标清", "3": "低清"}

_stop = {"flag": False}


def _on_signal(signum, _frame):
    _stop["flag"] = True


def _running_tagged():
    """命令行里带本项目 TAG 的 chrome 进程。"""
    hits = []
    try:
        pids = [p for p in __import__("os").listdir("/proc") if p.isdigit()]
    except OSError:
        return hits
    for pid in pids:
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
        except OSError:
            continue
        if TAG.encode() in cmd:
            hits.append(pid)
    return hits


def storage_init_script(quality: str) -> str:
    settings = {
        "kickoutMinMigratedFromUseConfig": True,
        "showGameMenuSettingGuideMigratedFromUseConfig": True,
        "showGameMenuSettingGuide": False,
        "gameLang": "zh-CN",
        "videoModeSmoothFirstToggleConfirmed": True,
        "videoMode": 0,
    }
    client = {
        "showGameMenuGuide": False,
        "volume": 1,
        "showGameStatBar": False,
        "gameStatBarType": "verbose",
        "speedLimitGearId": quality,
        "fabPosition": {"x": 0.0, "y": 0.35},
        "showMouseStatusGuide": False,
        "enableVolume": True,
    }
    return (
        "try{"
        f"localStorage.setItem('clgm_web_app_settings_hkrpg_cn',{json.dumps(json.dumps(settings))});"
        f"localStorage.setItem('clgm_web_app_client_store_config_hkrpg_cn',{json.dumps(json.dumps(client))});"
        "}catch(e){}"
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chromium", required=True)
    ap.add_argument("--driver", required=True)
    ap.add_argument("--profile", required=True)
    ap.add_argument("--quality", default="0", choices=list(QUALITY_NAME))
    ap.add_argument("--no-headless", action="store_true")
    ap.add_argument("--hold", action="store_true", help="保持浏览器运行，供后续接管")
    ap.add_argument("--shot", default="")
    ap.add_argument("--backup", default=str(DEFAULT_BACKUP))
    ap.add_argument("--no-restore", action="store_true", help="跳过登录态恢复")
    args = ap.parse_args()

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    from selenium import webdriver
    from selenium.webdriver.chromium.options import ChromiumOptions
    from selenium.webdriver.chromium.service import ChromiumService

    profile = os.path.abspath(args.profile)
    backup = os.path.abspath(args.backup)

    # 登录态：profile 里没有、备份里有，就先恢复（强杀/崩溃的兜底）
    # 注意三态：login_state 为 None 表示「读不出来」，这时**不要**拿旧备份覆盖较新的 profile
    当前 = sess.login_state(profile)
    if 当前 is None:
        print("警告：profile 的登录态读不出来（库被锁/损坏），本次不恢复，避免用旧备份盖坏可用登录态", flush=True)
    elif not args.no_restore and not 当前 and sess.login_state(backup) is True:
        n = sess.restore(profile, backup)
        print(f"登录态缺失，已从备份恢复 {n} 项", flush=True)

    已有 = _running_tagged()
    if 已有:
        print(f"[拒绝启动] 已经有浏览器在跑（pid {', '.join(已有)}）。"
              f"同时两个会抢同一个 profile，丢登录态。先把上一个关掉。", flush=True)
        return 2

    for f in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        p = os.path.join(profile, f)
        if os.path.lexists(p):
            try:
                os.remove(p)
            except OSError:
                pass

    opts = ChromiumOptions()
    opts.binary_location = args.chromium
    flags = list(BASE_FLAGS) + ["--window-size=1920,1080", TAG,
                                f"--user-data-dir={profile}",
                                "--remote-debugging-port=9222"]
    if not args.no_headless:
        flags.append("--headless=new")
    for f in flags:
        opts.add_argument(f)

    d = webdriver.Chrome(service=ChromiumService(executable_path=args.driver, log_path=os.devnull), options=opts)
    try:
        # 关键：在文档创建时、客户端脚本之前写入
        d.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument",
                          {"source": storage_init_script(args.quality)})
        d.get(URL)
        # 轮询等页面骨架出来（慢网/排队时固定 sleep 会踩空）
        就绪 = False
        for _ in range(40):            # 最多约 20 秒
            try:
                if d.execute_script(
                        "return !!(document.body && document.querySelector('#app'))"):
                    就绪 = True
                    break
            except Exception:
                pass
            time.sleep(0.5)
        if not 就绪:
            print("[预热失败] 页面 20 秒没加载出来（网络慢或站点异常）", flush=True)
            return 1
        time.sleep(1)

        ls = d.execute_script("""
          const pick = k => { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch(e) { return null; } };
          return {settings: pick('clgm_web_app_settings_hkrpg_cn'),
                  client: pick('clgm_web_app_client_store_config_hkrpg_cn'),
                  lang: navigator.language,
                  login: !!document.querySelector('#mihoyo-login-platform-iframe'),
                  lobby: !!Array.from(document.querySelectorAll('div,button,a')).find(e=>/进入游戏/.test((e.innerText||'').trim()) && e.getClientRects().length)};
        """)
        print(json.dumps(ls, ensure_ascii=False, indent=1), flush=True)
        if ls.get("settings") is None:
            print("[注入失败] localStorage 里没有注入的中文设置，语言会退回英文。", flush=True)
            return 3
        print(f"画质档位: {args.quality} ({QUALITY_NAME[args.quality]})", flush=True)

        # 已登录就立刻快照，防止后续异常终止丢凭证
        if ls.get("lobby") and sess.has_login_cookie(profile):
            n = sess.snapshot(profile, backup)
            print(f"登录态已快照 {n} 项 -> {backup}", flush=True)

        if args.shot:
            d.save_screenshot(args.shot)
            print(f"截图: {args.shot}", flush=True)

        if args.hold:
            print("HOLD 运行中（SIGTERM 优雅退出）", flush=True)
            while not _stop["flag"]:
                time.sleep(1)
    finally:
        # 优雅退出：quit() 会让 Chrome 把 cookie 落盘
        try:
            d.quit()
        except Exception:
            pass
        print("browser closed gracefully", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:  # 让上层能看出失败，别一律 0
        print(f"[预热失败] {e}", flush=True)
        raise SystemExit(1)
