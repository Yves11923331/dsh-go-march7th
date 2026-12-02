#!/usr/bin/env python3
"""报告：出一句话状态 + 最近几条关键日志 + 一张小截图。

设计目标：**让模型只做中转，不做思考**。
所以输出必须短、固定格式、直接可贴；截图单独一行给路径，模型用
`![](路径)` 引用即可，不需要模型读图（视觉 token 最贵）。

用法:
    python3 运行时/报告.py            # 出一份
    python3 运行时/报告.py --行数 8    # 控制日志条数
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LOG_DIR = HERE / "日志"
SHOT_DIR = ROOT / "探针" / "截图"

ANSI = re.compile(r"\x1b\[[0-9;]*m")
# 值得报告的日志特征（别把整个日志倒出来）
KEYS = ("ERROR", "WARNING", "当前界面", "切换到", "已领取", "暂无", "剩余时长",
        "排队", "进入云游戏", "开始「", "完成", "失败", "超时", "未识别")


def sh(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return ""


def 浏览器活着():
    """靠 CDP 端口探活，不认构建路径——换 chromium 版本也不会误判。"""
    for port in (9222, 9223):
        try:
            tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2))
            if any(t.get("type") == "page" for t in tabs):
                return True
        except Exception:
            continue
    return False


def 任务在跑():
    """用 跑任务.py 的文件锁判断，别靠命令行子串（会被任何提到文件名的命令误判）。"""
    import fcntl
    lock = HERE / ".运行锁"
    try:
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def procs():
    """跑任务 / 浏览器 是否在跑。"""
    out = sh(["ps", "-eo", "args"])
    return {
        "runner": 任务在跑(),
        "chrome": 浏览器活着(),
    }


def latest_log():
    if not LOG_DIR.is_dir():
        return None
    logs = sorted(LOG_DIR.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    return logs[0] if logs else None


def important_lines(path, n):
    if not path:
        return []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    lines = []
    for ln in raw.splitlines():
        clean = ANSI.sub("", ln).strip()
        if not clean or "onnxruntime" in clean or "Stacktrace" in clean or clean.startswith("#"):
            continue
        if any(k in clean for k in KEYS):
            lines.append(clean)
    return lines[-n:]


def cloud_minutes(path):
    if not path:
        return None
    try:
        m = re.findall(r"剩余时长：(\d+) 分钟", path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    return m[-1] if m else None


def shot(dest: Path):
    """抓一张图（按 video 矩形裁剪，约 40KB）。实现在 画面.py。"""
    try:
        sys.path.insert(0, str(HERE))
        import 画面 as scr
        data = scr.单帧(质量=55, 最宽=960)
        if data:
            dest.write_bytes(data)
            return True
        print(f"截图失败：抓不到画面（CDP 连上了但 video 没内容，或浏览器刚启动）")
    except Exception as e:
        print(f"截图失败：{type(e).__name__}: {e}")
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--行数", type=int, default=6)
    ap.add_argument("--不截图", action="store_true")
    args = ap.parse_args()

    p = procs()
    log = latest_log()
    mins = cloud_minutes(log)
    lines = important_lines(log, args.行数)
    if not lines and log:  # 没有关键字命中时，退化成看最后几行
        try:
            tail = [ANSI.sub("", x).strip() for x in
                    log.read_text(encoding="utf-8", errors="replace").splitlines()]
            lines = [x for x in tail if x][-3:]
        except OSError:
            pass

    if p["runner"]:
        state = "运行中"
    elif p["chrome"]:
        state = "浏览器开着（没跑任务）"
    else:
        state = "空闲"

    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    dest = SHOT_DIR / f"报告-{time.strftime('%m%d-%H%M')}.jpg"
    have_shot = False
    if not args.不截图:
        if not p["chrome"]:
            print("截图: （浏览器没开，跳过）")
        elif shot(dest):
            have_shot = True
        else:
            print("截图: 失败（CDP 连不上，或端口不是 9222/9223）")

    print(f"状态: {state}" + (f" · 云时长 {mins} 分钟" if mins else ""))
    if have_shot:
        print(f"截图: {dest}")
    if lines:
        stamp = time.strftime("%H:%M", time.localtime(log.stat().st_mtime)) if log else "?"
        print(f"日志（{stamp}）:")
        for ln in lines:
            print(" " + ln[:110])
    else:
        print("日志: 无新内容")

    # 顺手清理，别越积越大
    subprocess.run([os.sys.executable, str(HERE / "清理.py"), "--max-mb", "40"],
                   capture_output=True)


if __name__ == "__main__":
    main()
