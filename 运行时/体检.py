#!/usr/bin/env python3
"""依赖体检：按 依赖清单.yaml 逐项检测；加 --修复 就顺手把缺的装上。

两种用法：
    python3 运行时/体检.py            # 只看，不装（默认）
    python3 运行时/体检.py --修复      # 缺什么装什么，装完再体检一次

设计意图：清单描述「要什么」，检测由本脚本负责；加 --修复 时它顺便当安装器，
省掉「人/AI 看 hint → 手打命令 → 再跑一遍」的来回。装不上会明确说卡在哪一步。

用法:
    python3 运行时/体检.py [--json] [--修复] [--目录 <工具目录>]
"""
import argparse
import importlib.util
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from m7a import config as confmod  # noqa: E402
from m7a import paths as paths_mod  # noqa: E402
from m7a import state  # noqa: E402
from m7a import version as version_mod  # noqa: E402

P = paths_mod.default()
HOME = Path.home()
TOOLS = HOME / "tools"
M7A = HOME / "March7thAssistant"
NPMMIRROR = "https://registry.npmmirror.com/-/binary/chrome-for-testing"

MODULE_ALIASES = {
    "opencv-python": "cv2",
    "Pillow": "PIL",
    "requests[socks]": "requests",
    "python-socks[asyncio]": "python_socks",
    "PySocks": "socks",
    "matrix-nio": "nio",
    "websocket-client": "websocket",
    "ruamel.yaml": "ruamel.yaml",
    "PyPAC": "pypac",
}

# 这些是「装错地方就会坏」的路径，修复时用
profile默认 = M7A / "userdata" / "browser" / "Chrome"


def manifest_path():
    """清单改过中文名，两个都认。"""
    for name in ("依赖清单.yaml", "manifest.yaml"):
        p = P.repo / name
        if p.exists():
            return p
    return P.repo / "依赖清单.yaml"


def load_manifest():
    try:
        from ruamel.yaml import YAML
    except ImportError:
        print("缺少 ruamel.yaml，无法读取清单。先装它：\n"
              f"  {sys.executable} -m pip install ruamel.yaml", file=sys.stderr)
        raise SystemExit(2)
    yaml = YAML(typ="safe")
    with open(manifest_path(), encoding="utf-8") as f:
        return yaml.load(f)


def detect_platform_key():
    machine = platform.machine().lower()
    system = platform.system().lower()
    if system == "linux":
        return "linux-arm64" if machine in ("aarch64", "arm64") else "linux64"
    if system == "darwin":
        return "mac-arm64" if machine in ("arm64",) else "mac-x64"
    return "win64" if machine in ("amd64", "x86_64") else "win32"


def check_python(min_version):
    want = tuple(int(x) for x in min_version.split("."))
    return sys.version_info[:2] >= want, ".".join(map(str, sys.version_info[:3]))


def check_pip(specs):
    missing = []
    for spec in specs:
        name = spec.split("==")[0].split("[")[0]
        mod = MODULE_ALIASES.get(spec, MODULE_ALIASES.get(name, name.replace("-", "_")))
        try:
            ok = importlib.util.find_spec(mod) is not None
        except (ImportError, ValueError):
            ok = False
        if not ok:
            missing.append(spec)
    return (not missing), f"缺失 {len(missing)} 个" if missing else "全部就绪", missing


def run(cmd, **kw):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=kw.pop("timeout", 20), **kw)
        return p.returncode == 0, (p.stdout or p.stderr or "").strip().splitlines()[:1]
    except (OSError, subprocess.TimeoutExpired):
        return False, []


def check_binary(path, version_hint):
    if not path or not os.path.exists(path):
        return False, "文件不存在"
    ok, out = run([path, "--version"])
    text = out[0] if out else ""
    return ok and (not version_hint or version_hint in text), text or "无法执行"


def 读本机配置():
    """从 运行时/本机路径.yaml 读 profile / 浏览器 / 上游（解析在 m7a.config）。

    返回 `(config 或 None, 缺项, 警告)`；缺文件不抛异常，交给--修复 决定是否生成。
    """
    return confmod.load_optional(paths=P)


