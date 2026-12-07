"""`运行时/本机路径.yaml` 的解析与校验。

配置是扁平的 `键: 值`，不引入 PyYAML：仓库要保持“零额外运行时依赖”，
而且这个子集足够小，自己解析能把报错精确到行号。

旧实现用 `值.split("#")[0]`，路径里带 `#` 就被吃掉了；现在只把
「空白 + #」当注释，并支持引号包住的值（值里有 `:`、`#` 时用）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping

from . import paths as paths_mod

# 磁盘上的中文键 → 代码里的属性名。改键名是破坏性变更，只改这里不够，
# 还要动 example、文档和所有用户的 本机路径.yaml。
KEYS: dict[str, str] = {
    "chromium": "chromium",
    "chromedriver": "chromedriver",
    "浏览器profile": "profile",
    "登录态备份": "backup",
    "三月七目录": "m7a_dir",
}

REQUIRED = tuple(KEYS)

# 这三个是硬依赖：值非空但路径不存在，说明抄了 example 没改。
HARD_PATHS = ("chromium", "chromedriver", "三月七目录")

DEFAULT_SHOT_LIMIT_MB = 50.0


class ConfigError(RuntimeError):
    """用户能看懂的配置错误（不带堆栈）。"""


@dataclass(frozen=True, slots=True)
class Config:
    chromium: Path
    chromedriver: Path
    profile: Path
    backup: Path
    m7a_dir: Path
    shot_limit_mb: float = DEFAULT_SHOT_LIMIT_MB
    raw: Mapping[str, str] = field(default_factory=dict, repr=False)
    warnings: tuple[str, ...] = ()

    # -- 兼容旧脚本的字典访问：conf["chromium"] / conf.get("登录态备份") --
    def as_legacy(self) -> dict[str, str]:
        return dict(self.raw)

    def path_issues(self) -> list[str]:
        """硬依赖路径不存在时的提示，给面板「还差几项」用。"""
        out: list[str] = []
        for key in HARD_PATHS:
            attr = KEYS[key]
            value: Path = getattr(self, attr)
            if not value.exists():
                out.append(f"{key}（路径不对）")
        return out


def _unquote(body: str, quote: str) -> str:
    if quote == '"':
        return (body.replace("\\n", "\n").replace("\\t", "\t")
                .replace('\\"', '"').replace("\\\\", "\\"))
    return body


def _value_of(raw: str) -> str:
    """取 `键:` 后面的值：引号内的 `#` 不是注释；裸值只认「空白 + #」。"""
    value = raw.strip()
    if value[:1] in ("'", '"'):
        quote = value[0]
        escaped = False
        for i in range(1, len(value)):
            ch = value[i]
            if escaped:
                escaped = False
                continue
            if ch == "\\" and quote == '"':
                escaped = True
                continue
            if ch == quote:
                return _unquote(value[1:i], quote)
        raise ConfigError(f"引号没有闭合：{raw!r}")
    for i, ch in enumerate(value):
        if ch == "#" and i > 0 and value[i - 1] in " \t":
            return value[:i].rstrip()
    return value


def parse_flat(text: str) -> dict[str, str]:
    """解析扁平 YAML 子集。`:` 只切第一个，值里的冒号不受影响。"""
    text = text.lstrip("\ufeff")
    result: dict[str, str] = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise ConfigError(f"第 {lineno} 行不是 `键: 值`：{line!r}")
        key, value = line.split(":", 1)
        key = key.strip()
        if not key:
            raise ConfigError(f"第 {lineno} 行缺少键名：{line!r}")
        result[key] = _value_of(value)
    return result


def load(path: str | Path | None = None, *, paths: paths_mod.Paths | None = None) -> Config:
    """读并校验配置；缺文件/缺键抛 `ConfigError`。"""
    p = Path(path) if path is not None else (paths or paths_mod.default()).config
    if not p.exists():
        example = (paths or paths_mod.default()).config_example
        raise ConfigError(
            f"缺少配置文件 {p.name}。\n"
            f"先复制一份：cp {example} {p}\n然后按本机实际路径改。")
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"读不了 {p}：{exc}") from exc
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{p} 不是 UTF-8 文本：{exc}") from exc

    raw = parse_flat(text)
    missing = [k for k in REQUIRED if not raw.get(k)]
    if missing:
        raise ConfigError(f"{p.name} 里缺少：{', '.join(missing)}（对着 example 补上）")

    warnings: list[str] = []
    limit = DEFAULT_SHOT_LIMIT_MB
    raw_limit = raw.get("截图上限MB", "")
    if raw_limit:
        try:
            limit = float(raw_limit)
            if limit <= 0:
                raise ValueError
        except ValueError:
            warnings.append(f"截图上限MB 不是正数（{raw_limit!r}），按 {DEFAULT_SHOT_LIMIT_MB:g} 处理")
            limit = DEFAULT_SHOT_LIMIT_MB

    def path_of(key: str) -> Path:
        return Path(raw[key]).expanduser()

    return Config(
        chromium=path_of("chromium"),
        chromedriver=path_of("chromedriver"),
        profile=path_of("浏览器profile"),
        backup=path_of("登录态备份"),
        m7a_dir=path_of("三月七目录"),
        shot_limit_mb=limit,
        raw=raw,
        warnings=tuple(warnings),
    )


def load_optional(path: str | Path | None = None,
                  *, paths: paths_mod.Paths | None = None) -> tuple[Config | None, list[str], list[str]]:
    """不抛异常地读配置，给面板/状态页用。

    返回 `(config 或 None, 缺项, 警告)`。缺项沿用面板的中文文案（含「路径不对」）。
    """
    p = Path(path) if path is not None else (paths or paths_mod.default()).config
    if not p.exists():
        return None, [f"缺少 {p.name}"], []
    try:
        cfg = load(p, paths=paths)
    except ConfigError as exc:
        return None, [str(exc)], []
    issue = cfg.path_issues()
    return cfg, issue, list(cfg.warnings)


def from_mapping(values: Mapping[str, str]) -> Config:
    """测试/迁移用：从已经解析好的字典造 Config。"""
    missing = [k for k in REQUIRED if not values.get(k)]
    if missing:
        raise ConfigError(f"缺少：{', '.join(missing)}")
    return Config(
        chromium=Path(values["chromium"]),
        chromedriver=Path(values["chromedriver"]),
        profile=Path(values["浏览器profile"]),
        backup=Path(values["登录态备份"]),
        m7a_dir=Path(values["三月七目录"]),
        shot_limit_mb=float(values.get("截图上限MB", DEFAULT_SHOT_LIMIT_MB)),
        raw=dict(values),
    )


def describe_missing(items: Iterable[str]) -> str:
    return "、".join(items)
