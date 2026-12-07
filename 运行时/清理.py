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

路径与配置只从 `m7a.paths` / `m7a.config` 取；删除规则是纯函数（`plan_dir` /
`plan_records`），单测直接拿临时目录覆盖，不碰真实 profile。

用法:
    python3 运行时/清理.py                 # 预设「日常」：截图/日志，每目录 50MB
    python3 运行时/清理.py --预设 图片      # 只清截图，不动日志
    python3 运行时/清理.py --预设 彻底      # 再加浏览器缓存（要没在跑）
    python3 运行时/清理.py --预设 介入      # 只删生成过提交链接的介入记录
    python3 运行时/清理.py --看             # 只看现在占了多少，不删
    python3 运行时/清理.py --干跑           # 打印会删什么，不真删
    python3 运行时/清理.py --max-mb 30      # 改单目录上限
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from m7a import config, paths, procs  # noqa: E402

图片后缀 = frozenset({".png", ".jpg", ".jpeg", ".webp"})
日志后缀 = frozenset({".log", ".txt"})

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
    "日常": (图片后缀 | 日志后缀, 50, False, "截图 + 日志，跑任务前自动跑"),
    "图片": (图片后缀, 50, False, "只清截图（保留最新 1 张/目录）"),
    "彻底": (图片后缀 | 日志后缀, 10, True, "截图/日志收紧 + 浏览器缓存全清"),
}


def _paths(p: paths.Paths | None = None) -> paths.Paths:
    return p or paths.default()


def 本地目录(p: paths.Paths | None = None) -> list[Path]:
    """本地产物目录（丢了不影响复现）。"""
    P = _paths(p)
    return [P.probe_shots, P.shots, P.logs]


def 记录目录(p: paths.Paths | None = None) -> Path:
    return _paths(p).private / "介入记录"


def 显示路径(p: Path, root: Path | None = None) -> str:
    """尽量短：先相对于仓库，其次相对于用户目录，再不行就原样。"""
    p = Path(p)
    root = Path(root) if root is not None else _paths().repo
    for base, 前缀 in ((root, ""), (Path.home(), "~/")):
        try:
            return 前缀 + str(p.relative_to(base))
        except ValueError:
            continue
    return str(p)


def 目录体积(d: Path | None) -> int:
    if d is None or not Path(d).is_dir():
        return 0
    total = 0
    for p in Path(d).rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total


# ---------- 纯函数：算「该删哪些」，不写盘 ----------
def 候选文件(d: Path, suffix: frozenset[str] | set[str]) -> list[tuple[float, int, Path]]:
    """目录里匹配后缀的文件，按 (修改时间, 体积, 路径) 从旧到新排序。"""
    d = Path(d)
    if not d.is_dir():
        return []
    files: list[tuple[float, int, Path]] = []
    for p in d.rglob("*"):
        try:
            if not p.is_file() or p.suffix.lower() not in suffix:
                continue
            st = p.stat()
        except OSError:
            continue
        files.append((st.st_mtime, st.st_size, p))
    files.sort(key=lambda item: (item[0], item[1], str(item[2])))
    return files


def _plan_from(files: list[tuple[float, int, Path]], limit: int,
               keep_min: int) -> list[Path]:
    if not files:
        return []
    keep = max(int(keep_min), 1)
    size = sum(item[1] for item in files)
    plan: list[Path] = []
    for _mtime, fsize, p in files:
        if size <= limit or (len(files) - len(plan)) <= keep:
            break
        plan.append(p)
        size -= fsize
    return plan


def plan_dir(d: Path, suffix: frozenset[str] | set[str], limit: int,
             keep_min: int = 1) -> list[Path]:
    """按体积上限挑出要删的文件（最旧的先删），保留最新至少 `keep_min` 个。

    纯函数：只读 `stat`，不删除、不改名。`limit` 是字节数；和旧实现一致，
    上限给小了就是「删到只剩 keep_min 个」，不会把目录删空。
    """
    return _plan_from(候选文件(d, suffix), limit, keep_min)