def 写本机路径(工具目录: Path, 上游: Path):
    """没有 本机路径.yaml 就按默认位置生成一份（--修复 时）。"""
    exe = "chrome-linux-arm64/chrome" if detect_platform_key() == "linux-arm64" else \
          ("chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
           if detect_platform_key().startswith("mac") else "chrome-linux64/chrome")
    drv = {"linux-arm64": "chromedriver-linux-arm64/chromedriver",
           "linux64": "chromedriver-linux64/chromedriver",
           "mac-arm64": "chromedriver-mac-arm64/chromedriver"}.get(
               detect_platform_key(), "chromedriver-linux64/chromedriver")
    内容 = f"""# 由 体检.py --修复 自动生成；路径不对就手改，改完再跑一次体检
chromium: {工具目录 / exe}
chromedriver: {工具目录 / drv}
浏览器profile: {上游}/userdata/browser/Chrome
登录态备份: {P.session_backup}
三月七目录: {上游}

截图上限MB: 50
"""
    p = P.config
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(内容, encoding="utf-8")
    print(f"[修复] 已生成 {p.name}（按默认位置）")
    return p


def 缓存源() -> dict:
    """读 测速.py --挑选 写下的 运行时/.源.json（没有就空）。"""
    return state.read_object(P.source)


def 选源地址(info_url: str, plat: str, cn: bool) -> str:
    """优先级：环境变量 > 测速缓存 > --cn 镜像 > 清单默认。"""
    缓存 = 缓存源().get("chromium")
    if 缓存:
        版本目录 = info_url.split("chrome-for-testing-public/", 1)[-1]
        if 版本目录 != info_url:
            return f"{缓存}/{版本目录}"
    return 镜像化(info_url, cn)


def 镜像化(url: str, cn: bool) -> str:
    """--cn：把 Google 的 chrome-for-testing 地址换成 npmmirror（国内快很多）。

    npmmirror 的目录结构和官方一致，只换前缀，文件名和版本都不动。
    """
    if not cn:
        return url
    tail = url.split("chrome-for-testing-public/", 1)
    if len(tail) == 2:
        return f"{NPMMIRROR}/{tail[1]}"
    return url


def 下载(url, dest: Path):
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"[修复] 下载 {dest.name} …", flush=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    import time as _time
    开始 = _time.time()
    try:
        with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
            总 = int(r.headers.get("Content-Length") or 0)
            已 = 0
            while True:
                buf = r.read(1 << 20)
                if not buf:
                    break
                f.write(buf)
                已 += len(buf)
                if 总 and 已 % (16 << 20) < (1 << 20):
                    现在 = _time.time()
                    速率 = (已 / 1048576) / max(现在 - 开始, 0.001)
                    print(f"  {已 / 1048576:.0f}/{总 / 1048576:.0f}MB  {速率:.1f}MB/s", flush=True)
        tmp.rename(dest)
    except BaseException:
        try:
            tmp.unlink()          # 下了一半就失败：别把 .part 留给下一次误判
        except OSError:
            pass
        raise
    print(f"[修复] 下载完成 {dest}（{dest.stat().st_size / 1048576:.0f}MB）")


def 解压(zip_path: Path, 到: Path):
    到.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(到)
    print(f"[修复] 解压到 {到}")


def 装系统库(包名):
    if not 包名:
        return False
    print(f"[修复] 安装系统库：{', '.join(包名)}", flush=True)
    ok, _ = run(["apt-get", "update"], timeout=600)
    ok, out = run(["apt-get", "install", "-y", "--no-install-recommends", *包名], timeout=1200)
    print(f"[修复] apt-get install {'完成' if ok else '失败：' + (out[0] if out else '')}")
    return ok


def 装pip(specs):
    if not specs:
        return False
    print(f"[修复] pip install {' '.join(specs)}", flush=True)
    ok, out = run([sys.executable, "-m", "pip", "install", *specs], timeout=3600)
    print(f"[修复] pip {'完成' if ok else '失败：' + (out[0] if out else '')}")
    return ok


