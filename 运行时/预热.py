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

退出码：0 成功 / 1 启动或页面失败 / 2 已有浏览器（拒绝启动）/ 3 注入失败
"""
import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import 登录态 as sess  # noqa: E402
from m7a import paths, procs  # noqa: E402

URL = "https://sr.mihoyo.com/cloud/"
# 与小助手接管的契约：m7a 认命令行里这个 TAG，改了就接管不上（值在 m7a/procs.py）。
TAG = procs.BROWSER_TAG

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
    # （见 真机怎么验证.md）。介意的话删掉这一行即可，其余逻辑不依赖它。
    "--disable-blink-features=AutomationControlled",
]

QUALITY_NAME = {"0": "超清", "1": "高清", "2": "标清", "3": "低清"}

# 页面骨架是否出来：慢网/排队时固定 sleep 会踩空，轮询更稳。
PAGE_READY_JS = "return !!(document.body && document.querySelector('#app'))"

# 注入结果自检：键名是云游戏客户端的契约，改这里等于改注入（测试锁住）。
PAGE_STATE_JS = """
  const pick = k => { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch(e) { return null; } };
  return {settings: pick('clgm_web_app_settings_hkrpg_cn'),
          client: pick('clgm_web_app_client_store_config_hkrpg_cn'),
          lang: navigator.language,
          login: !!document.querySelector('#mihoyo-login-platform-iframe'),
          lobby: !!Array.from(document.querySelectorAll('div,button,a')).find(e=>/进入游戏/.test((e.innerText||'').trim()) && e.getClientRects().length)};
