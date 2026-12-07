#!/usr/bin/env python3
"""环境预检：正式装之前，先看这台机器能不能跑 Chrome。

为什么要有：容器缺共享内存（/dev/shm 或 memfd_create）时，Chrome 不会说「我没法用共享内存」，
它会在子进程里 CHECK 失败、0.5 秒直接退出，报 `SIGTRAP` / `Trace/breakpoint trap`，
日志里没有 FATAL。不知道这个坑的人会去调 GPU 参数、换版本、装 strace，白花一两个小时。

用法:
    python3 运行时/环境预检.py        # 0 = 能跑，1 = 大概率跑不了
"""
import os
import pathlib
import tempfile


def 检查():
    """返回 [(项, 是否通过, 说明, 是否致命)]，致命项失败就基本别想跑 Chrome。"""
    结果 = []

    # 1. /dev/shm：Chrome 默认拿它当共享内存
    shm = pathlib.Path("/dev/shm")
    可写 = False
    if shm.is_dir():
        try:
            with tempfile.NamedTemporaryFile(dir="/dev/shm"):
                可写 = True
        except OSError:
            可写 = False
    结果.append(("/dev/shm 可写", 可写, "没有它，Chrome 要能退回 memfd 才行", False))

    # 2. memfd_create：/dev/shm 不可用时的替代路径（Android 上常被 SELinux/seccomp 挡）
    memfd = False
    说明 = ""
    try:
        fd = os.memfd_create("dsh-check")
        os.close(fd)
        memfd = True
    except Exception as e:
        说明 = f"（{type(e).__name__}: {e}）"
    # 单独一项不判致命：/dev/shm 能用时它被挡也照样跑，两条都不通才致命（见 main）。
    结果.append(("memfd_create 可用", memfd,
                 "和 /dev/shm 至少要有一样，两个都没有就必定 SIGTRAP" + 说明, False))

    # 3. /tmp：加了 --disable-dev-shm-usage 后 Chrome 用它
    临时 = False
    try:
        with tempfile.NamedTemporaryFile(dir="/tmp"):
            临时 = True
    except OSError:
        临时 = False
    结果.append(("/tmp 可写", 临时, "共享内存退回磁盘时用这里", True))

    # 4. /proc/self/exe：zygote re-exec 要用（只做提示，缺了也能跑某些模式）
    可读 = os.path.exists("/proc/self/exe") and os.access("/proc/self/exe", os.R_OK)
    结果.append(("/proc/self/exe 可读", 可读, "缺了会影响 zygote", False))

    # 5. /sys：仅提示。实测「能正常跑」的机器也可能被 SELinux 挡住，所以不判失败
    可读网卡 = True
    try:
        list(pathlib.Path("/sys/class/net").iterdir())
    except OSError:
        可读网卡 = False
    结果.append(("/sys/class/net 可读", 可读网卡, "只作提示：有些能跑的环境也被 SELinux 挡住", False))
    return 结果


def main():
    结果 = 检查()
    print("环境预检：")
    for 项, 通过, 说明, 致命 in 结果:
        print(f"  [{'OK  ' if 通过 else '注意'}] {项:<22} {说明}")

    共享内存 = any(通过 for 项, 通过, _, _ in 结果
                if 项.startswith(("/dev/shm", "memfd")))
    致命失败 = [项 for 项, 通过, _, 致命 in 结果 if 致命 and not 通过]

    print()
    if 致命失败:
        print(f"结论：这台机器跑不了现代 Chrome（{', '.join(致命失败)}）。")
        print("Chrome 会在子进程里 CHECK 失败、报 SIGTRAP 后就退，且不打 FATAL。")
        print("要么让容器挂上 /dev/shm（宿主侧 `mount -t tmpfs -o size=512m tmpfs /dev/shm`），")
        print("要么换个 SELinux 宽松的环境；换浏览器版本一般没用。")
        return 1
    if not 共享内存:
        print("结论：共享内存两条路都不通，Chrome 大概率起不来。")
        print("Chrome 会在子进程里 CHECK 失败、报 SIGTRAP 后就退，且不打 FATAL。")
        return 1
    print("结论：关键条件都在，可以继续装/跑。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