def 克隆上游(repo, 到: Path):
    if (到 / "main.py").exists():
        return True
    print(f"[修复] git clone {repo} -> {到}", flush=True)
    到.parent.mkdir(parents=True, exist_ok=True)
    ok, out = run(["git", "clone", "--depth", "1", repo, str(到)], timeout=3600)
    print(f"[修复] clone {'完成' if ok else '失败：' + (out[0] if out else '')}")
    return ok


def 同步到配置位置(装到: Path, 配置路径: str):
    """--修复 按清单装到 TOOLS；本机路径.yaml 可能指向别处，顺手复制过去。

    以前只装 TOOLS，配置指向旧目录时会出现「修复完还是缺」的假象。
    """
    if not 配置路径:
        return
    try:
        dest = Path(配置路径).expanduser()
        if not 装到.exists():
            return
        if dest.exists() and dest.resolve() == 装到.resolve():
            return
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(装到, dest)
        os.chmod(dest, 0o755)
        print(f"[修复] 复制到配置位置 {dest}")
    except OSError as e:
        print(f"[修复] 复制到配置位置失败：{type(e).__name__}: {e}")


def 改后端(上游: Path):
    """把 control_backend 改成 cloud，没有配置就先从 example 复制。"""
    cfg = 上游 / "userdata" / "config.yaml"
    if not cfg.exists():
        ex = 上游 / "assets" / "config" / "config.example.yaml"
        if ex.exists():
            cfg.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ex, cfg)
            print(f"[修复] 已从 example 生成 {cfg}")
    if not cfg.exists():
        print("[修复] 找不到 config.yaml，跳过后端设置")
        return False
    行 = cfg.read_text(encoding="utf-8").splitlines()
    改过 = []
    for i, l in enumerate(行):
        if l.startswith("control_backend:"):
            行[i] = "control_backend: cloud"
            改过.append("control_backend")
        elif l.startswith("cloud_game_enable:"):
            行[i] = "cloud_game_enable: true"
            改过.append("cloud_game_enable")
    cfg.write_text("\n".join(行) + "\n", encoding="utf-8")
    print(f"[修复] 已设置 {', '.join(改过) or '（没找到字段，请手改）'}")
    return bool(改过)


def check_backend(upstream_dir):
    """读小助手配置，确认是云游戏后端（不是 local / adb）。"""
    code = ("import sys; sys.path.insert(0, '.')\n"
            "from module.config.platform import get_control_backend\n"
            "print(get_control_backend())")
    try:
        p = subprocess.run([sys.executable, "-c", code], cwd=upstream_dir,
                           capture_output=True, text=True, timeout=60)
        v = (p.stdout or "").strip().splitlines()
        return (v[-1] if v else "?"), (v[-1] if v else (p.stderr or "读不到")[:80])
    except (OSError, subprocess.TimeoutExpired) as e:
        return "?", f"读不到（{e}）"


