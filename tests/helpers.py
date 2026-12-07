"""测试共用：把 `运行时/` 放进 sys.path，并提供临时仓库工厂。

跑法（仓库根）：
    python3 -m unittest discover -s tests -t . -v
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNTIME = REPO / "运行时"
if str(RUNTIME) not in sys.path:
    sys.path.insert(0, str(RUNTIME))


def make_runtime(tmp: Path, *, config: bool = True) -> Path:
    """造一个只够跑的仓库骨架，返回仓库根。

    配置里的三个硬路径都指向真实存在的临时文件，`path_issues()` 才为空。
    """
    repo = Path(tmp) / "repo"
    runtime = repo / "运行时"
    runtime.mkdir(parents=True)
    if config:
        chromium = Path(tmp) / "chrome"
        driver = Path(tmp) / "chromedriver"
        upstream = Path(tmp) / "March7thAssistant"
        for p in (chromium, driver):
            p.write_text("#!/bin/sh\n", encoding="utf-8")
        upstream.mkdir()
        (runtime / "本机路径.yaml").write_text(
            "\n".join([
                f"chromium: {chromium}",
                f"chromedriver: {driver}",
                f"浏览器profile: {Path(tmp) / 'profile'}",
                f"登录态备份: {Path(tmp) / 'backup'}",
                f"三月七目录: {upstream}",
                "截图上限MB: 10",
            ]) + "\n", encoding="utf-8")
    return repo


if __name__ == "__main__":               # 方便手工造骨架
    print(make_runtime(Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/m7a-test")))