def plan_records(d: Path) -> list[Path]:
    """介入记录里「生成过提交链接」的那些文件（.json/.jsonl/.md/求助-*.md）。

    纯函数：只读文件，不删除。没生成链接、没处理的记录是证据，不列进来。
    """
    d = Path(d)
    if not d.is_dir():
        return []
    plan: list[Path] = []
    for j in sorted(d.glob("*.json")):
        try:
            data = json.loads(j.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not data.get("已生成链接"):
            continue
        for f in (j, j.with_suffix(".jsonl"), j.with_suffix(".md"),
                  d / f"求助-{j.stem}.md"):
            if f.exists():
                plan.append(f)
    return list(dict.fromkeys(plan))     # 去重且保序


# ---------- 执行 ----------
def 清目录(d: Path, 后缀: frozenset[str] | set[str], limit: int, keep_min: int,
           dry: bool, root: Path | None = None) -> tuple[int, int]:
    """按体积上限删最旧的，只保底留最新的 keep_min 个。返回 (真删了几个, 省了多少字节)。"""
    d = Path(d)
    files = 候选文件(d, 后缀)
    if not files:
        return 0, 0
    总 = sum(item[1] for item in files)
    plan = _plan_from(files, limit, keep_min)
    sizes = {p: size for _mtime, size, p in files}
    删除数, freed = 0, 0
    for p in plan:
        fsize = sizes.get(p, 0)
        if dry:
            print(f"  [干跑] 删 {显示路径(p, root)}（{fsize / 1024 / 1024:.1f}MB）")
            删除数 += 1
            freed += fsize
            continue
        try:
            p.unlink()
        except OSError as e:
            print(f"  删除失败 {p}: {e}")
            continue
        删除数 += 1
        freed += fsize
    print(f"  {显示路径(d, root)}: {len(files)} 个 / {总 / 1024 / 1024:.1f}MB"
          f" → 删 {删除数} 个，省 {freed / 1024 / 1024:.1f}MB")
    return 删除数, freed


def 清整个目录(d: Path, dry: bool, root: Path | None = None) -> int:
    d = Path(d)
    if not d.exists():
        return 0
    try:
        体积 = 目录体积(d) if d.is_dir() else d.stat().st_size
    except OSError:
        return 0
    if 体积 == 0:
        return 0
    if dry:
        print(f"  [干跑] 删整个 {显示路径(d, root)}（{体积 / 1024 / 1024:.1f}MB）")
        return 体积
    try:
        if d.is_dir():
            shutil.rmtree(d)
        else:
            d.unlink()
    except OSError as e:
        print(f"  删除失败 {d}: {e}")
        return 0
    print(f"  {显示路径(d, root)}: 已删（{体积 / 1024 / 1024:.1f}MB）")
    return 体积


def 体积报告(profile: Path | None, 上游: Path | None, p: paths.Paths | None = None):
    P = _paths(p)
    print("现在占多少：")
    rows = [(d, 目录体积(d)) for d in 本地目录(P)]
    if 上游 is not None:
        rows.append((上游 / "userdata" / "logs", 目录体积(上游 / "userdata" / "logs")))
    if profile is not None:
        for sub in 缓存子目录:
            rows.append((profile / sub, 目录体积(profile / sub)))
    for d, s in sorted(rows, key=lambda r: -r[1]):
        if s < 0.05 * 1024 * 1024:      # 小于 0.05MB 的噪音不显示
            continue
        print(f"  {s / 1024 / 1024:>7.1f}MB  {显示路径(d, P.repo)}")
    if profile is None:
        print("  （还没配置 本机路径.yaml，profile / 上游的体积先不统计）")
    else:
        print(f"  {目录体积(profile) / 1024 / 1024:>7.1f}MB  （profile 总计，含登录态）")


def 清介入记录(dry: bool, p: paths.Paths | None = None) -> int:
    """只删「生成过提交链接」的记录：点过上传才可能不再需要；其余都是证据。"""
    P = _paths(p)
    d = 记录目录(P)
    if not d.is_dir():
        print("  没有介入记录目录。")
        return 0
    删 = plan_records(d)
    总 = 0.0
    for f in 删:
        print(f"  {'会删' if dry else '删除'}：{f.name}")
        try:
            size = f.stat().st_size
        except OSError:
            size = 0
        总 += size / 1e6
        if not dry:
            try:
                f.unlink()
            except OSError:
                pass
    print(f"已清理 {len(删)} 个文件（{总:.1f}MB），只删生成过提交链接的；其余保留。")
    return len(删)


def 上限(args, cfg: config.Config | None, 预设上限: float) -> float:
    """命令行 > 配置（只对「日常」档，见 空间不够.md）> 预设默认。"""
    if args.max_mb is not None:
        return args.max_mb
    if args.预设 == "日常" and cfg is not None:
        return cfg.shot_limit_mb
    return 预设上限


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--预设", default="日常", choices=list(预设) + ["介入"])
    ap.add_argument("--max-mb", type=float, default=None, help="覆盖该预设的单目录上限(MB)")
    ap.add_argument("--keep-min", type=int, default=1, help="每目录至少留几个最新的（默认 1）")
    ap.add_argument("--干跑", "--dry-run", dest="dry", action="store_true")
    ap.add_argument("--看", "--report", dest="看", action="store_true", help="只报体积，不删")
    args = ap.parse_args()

    P = paths.default()

    if args.预设 == "介入":
        print("== 清理（预设「介入」：只删生成过提交链接的介入记录）==")
        清介入记录(args.dry, P)
        return 0

    后缀, 预设上限, 含缓存, 说明 = 预设[args.预设]
    cfg, _缺项, _警告 = config.load_optional(paths=P)   # 缺配置也要能清本地产物
    limit = int(上限(args, cfg, 预设上限) * 1024 * 1024)
    profile = cfg.profile if cfg else None
    上游 = cfg.m7a_dir if cfg else None

    if args.看:
        体积报告(profile, 上游, P)
        return 0

    print(f"== 清理（预设「{args.预设}」：{说明}，每目录 {limit / 1024 / 1024:g}MB）==")
    freed = 0
    for d in 本地目录(P):
        freed += 清目录(d, 后缀, limit, args.keep_min, args.dry, P.repo)[1]
    if 上游 is not None:
        for d in (上游 / "userdata" / "logs" / "screenshots",
                  上游 / "userdata" / "logs" / "runs"):
            freed += 清目录(d, 后缀, limit, args.keep_min, args.dry, P.repo)[1]

    跳过缓存 = False
    if 含缓存 and profile is None:
        跳过缓存 = True
        print("  跳过浏览器缓存：还没配置 本机路径.yaml，不知道 profile 在哪。")
    elif 含缓存:
        在跑 = procs.tagged_browser_pids()
        if 在跑:
            跳过缓存 = True
            print(f"  跳过浏览器缓存：浏览器正在跑（pid {', '.join(map(str, 在跑))}），"
                  f"清缓存会把它弄崩，跑完再来。")
        else:
            for sub in 缓存子目录 + 缓存文件:
                freed += 清整个目录(profile / sub, args.dry, P.repo)

    注 = ""
    if args.dry:
        注 = "（干跑，未真删）"
    elif freed <= 0:
        注 = "（浏览器在跑，缓存已跳过）" if 跳过缓存 else "（都没超过上限，没有可删的）"
    print(f"合计释放 {freed / 1024 / 1024:.1f}MB{注}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