"""

_stop = {"flag": False}


def _on_signal(signum, _frame):
    _stop["flag"] = True


def 已有浏览器(proc_root="/proc"):
    """命令行里带本项目 TAG 的 chrome（同步一个 profile 会互相抢，丢登录态）。"""
    return [str(pid) for pid in procs.tagged_browser_pids(proc_root=proc_root)]


def storage_values(quality: str):
    """注入的两份 localStorage 值：(settings, client)。

    键名与 JSON 形状是云游戏客户端的契约：`gameLang` 必须是 "zh-CN"、
    `videoMode` 是整数、`speedLimitGearId` 是画质档位字符串（"0"~"3"）。
    """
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
    return settings, client


def storage_init_script(quality: str) -> str:
    """`Page.addScriptToEvaluateOnNewDocument` 的源码：文档创建前写 localStorage。"""
    settings, client = storage_values(quality)
    return (
        "try{"
        f"localStorage.setItem('clgm_web_app_settings_hkrpg_cn',{json.dumps(json.dumps(settings))});"
        f"localStorage.setItem('clgm_web_app_client_store_config_hkrpg_cn',{json.dumps(json.dumps(client))});"
        "}catch(e){}"
    )


def browser_flags(profile, *, no_headless=False):
    """完整启动参数：公共省内存参数 + 接管 TAG + profile/调试端口（+ headless）。"""
    flags = list(BASE_FLAGS) + ["--window-size=1920,1080", TAG,
                                f"--user-data-dir={profile}",
                                "--remote-debugging-port=9222"]
    if not no_headless:
        flags.append("--headless=new")
    return flags


def 需要恢复(当前, 备份, *, no_restore=False):
    """要不要拿备份盖 profile。三态：None = 读不出来，**绝不**覆盖较新的 profile。"""
    if no_restore:
        return False
    return 当前 is False and 备份 is True


def 等页面就绪(driver, *, 次数=40, 间隔=0.5, sleep=time.sleep):
    """轮询等页面骨架出来；最多 次数×间隔 秒。"""
    for _ in range(次数):
        try:
            if driver.execute_script(PAGE_READY_JS):
                return True
        except Exception:            # 页面还没导航完时 execute_script 会抛，属正常
            pass
        sleep(间隔)
    return False


def 读页面状态(driver):
    """读注入结果 + 是否在登录/大厅；读不到返回空 dict（调用方按失败处理）。"""
    try:
        value = driver.execute_script(PAGE_STATE_JS)
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def main():
    P = paths.default()
    ap = argparse.ArgumentParser(description="注入语言/画质、恢复登录态、打开云游戏")
    ap.add_argument("--chromium", required=True)
    ap.add_argument("--driver", required=True)
    ap.add_argument("--profile", required=True)
    ap.add_argument("--quality", default="0", choices=list(QUALITY_NAME))
    ap.add_argument("--no-headless", action="store_true")
    ap.add_argument("--hold", action="store_true", help="保持浏览器运行，供后续接管")
    ap.add_argument("--shot", default="")
    ap.add_argument("--backup", default=str(P.session_backup))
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
    备份 = None
    if 当前 is False and not args.no_restore:
        备份 = sess.login_state(backup)          # 只在真需要时读备份，少开一次 cookie 库
    if 当前 is None:
        print("警告：profile 的登录态读不出来（库被锁/损坏），本次不恢复，避免用旧备份盖坏可用登录态", flush=True)
    elif 需要恢复(当前, 备份, no_restore=args.no_restore):
        n = sess.restore(profile, backup)
        print(f"登录态缺失，已从备份恢复 {n} 项", flush=True)

    已有 = 已有浏览器()
    if 已有:
        print(f"[拒绝启动] 已经有浏览器在跑（pid {', '.join(已有)}）。"
              f"同时两个会抢同一个 profile，丢登录态。先把上一个关掉。", flush=True)
        return 2

    # 带 TAG 的浏览器已经挡掉了；这里防的是别的进程占着 9222，
    # 否则浏览器起来了但调试端口没绑上，小助手接管会连错/连不上。
    if not procs.port_free(9222):
        print("[拒绝启动] 9222 端口已被占用（可能是没带 TAG 的旧浏览器）。"
              "先把它正常关掉再预热。", flush=True)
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
    for f in browser_flags(profile, no_headless=args.no_headless):
        opts.add_argument(f)

    d = webdriver.Chrome(service=ChromiumService(executable_path=args.driver, log_path=os.devnull),
                         options=opts)
    try:
        # 关键：在文档创建时、客户端脚本之前写入
        d.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument",
                          {"source": storage_init_script(args.quality)})
        d.get(URL)
        if not 等页面就绪(d):
            print("[预热失败] 页面 20 秒没加载出来（网络慢或站点异常）", flush=True)
            return 1
        time.sleep(1)

        ls = 读页面状态(d)
        if not ls:
            # 页面脚本都执行不了，多半是页面没起来/被重定向；按页面失败处理（同旧行为：异常退出 1）。
            print("[预热失败] 读不到页面状态（脚本注入或页面脚本执行失败）", flush=True)
            return 1
        print(json.dumps(ls, ensure_ascii=False, indent=1), flush=True)
        if ls.get("settings") is None:
            print("[注入失败] localStorage 里没有注入的中文设置，语言会退回英文。", flush=True)
            return 3
        if ls.get("client") is None:
            # 语言没坏就能跑；画质丢了只是默认档，别为它整次失败。
            print("[注入告警] 画质/客户端设置没写进 localStorage，本次可能用默认画质。", flush=True)
        print(f"画质档位: {args.quality} ({QUALITY_NAME[args.quality]})", flush=True)

        # 已登录就立刻快照，防止后续异常终止丢凭证
        if ls.get("lobby") and sess.has_login_cookie(profile):
            n = sess.snapshot(profile, backup)
            print(f"登录态已快照 {n} 项 -> {backup}", flush=True)
            sess.标记已验证("lobby")

        if args.shot:
            d.save_screenshot(args.shot)
            print(f"截图: {args.shot}", flush=True)

        if args.hold:
            print("HOLD 运行中（SIGTERM 优雅退出）", flush=True)
            # 面板手动关闭 Chrome 后，别留下预热和 chromedriver 常驻。
            browser_pid = d.capabilities.get("goog:processID")
            while not _stop["flag"]:
                time.sleep(1)
                if isinstance(browser_pid, int) and procs.browser_gone(browser_pid):
                    break
    finally:
        # 优雅退出：quit() 会让 Chrome 把 cookie 落盘
        try:
            d.quit()
        except Exception as e:
            print(f"关浏览器失败（cookie 可能没落盘）：{e}", flush=True)
        else:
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
