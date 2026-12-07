"""画面兜底：m7a 覆盖不到的普通界面，按画面比例补点。

从 `跑任务.py` 抽出来的（原来是 140 行带线程的类，没法单测）。现在拆成：
- `Fallback.tick()`：读增量日志 + 决定动作，纯逻辑，假时钟就能测；
- `CdpActions`：真的连浏览器执行点/按键；
- `Thread` 只是每秒调一次 tick 的壳。

保留原来的全部节制：标题页最多 3 次、间隔 20 秒；连续 3 次未识别才按 ESC、
一次运行最多 2 次、间隔 15 秒；配队页静默 90 秒才动、最多 2 轮。
协议类按钮（同意/接受）永远不在这里点。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Protocol

from . import cdp, cloudgame, logs

# 坐标只写「画面比例」，运行时按 innerWidth/innerHeight 换算，不假设 1920×1080。
TITLE_ENTER = (0.50, 0.958)          # 标题页底部的「点击进入」
TEAM_SLOTS = [(0.599, 0.888), (0.643, 0.888), (0.688, 0.888), (0.731, 0.888)]
TEAM_CARDS = [(0.054, 0.224), (0.121, 0.224), (0.189, 0.224), (0.256, 0.224)]
TEAM_START = (0.858, 0.888)          # 「启动「差分宇宙」」
DIFF_START = (0.775, 0.889)          # 差分宇宙主界面的「开始游戏」

TEAM_TASKS = ("divergent", "divergentloop")


@dataclass(frozen=True, slots=True)
class Settings:
    title_retry_s: float = 20.0
    title_max: int = 3
    notice_every_s: float = 3.0
    team_quiet_s: float = 90.0          # 「开始对局」后日志安静这么久，按配队页处理（正常加载约 35 秒）
    team_tries: int = 2
    diff_start_gap_s: float = 8.0
    diff_start_max: int = 4
    blind_trigger: int = 3
    esc_max: int = 2
    esc_gap_s: float = 15.0


class Actions(Protocol):
    def click_viewport(self, points: list[tuple[float, float]]) -> bool: ...
    def press_key(self, name: str) -> tuple[bool, str]: ...
    def dismiss_notice(self) -> bool: ...


class CdpActions:
    """每次动作单独连一次 CDP：动作很少，连接开销远小于保持长连接的出错面。"""

    def click_viewport(self, points: list[tuple[float, float]]) -> bool:
        sess = cdp.connect()
        if sess is None:
            return False
        try:
            return sess.click_viewport_ratio(points)
        finally:
            sess.close()

    def press_key(self, name: str) -> tuple[bool, str]:
        sess = cdp.connect()
        if sess is None:
            return False, "连不上浏览器（CDP）"
        try:
            return sess.press_key(name)
        finally:
            sess.close()

    def dismiss_notice(self) -> bool:
        sess = cdp.connect()
        if sess is None:
            return False
        try:
            return cloudgame.dismiss_notice(sess)
        finally:
            sess.close()


@dataclass
class Fallback:
    log_path: object
    task_id: str
    say: object                     # callable(msg)
    actions: Actions
    settings: Settings = field(default_factory=Settings)
    clock: object = time.time
    sleep: object = time.sleep
    _follower: logs.Follower = field(init=False)
    last_activity: float = field(init=False, default=0.0)
    title_last: float = field(init=False, default=0.0)
    title_count: int = field(init=False, default=0)
    team_start: float | None = field(init=False, default=None)
    team_tries: int = field(init=False, default=0)
    notice_last: float = field(init=False, default=0.0)
    blind: int = field(init=False, default=0)
    esc_last: float = field(init=False, default=0.0)
    esc_count: int = field(init=False, default=0)
    diff_last: float = field(init=False, default=0.0)
    diff_count: int = field(init=False, default=0)

    def __post_init__(self) -> None:
        self._follower = logs.Follower(self.log_path)
        self.last_activity = self.clock()

    # -- 读日志 --
    def _read(self) -> None:
        for line in self._follower.read_new():
            self.last_activity = self.clock()
            self._line(line)

    def _line(self, line: str) -> None:
        if "未识别" in line:
            self.blind += 1
            if self.blind >= self.settings.blind_trigger:
                self._esc()
            return
        self.blind = 0
        if "当前界面" in line and "点击进入" in line:
            self._title()
        elif "开始对局" in line:
            self.team_start = self.clock()
            self.team_tries = 0
        elif "检测到" in line and self.team_start:
            self.team_start = None          # 已经进对局了，别再点配队
        if "超时" in line or "无法切换" in line:
            # m7a 正在重试界面切换：先把「网络已恢复」这类弹窗清掉，别让它继续挡点击。
            # 这种日志最多二十秒一条，不用再加节流。
            self._dismiss()
        if "差分宇宙-模式选择" in line and "超时" in line:
            self._diff_start()

    # -- 动作 --
    def _dismiss(self) -> None:
        self.notice_last = self.clock()
        if self.actions.dismiss_notice():
            self.say("== 兜底：点了云游戏弹窗里的「我知道了」 ==")

    def _title(self) -> None:
        now = self.clock()
        if self.title_count >= self.settings.title_max:
            return
        if now - self.title_last < self.settings.title_retry_s:
            return
        self.title_last = now
        self.title_count += 1
        if self.actions.click_viewport([TITLE_ENTER]):
            self.say("== 兜底：标题页「点击进入」，按画面比例点了一下 ==")
        else:
            self.say("== 兜底：想点标题页，但连不上浏览器（CDP） ==")

    def _esc(self) -> None:
        now = self.clock()
        if self.esc_count >= self.settings.esc_max:
            return
        if now - self.esc_last < self.settings.esc_gap_s:
            return
        self.esc_last = now
        self.esc_count += 1
        self.blind = 0
        ok, reason = self.actions.press_key("Escape")
        tail = "成功" if ok else f"失败 {reason}"
        self.say(f"== 兜底：连续未识别，按 ESC 第 {self.esc_count} 次：{tail} ==")

    def _diff_start(self) -> None:
        """新版主界面的「开始游戏」模板匹配不到时，按画面比例补点一次。"""
        now = self.clock()
        if self.diff_count >= self.settings.diff_start_max:
            return
        if now - self.diff_last < self.settings.diff_start_gap_s:
            return
        self.diff_last = now
        self.diff_count += 1
        if self.actions.click_viewport([DIFF_START]):
            self.say("== 兜底：差分宇宙主界面，按画面比例点了「开始游戏」 ==")
        else:
            self.say("== 兜底：想点差分宇宙「开始游戏」，但连不上浏览器（CDP） ==")

    def _team(self) -> None:
        self.team_tries += 1
        ok = self.actions.click_viewport(TEAM_SLOTS)
        self.sleep(1.0)
        ok = self.actions.click_viewport(TEAM_CARDS) and ok
        self.sleep(1.0)
        ok = self.actions.click_viewport([TEAM_START]) and ok
        if ok:
            self.say("== 兜底：差分宇宙配队页，已点 4 个角色位 → 选人 → 启动 ==")
        else:
            self.say("== 兜底：想自动配队，但连不上浏览器（CDP） ==")

    # -- 主循环 --
    def tick(self) -> None:
        self._read()
        now = self.clock()
        if now - self.notice_last > self.settings.notice_every_s:
            self._dismiss()
        if (self.team_start is not None and self.task_id in TEAM_TASKS
                and now - self.team_start > self.settings.team_quiet_s
                and now - self.last_activity > self.settings.team_quiet_s):
            self.team_start = None
            self._team()
            self.last_activity = self.clock()      # 给点击后的画面留反应时间
            if self.team_tries < self.settings.team_tries:
                self.team_start = self.clock()     # 还在卡就等下一轮再试

    def run(self, stop: threading.Event, interval: float = 1.0) -> None:
        while not stop.wait(interval):
            try:
                self.tick()
            except Exception:                      # noqa: BLE001 —— 兜底线程不能拖垮主流程
                continue
