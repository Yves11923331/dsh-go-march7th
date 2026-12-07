#!/usr/bin/env python3
"""清理：把「会一直长」的东西按预设收口。截图、日志、浏览器缓存分开管。

为什么单独一个脚本：
  跑云游戏不会把视频写成文件，但会留下三类东西——
    1. 截图（一张 0.5~2.5MB，跑一次可能好几张）
    2. 日志（小，但会一直追加）
    3. 浏览器缓存（Cache / Code Cache / 证书吊销列表 / 组件包，几十 MB 起）
  这三类的地方不一样（本地目录 + 上游小助手的 userdata + 浏览器 profile），
  上限也不该一样，所以按「预设」管，不搞一个数字走天下。

**绝对不删**（删了要重新扫码）：profile 里的 Cookies、Local Storage、
Preferences、Local State、Network、IndexedDB、Session Storage。

用法:
    python3 运行时/清理.py                 # 预设「日常」：截图/日志，每目录 50MB
    python3 运行时/清理.py --预设 图片      # 只清截图，不动日志
    python3 运行时/清理.py --预设 彻底      # 再加浏览器缓存（要没在跑）
    python3 运行时/清理.py --预设 介入      # 只删写过结论的介入记录（上传过再清）
    python3 运行时/清理.py --看             # 只看现在占了多少，不删
    python3 运行时/清理.py --干跑           # 打印会删什么，不真删
    python3 运行时/清理.py --max-mb 30      # 改单目录上限
"""
import argparse
import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONF = Path(__file__).resolve().parent / "本机路径.yaml"
TAG = b"--march-7th-assistant-sr-cloud-game"

图片后缀 = {".png", ".jpg", ".jpeg", ".webp"}
日志后缀 = {".log", ".txt"}
记录目录 = ROOT / "私人" / "介入记录"

# 本地产物目录（丢了不影响复现）
本地目录 = [
    ROOT / "探针" / "截图",
    ROOT / "运行时" / "截图",
    ROOT / "运行时" / "日志",
]

# 浏览器 profile 里可以整目录删的缓存（Chrome 会自己重建）
缓存子目录 = [
    "Default/Cache",
    "Default/Code Cache",
    "Default/GPUCache",
    "Default/DawnCache",
    "Default/DawnGraphiteCache",
    "Default/DawnWebGPUCache",
    "Default/GrpcCache",
    "Default/Service Worker/CacheStorage",
    "Default/Service Worker/ScriptCache",
    "ShaderCache",
    "GrpcCache",
    "CertificateRevocation",
    "component_crx_cache",
    "extensions_crx_cache",
    "segmentation_platform",
    "Crashpad",
]
缓存文件 = ["chrome_debug.log"]

# 预设：(要清的目录后缀, 单目录上限 MB, 可清浏览器缓存, 说明)
预设 = {
    "日常": (图片后缀 | 日志后缀, 50, False, "截图 + 日志，每目录 50MB，跑任务前自动跑"),
    "图片": (图片后缀, 50, False, "只清截图（保留最新 1 张/目录）"),
    "彻底": (图片后缀 | 日志后缀, 10, True, "截图/日志收紧到 10MB + 浏览器缓存全清"),
}


def 本机路径():
    conf = {}
    if CONF.exists():
        for line in CONF.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and ":" in line:
                k, v = line.split(":", 1)
                conf[k.strip()] = v.split("#")[0].strip()
    return conf


def 显示路径(p: Path) -> str:
    """尽量短：先相对于仓库，其次相对于用户目录，再不行就原样。"""
    for base, 前缀 in ((ROOT, ""), (Path.home(), "~/")):
        try:
            return 前缀 + str(p.relative_to(base))
        except ValueError:
            continue
    return str(p)


def 目录体积(d: Path) -> int:
    total = 0
    if not d.is_dir():
        return 0
    for p in d.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total


def 浏览器在跑() -> list:
    hits = []
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return hits
    for pid in pids:
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes()
        except OSError:
            continue
        if TAG in cmd:
            hits.append(pid)
    return hits


def 清目录(d: Path, 后缀: set, limit: int, keep_min: int, dry: bool):
    """按体积上限删最旧的，只保底留最新的 keep_min 个。"""
    if not d.is_dir():
        return 0, 0
    files = []
    for p in d.rglob("*"):
        if p.is_file() and p.suffix.lower() in 后缀:
            try:
                st = p.stat()
                files.append((st.st_mtime, st.st_size, p))
            except OSError:
                pass
    if not files:
        return 0, 0
    files.sort()
    总 = sum(f[1] for f in files)
    size, n, freed = 总, 0, 0
    while size > limit and (len(files) - n) > max(keep_min, 1):
        _mtime, fsize, p = files[n]
        if dry:
            print(f"  [干跑] 删 {显示路径(p)}（{fsize / 1024 / 1024:.1f}MB）")
        else:
            try:
                p.unlink()
            except OSError as e:
                print(f"  删除失败 {p}: {e}")
                n += 1
                continue
        size -= fsize
        freed += fsize
        n += 1
    print(f"  {显示路径(d)}: {len(files)} 个 / {总 / 1024 / 1024:.1f}MB"
          f" → 删 {n} 个，省 {freed / 1024 / 1024:.1f}MB")
    return n, freed


