#!/usr/bin/env python3
"""选源：给每个下载源测一下速，最快的记下来，后面就都用它。

为什么要它：chromium / pip / 上游仓库都在境外，速度能从 0.2 MB/s 飘到 8 MB/s，
而且不同网络环境下「谁最快」不一样——写死某个镜像，换个网络就变成最慢的。

用法:
    python3 运行时/测速.py              # 只测，打印排行
    python3 运行时/测速.py --挑选        # 测完把最快的写进 运行时/.源.json
    python3 运行时/测速.py --快          # 每源只测 1MB（默认 3MB），更快出结果

测完的结果（--挑选 时）：
    运行时/.源.json   ← pip / chromium / m7a 用哪个源；安装.sh 和 体检.py 都读它

路径和配置只从 `m7a.paths` 取，`.源.json` 的读写走 `m7a.state`（原子写）。
"""
import argparse
import concurrent.futures
import platform
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from m7a import paths, state  # noqa: E402

P = paths.default()

候选 = {
    "chromium": [
        "https://storage.googleapis.com/chrome-for-testing-public",
        "https://registry.npmmirror.com/-/binary/chrome-for-testing",
        "https://cdn.npmmirror.com/binaries/chrome-for-testing",
    ],
    "pip": [
        "https://pypi.org/simple",
        "https://pypi.tuna.tsinghua.edu.cn/simple",
        "https://mirrors.aliyun.com/pypi/simple",
        "https://mirrors.ustc.edu.cn/pypi/simple",
    ],
    "apt": [
        "http://ports.ubuntu.com/ubuntu-ports",
        "https://mirrors.tuna.tsinghua.edu.cn/ubuntu-ports",
        "https://mirrors.aliyun.com/ubuntu-ports",
    ],
}


def 平台():
    m = platform.machine().lower()
    return "linux-arm64" if m in ("aarch64", "arm64") else "linux64"


def 清单版本():
    """从 依赖清单.yaml 里抠版本，抠不到用默认值（避免为了读 yaml 先装 ruamel）。

    `m7a` 目前没有 manifest 模块（清单是声明式的、只有 体检.py 用 ruamel 读），
    所以这里只按行取版本号，但文件位置走 `paths`，不再自己推仓库根。
    """
    p = P.repo / "依赖清单.yaml"
    try:
        t = p.read_text(encoding="utf-8")
    except OSError:
        return "159.0.8154.6", "159.0.8154.0"
    c = re.search(r"chromium:.*?version:\s*\"?([\d.]+)", t, re.S)
    d = re.search(r"chromedriver:.*?version:\s*\"?([\d.]+)", t, re.S)
    return (c.group(1) if c else "159.0.8154.6"), (d.group(1) if d else "159.0.8154.0")


def 探测地址(类别, 源):
    """每个源给一个真实存在的小目标——测的是「真下载」，不是 ping。"""
    plat = 平台()
    if 类别 == "chromium":
        v, _ = 清单版本()
        return f"{源}/{v}/{plat}/chrome-{plat}.zip"
    if 类别 == "pip":
        return f"{源}/ruamel-yaml/"
    if 类别 == "apt":
        return f"{源}/dists/noble/Release"
    raise ValueError(类别)


def 测速(url, 上限, 超时=5, 带范围=True):
    """量到上限字节就停（不整包下载），返回 MB/s；失败返回 0。

    有些服务器不认 Range（返回 416/400），这时去掉 Range 再试一次。
    """
    headers = {"User-Agent": "dsh-go-march7th-speedtest"}
    if 带范围:
        headers["Range"] = f"bytes=0-{上限 - 1}"
    t0 = time.monotonic()
    已 = 0
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers),
                                    timeout=超时) as r:
            while 已 < 上限:
                buf = r.read(min(65536, 上限 - 已))
                if not buf:
                    break
                已 += len(buf)
    except urllib.error.HTTPError as e:
        if 带范围 and e.code in (400, 416, 501):
            return 测速(url, 上限, 超时, 带范围=False)
        return 0.0, 已
    except (OSError, ValueError):
        return 0.0, 已
    dt = max(time.monotonic() - t0, 0.001)
    return 已 / 1048576 / dt, 已


def 测一类(类别, 源表, 上限, 超时):
    """并发测，别让一个慢源拖住整轮（顺序测 10 个源要一分钟）。"""
    def 一个(源):
        return 测速(探测地址(类别, 源), 上限, 超时) + (源,)

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(源表))) as ex:
        结果 = list(ex.map(一个, 源表))
    return sorted(((速度, 源, 已) for 速度, 已, 源 in 结果), reverse=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--挑选", action="store_true", help="把最快的写进 运行时/.源.json")
    ap.add_argument("--快", action="store_true", help="每源只测 256KB、超时 3 秒（十几秒出结果）")
    ap.add_argument("--类别", default="", choices=["", *候选])
    ap.add_argument("--超时", type=int, default=5)
    args = ap.parse_args()

    上限 = (256 * 1024) if args.快 else (2 * 1024 * 1024)
    超时 = 3 if args.快 else args.超时
    类别表 = {args.类别: 候选[args.类别]} if args.类别 else 候选
    # apt 只给建议，不写缓存（改系统源风险高，交给用户决定）
    选择 = {}
    for 类别, 源表 in 类别表.items():
        print(f"\n== {类别} ==", flush=True)
        排行 = 测一类(类别, 源表, 上限, 超时)
        for 速度, 源, 已 in 排行:
            状态 = f"{速度:5.2f} MB/s" if 速度 > 0 else "   失败/不可用"
            print(f"  {状态}  {源}   （实测 {已 // 1024}KB）")
        有效 = [r for r in 排行 if r[0] > 0]
        if 有效:
            if 类别 != "apt":
                选择[类别] = 有效[0][1]
            print(f"  → 最快：{有效[0][1]}" + ("（apt 只给建议，不自动改）" if 类别 == "apt" else ""))
        else:
            print("  → 全部失败，保持默认")

    if args.挑选 and 选择:
        旧 = state.read_object(P.source)
        旧.update(选择)
        旧["测速时间"] = time.strftime("%Y-%m-%d %H:%M")
        try:
            state.write_json(P.source, 旧, strict=True)
        except (OSError, TypeError, ValueError) as e:
            print(f"\n写不进 {P.source}：{e}", file=sys.stderr)
            return 1
        print(f"\n已写入 {P.source}（安装.sh / 体检.py 会优先用它）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