def 小助手版本(小助手目录):
    """版本对照：当前 git 版本 vs 运行时/小助手版本.yaml 里「验证过的那版」。

    只提示、不算失败——小助手更新不等于坏，只说明任务 id、配置键这些假设要重新核对。
    """
    try:
        r = subprocess.run(["git", "-C", str(小助手目录), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=10)
        sha = (r.stdout or "").strip()
    except (OSError, subprocess.TimeoutExpired):
        sha = ""
    if not sha:
        return "读不到 git 版本（可能不是 git 安装）", ""
    基线 = ""
    版本文件 = P.runtime / "小助手版本.yaml"
    try:
        text = 版本文件.read_text(encoding="utf-8")
    except OSError:
        text = ""
    if text:                              # 基线读不到只影响提示，不算检查失败
        try:
            from ruamel.yaml import YAML
            基线 = (YAML(typ="safe").load(text) or {}).get("commit", "")
        except Exception:                 # noqa: BLE001 —— 含 ruamel 未装/文件格式坏
            基线 = ""
    基线 = str(基线 or "").strip()
    if not 基线:
        return f"{sha}（未记录基线）", "确认这版能跑后，把 commit 写进 运行时/小助手版本.yaml"
    if sha == 基线:
        return f"{sha}（与基线一致）", ""
    return (f"{sha}（基线 {基线}，小助手版本变了）",
            "小助手版本变了：跑一次「界面自检」，再核对 m7a/tasks.py 的 id 与 预热 的注入参数")


def 检查(args, m):
    """跑一遍所有检查，返回 rows（不改任何东西）。"""
    plat = detect_platform_key()
    rows = []

    ok, ver = check_python(m["python"]["min"])
    rows.append({"id": "python", "ok": ok, "detail": ver,
                 "hint": "" if ok else f"需要 >= {m['python']['min']}"})

    ok, detail, missing = check_pip(m["packages"]["pip"])
    rows.append({"id": "pip packages", "ok": ok, "detail": detail, "missing": missing,
                 "hint": "" if ok else "pip install " + " ".join(missing)})

    版本 = str(m["browser"]["chromium"].get("version", ""))
    主版本 = 版本.split(".")[0] + "." if 版本 else ""

    b = m["browser"]["chromium"]["platforms"].get(plat)
    rows.append({"id": f"chromium({plat})", "ok": bool(b),
                 "detail": "清单有对应平台" if b else "清单缺少该平台",
                 "hint": "" if b else "在 依赖清单.yaml 补该平台地址"})
    if b:
        ok, detail = check_binary(args.chromium, 主版本)
        rows.append({"id": "chromium binary", "ok": ok, "detail": detail,
                     "hint": "" if ok else "按清单下载 chromium"})

    d = m["browser"]["chromedriver"]["platforms"].get(plat)
    if d:
        ok, detail = check_binary(args.driver, 主版本)
        rows.append({"id": "chromedriver binary", "ok": ok, "detail": detail,
                     "hint": "" if ok else "按清单下载 chromedriver"})

    libs = (m.get("system_libs") or {})
    if libs and plat.startswith("linux") and libs.get("check"):
        缺库 = []
        for lib in libs.get("libs") or []:
            # 库名来自清单，仍然 quote 一次：拼进 sh -c 的字符串不能有注入面。
            if run(["sh", "-c", libs["check"].format(lib=shlex.quote(str(lib)))])[0] is False:
                缺库.append(lib)
        rows.append({"id": "系统库", "ok": not 缺库,
                     "detail": "齐全" if not 缺库 else "缺 " + ", ".join(缺库),
                     "hint": "" if not 缺库 else "按发行版装：" + ", ".join(
                         libs.get(plat.split("-")[0] + "-debian", {}).get("packages") or [])})

    ok = os.path.exists(os.path.join(args.upstream_dir, "main.py"))
    rows.append({"id": "March7thAssistant", "ok": ok, "detail": args.upstream_dir,
                 "hint": "" if ok else "按清单 clone 上游仓库"})
    if ok:
        详情, 提示 = 小助手版本(args.upstream_dir)
        rows.append({"id": "三月七小助手版本", "ok": True, "detail": 详情, "hint": 提示})

    # 上游目录不存在时还去它里面跑 python 只会白等；直接给「目录不存在」。
    if ok:
        后端, 后端详情 = check_backend(args.upstream_dir)
    else:
        后端, 后端详情 = "?", "目录不存在（先 clone 上游）"
    rows.append({"id": "m7a 后端", "ok": 后端 == "cloud", "detail": 后端详情,
                 "hint": "" if 后端 == "cloud" else "把 config.yaml 的 control_backend 改成 cloud"})
    return rows, plat


def 修复(args, m, plat, rows):
    """按缺失项逐个补；每步单独判成功，不中断后面的步骤。"""
    for r in rows:
        if r["ok"]:
            continue
        rid = r["id"]
        if rid == "pip packages":
            装pip(r.get("missing") or [])
        elif rid == "系统库":
            包名 = (m.get("system_libs", {}).get(plat.split("-")[0] + "-debian", {})
                    .get("packages") or [])
            装系统库(包名)
        elif rid.startswith("chromium("):
            continue      # 平台缺失只能改清单
        elif rid == "chromium binary":
            info = m["browser"]["chromium"]["platforms"][plat]
            z = TOOLS / f"chrome-{plat}.zip"
            url = os.environ.get("CHROMIUM_URL") or 选源地址(info["url"], plat, args.cn)
            try:
                下载(url, z)
                解压(z, TOOLS)
                run(["chmod", "+x", str(TOOLS / info["exe"])])
                同步到配置位置(TOOLS / info["exe"], args.chromium)
            except Exception as e:
                print(f"[修复] chromium 下载失败：{type(e).__name__}: {e}")
        elif rid == "chromedriver binary":
            info = m["browser"]["chromedriver"]["platforms"][plat]
            z = TOOLS / f"chromedriver-{plat}.zip"
            url = os.environ.get("CHROMEDRIVER_URL") or 镜像化(info["url"], args.cn)
            try:
                下载(url, z)
                解压(z, TOOLS)
                run(["chmod", "+x", str(TOOLS / info["exe"])])
                同步到配置位置(TOOLS / info["exe"], args.chromedriver)
            except Exception as e:
                print(f"[修复] chromedriver 下载失败：{type(e).__name__}: {e}")
        elif rid == "March7thAssistant":
            up = m.get("upstream", {})
            克隆上游(os.environ.get("M7A_REPO") or up.get("repo"), Path(args.upstream_dir))
        elif rid == "m7a 后端":
            改后端(Path(args.upstream_dir))


def main():
    # 先看配置：没有就先按默认位置生成（只在 --修复 时写文件）
    cfg, _缺项, _警告 = 读本机配置()
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--修复", "--fix", dest="修复", action="store_true",
                    help="缺什么装什么，装完再体检一次")
    ap.add_argument("--cn", action="store_true",
                    help="浏览器改走 npmmirror 镜像（国内快很多）")
    ap.add_argument("--chromium", default=str(cfg.chromium) if cfg else str(
        TOOLS / ("chrome-linux-arm64/chrome" if detect_platform_key() == "linux-arm64" else "chrome-linux64/chrome")),
        help="默认取 本机路径.yaml 的 chromium")
    ap.add_argument("--driver", default=str(cfg.chromedriver) if cfg else str(
        TOOLS / ("chromedriver-linux-arm64/chromedriver" if detect_platform_key() == "linux-arm64"
                 else "chromedriver-linux64/chromedriver")),
        help="默认取 本机路径.yaml 的 chromedriver")
    ap.add_argument("--upstream-dir", default=str(cfg.m7a_dir) if cfg else str(M7A),
                    help="默认取 本机路径.yaml 的三月七目录")
    args = ap.parse_args()

    # 只有「配置文件根本不存在」才生成；已有但缺键的不覆盖，避免抹掉用户手改。
    if args.修复 and not P.config.exists():
        写本机路径(TOOLS, Path(args.upstream_dir))
        cfg, _缺项, _警告 = 读本机配置()
        if cfg is not None:
            args.chromium = str(cfg.chromium)
            args.driver = str(cfg.chromedriver)
            args.upstream_dir = str(cfg.m7a_dir)

    m = load_manifest()
    rows, plat = 检查(args, m)
    if args.修复 and any(not r["ok"] for r in rows):
        print("== 修复模式：开始补缺 ==")
        修复(args, m, plat, rows)
        print("== 重新体检 ==")
        rows, plat = 检查(args, m)

    if args.json:
        print(json.dumps({"platform": plat, "version": version_mod.describe(P.repo),
                          "rows": rows}, ensure_ascii=False, indent=1))
        return 0 if all(r["ok"] for r in rows) else 1

    # 排障先问版本：体检结论要能和某个 tag 对上。
    print(f"版本: {version_mod.describe(P.repo)}")
    print(f"平台: {plat}\n")
    width = max(len(r["id"]) for r in rows) + 2
    for r in rows:
        mark = "OK  " if r["ok"] else "缺失"
        print(f"[{mark}] {r['id']:<{width}} {r['detail']}")
        if r["hint"]:
            print(f"         -> {r['hint']}")
    bad = [r for r in rows if not r["ok"]]
    print(f"\n{len(rows) - len(bad)}/{len(rows)} 就绪")
    if bad and not args.修复:
        print("缺的东西可以自动装：python3 运行时/体检.py --修复")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