def 清整个目录(d: Path, dry: bool):
    if not d.exists():
        return 0
    体积 = 目录体积(d) if d.is_dir() else d.stat().st_size
    if 体积 == 0:
        return 0
    if dry:
        print(f"  [干跑] 删整个 {显示路径(d)}（{体积 / 1024 / 1024:.1f}MB）")
        return 体积
    try:
        shutil.rmtree(d) if d.is_dir() else d.unlink()
    except OSError as e:
        print(f"  删除失败 {d}: {e}")
        return 0
    print(f"  {显示路径(d)}: 已删（{体积 / 1024 / 1024:.1f}MB）")
    return 体积


def 体积报告(profile: Path, 上游: Path):
    print("现在占多少：")
    rows = [(d, 目录体积(d)) for d in 本地目录]
    if 上游:
        rows.append((上游 / "userdata" / "logs", 目录体积(上游 / "userdata" / "logs")))
    for sub in 缓存子目录:
        rows.append((profile / sub, 目录体积(profile / sub)))
    for d, s in sorted(rows, key=lambda r: -r[1]):
        if s < 0.05 * 1024 * 1024:      # 小于 0.05MB 的噪音不显示
            continue
        print(f"  {s / 1024 / 1024:>7.1f}MB  {显示路径(d)}")
    print(f"  {目录体积(profile) / 1024 / 1024:>7.1f}MB  （profile 总计，含登录态）")


def 清介入记录(dry):
    """只删「写过结论」的记录：结论意味着已经处理/上传过，没处理的是证据。"""
    if not 记录目录.exists():
        print("  没有介入记录目录。")
        return 0
    删 = []
    for j in sorted(记录目录.glob("*.json")):
        try:
            data = json.loads(j.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not data.get("结论"):
            continue
        for f in (j, j.with_suffix(".jsonl"), j.with_suffix(".md"),
                  记录目录 / f"求助-{j.stem}.md"):
            if f.exists():
                删.append(f)
    总 = sum(f.stat().st_size for f in 删) / 1e6
    for f in 删:
        print(f"  {'会删' if dry else '删除'}：{f.name}")
        if not dry:
            try:
                f.unlink()
            except OSError:
                pass
    print(f"已清理 {len(删)} 个文件（{总:.1f}MB），只删写过结论的；没处理过的记录保留。")
    return len(删)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--预设", default="日常", choices=list(预设) + ["介入"])
    ap.add_argument("--max-mb", type=float, default=None, help="覆盖该预设的单目录上限(MB)")
    ap.add_argument("--keep-min", type=int, default=1, help="每目录至少留几个最新的（默认 1）")
    ap.add_argument("--干跑", "--dry-run", dest="dry", action="store_true")
    ap.add_argument("--看", "--report", dest="看", action="store_true", help="只报体积，不删")
    args = ap.parse_args()

    if args.预设 == "介入":
        print("== 清理（预设「介入」：只删已经写过结论的介入记录）==")
        清介入记录(args.dry)
        return 0

    后缀, 上限MB, 含缓存, 说明 = 预设[args.预设]
    if args.max_mb is not None:
        上限MB = args.max_mb
    limit = int(上限MB * 1024 * 1024)

    conf = 本机路径()
    profile = Path(conf.get("浏览器profile") or "/nonexistent")
    上游 = Path(conf["三月七目录"]) if conf.get("三月七目录") else None

    if args.看:
        体积报告(profile, 上游)
        return 0

    print(f"== 清理（预设「{args.预设}」：{说明}）==")
    freed = 0
    for d in 本地目录:
        freed += 清目录(d, 后缀, limit, args.keep_min, args.dry)[1]
    if 上游:
        for d in (上游 / "userdata" / "logs" / "screenshots",
                  上游 / "userdata" / "logs" / "runs"):
            freed += 清目录(d, 后缀, limit, args.keep_min, args.dry)[1]

    跳过缓存 = False
    if 含缓存:
        在跑 = 浏览器在跑()
        if 在跑:
            跳过缓存 = True
            print(f"  跳过浏览器缓存：浏览器正在跑（pid {', '.join(在跑)}），"
                  f"清缓存会把它弄崩，跑完再来。")
        else:
            for sub in 缓存子目录 + 缓存文件:
                freed += 清整个目录(profile / sub, args.dry)

    注 = ""
    if args.dry:
        注 = "（干跑，未真删）"
    elif freed <= 0:
        注 = "（浏览器在跑，缓存已跳过）" if 跳过缓存 else "（都没超过上限，没有可删的）"
    print(f"合计释放 {freed / 1024 / 1024:.1f}MB{注}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
