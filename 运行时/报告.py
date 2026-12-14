#!/usr/bin/env python3
"""报告：一句话状态 + 最近几条关键日志 + 一张小截图。

设计目标：**让模型只做中转，不做思考**。输出短、固定格式、直接可贴；
截图单独一行给路径，模型用 `![](路径)` 引用，不需要读图（视觉 token 最贵）。

用法:
    python3 运行时/报告.py            # 出一份
    python3 运行时/报告.py --行数 8    # 控制日志条数
"""
import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from m7a import cdp, locks, logs, paths  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")
# 值得报告的日志特征（别把整个日志倒出来）
KEYS = ("ERROR", "WARNING", "当前界面", "切换到", "已领取", "暂无", "剩余时长",
        "排队", "进入云游戏", "开始「", "完成", "失败", "超时", "未识别", "重连")
# 只看日志尾部这么多字节：关键行总在最近，整份读会把几十 MB 拉进内存。
WINDOW = 512 * 1024

# 调试端口：默认 9222/9223；测试用 M7A_CDP_PORTS 指到空闲端口，避免读到真实运行中的浏览器。
def _ports() -> tuple[int, ...]:
    raw = os.environ.get("M7A_CDP_PORTS", "9222,9223")
    out = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            out.append(int(part))
    return tuple(out) or (9222, 9223)


def 浏览器活着() -> bool:
    """靠 CDP 端口探活，不认构建路径——换 chromium 版本也不会误判。"""
    return cdp.has_page(_ports())


def 任务在跑() -> bool:
    """flock 是唯一真相；别靠命令行子串（任何提到文件名的命令都会误判）。"""
    return locks.probe(paths.default().lock).running


def procs() -> dict[str, bool]:
    return {"runner": 任务在跑(), "chrome": 浏览器活着()}


def latest_log() -> Path | None:
    return logs.latest(paths.default().logs)


def important_lines(path: Path | None, n: int) -> list[str]:
    if path is None:
        return []
    try:
        with path.open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - WINDOW))
            raw = fh.read().decode("utf-8", "replace")
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        clean = ANSI.sub("", line).strip()
        if not clean or "onnxruntime" in clean or "Stacktrace" in clean or clean.startswith("#"):
            continue
        if any(k in clean for k in KEYS):
            out.append(clean)
    return out[-n:]


def cloud_minutes(path: Path | None) -> str | None:
    if path is None:
        return None
    tail = "\n".join(logs.tail(path, lines=2000, max_bytes=WINDOW, width=4000))
    found = re.findall(r"剩余时长：(\d+) 分钟", tail)
    return found[-1] if found else None


def shot(dest: Path) -> bool:
    """抓一张图（按 video 矩形裁剪，约 40KB）。"""
    sess = cdp.connect(_ports())
    if sess is None:
        return False
    try:
        data = sess.screenshot_jpeg(quality=55, max_width=960)
    finally:
        sess.close()
    if not data:
        print("截图失败：抓不到画面（CDP 连上了但 video 没内容，或浏览器刚启动）")
        return False
    dest.write_bytes(data)
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--行数", type=int, default=6)
    ap.add_argument("--不截图", action="store_true")
    args = ap.parse_args()

    P = paths.default()
    p = procs()
    log = latest_log()
    mins = cloud_minutes(log)
    lines = important_lines(log, args.行数)
    if not lines and log:  # 没有关键字命中时，退化成看最后几行
        lines = [ANSI.sub("", x).strip() for x in
                 logs.tail(log, lines=20, max_bytes=WINDOW, width=4000) if x.strip()][-3:]

    if p["runner"]:
        state = "运行中"
    elif p["chrome"]:
        state = "浏览器开着（没跑任务）"
    else:
        state = "空闲"

    P.probe_shots.mkdir(parents=True, exist_ok=True)
    dest = P.probe_shots / f"报告-{time.strftime('%m%d-%H%M')}.jpg"
    have_shot = False
    if args.不截图:
        pass
    elif not p["chrome"]:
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
        for line in lines:
            print(" " + line[:110])
    else:
        print("日志: 无新内容")

    # 顺手清理，别越积越大
    subprocess.run([sys.executable, str(P.runtime / "清理.py"), "--max-mb", "40"],
                   capture_output=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
