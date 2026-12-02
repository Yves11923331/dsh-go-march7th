#!/usr/bin/env python3
"""依赖体检：按 依赖清单.yaml 逐项检测，报告缺失与建议，不自动安装。

设计意图：清单描述"要什么"，本脚本只负责"现在有没有"。
安装由执行者（人或 AI）按 AGENTS.md 完成，因此这里不写死任何安装步骤。

用法:
    python3 运行时/体检.py [--json]
"""
import argparse
import importlib.util
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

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


def manifest_path():
    """清单改过中文名，两个都认。"""
    for name in ("依赖清单.yaml", "manifest.yaml"):
        p = ROOT / name
        if p.exists():
            return p
    return ROOT / "依赖清单.yaml"


def load_manifest():
    try:
        from ruamel.yaml import YAML
    except ImportError:
        print("缺少 ruamel.yaml，无法读取清单。先安装它。", file=sys.stderr)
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


def run(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return p.returncode == 0, (p.stdout or p.stderr or "").strip().splitlines()[:1]
    except (OSError, subprocess.TimeoutExpired):
        return False, []


def check_binary(path, version_hint):
    if not path or not os.path.exists(path):
        return False, "文件不存在"
    ok, out = run([path, "--version"])
    text = out[0] if out else ""
    return ok and (not version_hint or version_hint in text), text or "无法执行"


def local_paths():
    """读 运行时/本机路径.yaml（极简 key: value）。"""
    conf = {}
    p = Path(__file__).resolve().parent / "本机路径.yaml"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or ":" not in line:
                continue
            k, v = line.split(":", 1)
            conf[k.strip()] = v.split("#")[0].strip()
    return conf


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


def main():
    conf = local_paths()
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--chromium", default=conf.get("chromium", ""),
                    help="默认取 本机路径.yaml 的 chromium")
    ap.add_argument("--driver", default=conf.get("chromedriver", ""),
                    help="默认取 本机路径.yaml 的 chromedriver")
    ap.add_argument("--upstream-dir", default=conf.get("三月七目录", ""),
                    help="默认取 本机路径.yaml 的三月七目录")
    args = ap.parse_args()

    m = load_manifest()
    plat = detect_platform_key()
    rows = []

    ok, ver = check_python(m["python"]["min"])
    rows.append({"id": "python", "ok": ok, "detail": ver,
                 "hint": "" if ok else f"需要 >= {m['python']['min']}"})

    ok, detail, missing = check_pip(m["packages"]["pip"])
    rows.append({"id": "pip packages", "ok": ok, "detail": detail,
                 "hint": "" if ok else "pip3 install " + " ".join(missing)})

    版本 = str(m["browser"]["chromium"].get("version", ""))
    主版本 = 版本.split(".")[0] + "." if 版本 else ""   # 只校验主版本，小版本不必严格相等

    b = m["browser"]["chromium"]["platforms"].get(plat)
    rows.append({"id": f"chromium({plat})", "ok": bool(b), "detail": "清单有对应平台" if b else "清单缺少该平台",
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
            if run(["sh", "-c", libs["check"].format(lib=lib)])[0] is False:
                缺库.append(lib)
        rows.append({"id": "系统库", "ok": not 缺库,
                     "detail": "齐全" if not 缺库 else "缺 " + ", ".join(缺库),
                     "hint": "" if not 缺库 else "按发行版装：" + ", ".join(
                         libs.get(plat.split("-")[0] + "-debian", {}).get("packages") or [])})

    ok = os.path.exists(os.path.join(args.upstream_dir, "main.py"))
    rows.append({"id": "March7thAssistant", "ok": ok, "detail": args.upstream_dir,
                 "hint": "" if ok else "按清单 clone 上游仓库"})

    后端, 后端详情 = check_backend(args.upstream_dir)
    rows.append({"id": "m7a 后端", "ok": 后端 == "cloud",
                 "detail": 后端详情,
                 "hint": "" if 后端 == "cloud" else "把 config.yaml 的 control_backend 改成 cloud"})

    if args.json:
        print(json.dumps({"platform": plat, "rows": rows}, ensure_ascii=False, indent=1))
        return 0 if all(r["ok"] for r in rows) else 1

    print(f"平台: {plat}\n")
    width = max(len(r["id"]) for r in rows) + 2
    for r in rows:
        mark = "OK  " if r["ok"] else "缺失"
        print(f"[{mark}] {r['id']:<{width}} {r['detail']}")
        if r["hint"]:
            print(f"         -> {r['hint']}")
    bad = [r for r in rows if not r["ok"]]
    print(f"\n{len(rows) - len(bad)}/{len(rows)} 就绪")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
