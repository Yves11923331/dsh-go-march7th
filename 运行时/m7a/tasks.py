"""任务表：序号、名字、小助手 task id、说明、耗时、环境锁——唯一来源。

序号是用户记住的东西（「6 = 差分宇宙」），一旦发布就不能漂移；
`test_tasks.py` 会把这 18 条锁死，改表没改测试就会红。

「锁」只写环境事实（这个平台确实做不到），不写账号是否解锁。
"""
from __future__ import annotations

import difflib
from dataclasses import dataclass

WINDOWED_LOCK = "需要窗口模式（容器里没有显示服务）"


@dataclass(frozen=True, slots=True)
class Task:
    no: int | None
    name: str
    task_id: str
    desc: str = ""
    duration: str = "—"
    lock: str = ""

    def as_dict(self) -> dict[str, object]:
        return {"no": self.no, "name": self.name, "id": self.task_id,
                "desc": self.desc, "time": self.duration, "lock": self.lock}


TASKS: tuple[Task, ...] = (
    Task(1, "日常", "routine", "兑换码+活动+清体力+领奖+实训", "3~15 分钟"),
    Task(2, "每日实训", "daily", "只刷活跃度", "3~6 分钟"),
    Task(3, "清体力", "power", "按体力计划刷副本", "5~15 分钟"),
    Task(4, "完整运行", "main", "全部做完", "30~90 分钟"),
    Task(5, "模拟宇宙", "universe", "周常积分", "10~20 分钟",
         "小助手只支持 Windows（源码硬判断）"),
    Task(6, "差分宇宙", "divergent", "周常"),
    Task(7, "模拟宇宙-不可知域", "unknowable", "周常"),
    Task(8, "锄大地", "fight", "满图打怪", "20~40 分钟",
         "小助手只支持 Windows（源码硬判断）"),
    Task(9, "混沌回忆", "forgottenhall", "深渊", "10~20 分钟"),
    Task(10, "虚构叙事", "purefiction", "深渊", "10~20 分钟"),
    Task(11, "末日幻影", "apocalyptic", "深渊", "10~20 分钟"),
    Task(12, "货币战争", "currencywars", "活动", "10~20 分钟"),
    Task(13, "欢闹厨房", "kitchen", "活动", "10~20 分钟"),
    Task(14, "启动游戏", "game", "只进游戏，人工接手", "1~2 分钟"),
    Task(15, "兑换码", "redemption", "自动兑换", "1 分钟"),
    Task(16, "角色面板导出", "character_export", "导 json", "2 分钟"),
    Task(17, "界面自检", "screen_test", "识别出问题先跑它", "3 分钟"),
    Task(18, "消息推送测试", "notify", "测推送通道", "10 秒"),
)

# 按名字也能跑、不占序号的任务。这些是 m7a 的 task id 别名。
EXTRA: dict[str, str] = {
    "完整运行": "main",
    "货币战争循环": "currencywarsloop",
    "货币战争中途接管": "currencywarstemp",
    "差分宇宙循环": "divergentloop",
    "差分宇宙中途接管": "divergenttemp",
    "不可知域中途接管": "unknowabletemp",
    "模拟宇宙原生界面": "universe_gui",
    "锄大地原生界面": "fight_gui",
    "模拟宇宙更新": "universe_update",
    "锄大地更新": "fight_update",
    "触屏模式更新": "mobileui_update",
    "更新游戏": "game_update",
    "预下载游戏": "game_pre_download",
    "更新三月七小助手": "app_update",
}

# 云游戏里做不到的，按名字也别放行。
EXTRA_LOCKS: dict[str, str] = {
    "更新游戏": "云游戏里更新不了客户端",
    "预下载游戏": "云游戏里没有预下载",
    "更新三月七小助手": "在容器里手动 git pull 更靠谱",
    "模拟宇宙原生界面": WINDOWED_LOCK,
    "锄大地原生界面": WINDOWED_LOCK,
    "模拟宇宙更新": WINDOWED_LOCK,
    "锄大地更新": WINDOWED_LOCK,
    "触屏模式更新": WINDOWED_LOCK,
}

BY_NO: dict[int, Task] = {t.no: t for t in TASKS if t.no is not None}
BY_NAME: dict[str, Task] = {t.name: t for t in TASKS}
BY_ID: dict[str, Task] = {t.task_id: t for t in TASKS}


def resolve(argument: object) -> Task | None:
    """数字 / 中文名 / task id 都认；认不出返回 None。"""
    text = str(argument).strip()
    if not text:
        return None
    if text.isdigit():
        return BY_NO.get(int(text))
    if text in BY_NAME:
        return BY_NAME[text]
    if text in BY_ID:
        return BY_ID[text]
    if text in EXTRA:
        return Task(None, text, EXTRA[text], lock=EXTRA_LOCKS.get(text, ""))
    return None


def near(argument: object, *, n: int = 3) -> list[str]:
    candidates = list(BY_NAME) + list(EXTRA)
    return difflib.get_close_matches(str(argument), candidates, n=n, cutoff=0.4)


def listing() -> str:
    rows = []
    for t in TASKS:
        mark = f"  ✗ {t.lock}" if t.lock else ""
        rows.append(f"{t.no:>2}  {t.name:<10} {t.desc}（{t.duration}）{mark}")
    return "\n".join(rows)


def as_json() -> list[dict[str, object]]:
    """面板/插件要的形状（id/time，不是 dataclass 字段名）。"""
    return [t.as_dict() for t in TASKS]
