#!/usr/bin/env python3
"""一条命令跑完：清理 → 预热(注入中文/画质 + 恢复登录态) → 交给三月七小助手 → 收割。

安全纪律（都踩过坑，别删）：
  1. **单实例**：flock 文件锁 + 检测已有浏览器/9222 占用，绝不双开抢同一个 profile
  2. **拦截跑不了的任务**：平台锁在任务表里，CLI 先拦
  3. **总超时 + 进程组收割**：卡住不会一直烧云游戏时长
  4. **协议不代点**：出现「同意/接受」就停下等人（退出码 5）

退出码见 `m7a/exitcodes.py`：0/1/3/4/5/124/130/143。

用法:
    python3 运行时/跑任务.py 3             # 按序号
    python3 运行时/跑任务.py 清体力         # 按名字
    python3 运行时/跑任务.py --列表
    python3 运行时/跑任务.py 3 --超时 60     # 分钟，默认 120
"""
import argparse
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import 登录态  # noqa: E402
from m7a import (cloudgame, config, cdp, exitcodes, locks, paths, procs, state,  # noqa: E402
                 tasks, version, watcher, logs)

P = paths.default()
DEBUG_PORT = 9222
LOGIN_CLOSE_TIMEOUT = 30.0

QUALITY = {"standard": "0", "low": "2"}
MODE_NAME = {"standard": "标准", "low": "低功耗"}

子进程: dict[str, subprocess.Popen] = {}
停止请求 = False


class 启动失败(Exception):
    """用户能看懂的失败，不带堆栈。"""


class 已停止(Exception):
    """等待大厅阶段收到 SIGTERM：不算失败，按「已中断」退出（143）。"""


def _装信号处理() -> None:
    def _on_term(_signum, _frame):
        global 停止请求
        停止请求 = True
        print("\n[收到终止信号] 正在收尾（关 m7a → 关浏览器）…", flush=True)
        p = 子进程.get("m7a")
        if p and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                pass
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _on_term)
        except (ValueError, OSError):
            pass


def 写开始(task, 日志: Path, 来源: str) -> None:
    state.TaskState(P.task_state).begin(
        no=task.no, name=task.name, task_id=task.task_id, pid=os.getpid(),
        started=int(time.time()), source=来源, log=str(日志), argv=sys.argv[1:])


def 拿锁() -> locks.RunLock:
    return locks.RunLock(P.lock).acquire()


def 检查残留(profile: Path, previous: dict, 说) -> str | None:
    """持锁检查。只收回上次为登录保留、现在已进大厅的预热浏览器。"""
    hits = procs.tagged_browser_pids()
    timeout = 10.0
    if (len(hits) == 1 and previous.get("登录预热")
            and previous.get("码") in (exitcodes.LOGIN_REQUIRED, exitcodes.CONSENT_REQUIRED)):
        def owner():
            return procs.warmup_owner(hits[0], HERE / "预热.py", profile, DEBUG_PORT)

        pid = owner()
        if pid and pid == previous.get("登录预热"):
            page = 页面状态()
            if page.consent:
                return "consent"
            if page.queue:
                raise 启动失败("当前浏览器正在排队，未关闭或重复启动。请到控制台查看画面。")
            if page.login or not page.lobby:
                说("== 登录页还没切到大厅，保留原浏览器，请在控制台确认登录进度 ==")
                return "login"
            if 停止请求:
                raise 已停止()
            if owner() != pid:
                raise 启动失败("登录浏览器已变化，未关闭任何进程，请确认后重试。")
            登录态.标记已验证("handoff", p=P)
            说("== 登录成功，正在正常关闭登录浏览器以保存登录态 ==")
            try:
                os.kill(pid, signal.SIGTERM)  # 交给预热的 driver.quit()，不直接杀 Chrome
            except ProcessLookupError:
                pass
            except OSError as exc:
                raise 启动失败(f"关闭登录浏览器失败：{exc}") from exc
            timeout = LOGIN_CLOSE_TIMEOUT
    if hits:
        hits = procs.wait_gone(procs.tagged_browser_pids, timeout=timeout, interval=0.5)
    if 停止请求:
        raise 已停止()
    if hits:
        raise 启动失败("还有一个浏览器开着（云游戏会话没释放）。确认不用后，"
                       "请到面板「维护 → 关云游戏浏览器」正常关闭，再重试。")
    if not procs.port_free(DEBUG_PORT):
        raise 启动失败(f"调试端口 {DEBUG_PORT} 被别的程序占着，浏览器起不来。\n"
                       f"查是谁：ss -ltnp | grep {DEBUG_PORT}")


def 页面状态() -> cloudgame.PageState:
    sess = cdp.connect(ports=(DEBUG_PORT,))
    if sess is None:
        return cloudgame.PageState()
    try:
        return cloudgame.page_state(sess)
    finally:
        sess.close()


def 等就绪(warm: subprocess.Popen, timeout: float = 600) -> str:
    """等云游戏大厅，返回 `lobby` / `login` / `consent`。

    排队是正常状态，等；只有预热挂了或登录失效才提前失败。
    默认 10 分钟——排队 1~5 分钟很常见，等太短会把排队判成失败、还关掉浏览器。
    """
    end = time.time() + timeout
    queued = False
    while time.time() < end:
        if 停止请求:
            raise 已停止()
        if warm.poll() is not None:
            raise 启动失败(f"预热进程退出了（退出码 {warm.returncode}），看上面的日志。")
        page = 页面状态()
        if page.consent:
            return "consent"
        if page.lobby:
            return "lobby"
        if page.login:
            return "login"
        if page.queue and not queued:
            queued = True
            print("== 正在排队，等它（最多 10 分钟）==", flush=True)
        time.sleep(3)
    raise 启动失败(f"云游戏大厅 {int(timeout) // 60} 分钟没出来（排队太久或网络异常），看日志。")


def 清理旧文件(max_mb: float) -> None:
    print(f"== 清理旧截图/日志（上限 {max_mb:g}MB）==", flush=True)
    subprocess.run([sys.executable, str(HERE / "清理.py"), "--max-mb", f"{max_mb:g}"],
                   check=False)


def 收掉m7a() -> None:
    """m7a 还活着就整组 SIGTERM，给 30 秒自己退（别硬杀，会丢 cookie）。"""
    礼貌结束(子进程.get("m7a"), "小助手")


def 礼貌结束(p: subprocess.Popen | None, 原因: str) -> None:
    if procs.terminate_group(p, grace=30.0):
        print("警告：30 秒没退，硬杀（登录态可能丢，下次要重新扫码）", flush=True)


def 停止预热(warm: subprocess.Popen) -> None:
    """SIGTERM 让它自己 d.quit() 落盘 cookie；不退再 kill 进程组。"""
    if warm.poll() is not None:
        return
    try:
        warm.terminate()
        warm.wait(timeout=30)
    except subprocess.TimeoutExpired:
        礼貌结束(warm, "预热进程没响应")


def _打印等人步骤(日志: Path, 说) -> None:
    for 行 in (
            "== 需要你本人确认协议（我不会代点）==",
            "屏幕上有「同意 / 我同意 / 接受」这类按钮，或者协议、隐私政策需要确认。",
            "这类同意只能由你本人作出，我不会替你勾选或点击。",
            "",
            "先看清楚是什么条款（条款名/链接会写在下一行的截图里）：",
            "  python3 探针/cdp.py shot 探针/截图/协议.png",
            "  控制台「画面」页也能看：python3 运行时/控制台.py",
            "",
            "看完你自己决定：",
            "  · 接受 → 在对话里明确说「我同意」，我才会点那一下，并把你的原话记进日志",
            "  · 不接受 → 直接说「不跑」，我把浏览器关掉，什么都不会点",
            "  · 只想自己点 → 在有窗口的环境里跑 `python3 运行时/预热.py --no-headless --hold`"):
        说(行)
    说(f"日志: {日志}")


def _打印扫码步骤(日志: Path, 说) -> None:
    for 行 in (
            "== 登录态失效：需要扫码 ==",
            "浏览器留着不关。登录步骤（凭证都别贴进对话）：",
            "  1) 面板「登录 / 扫码」→ 控制台「登录」页：二维码给另一台设备扫",
            "  2) 只有一台手机：控制台「手机号登录」填手机号 → 本人勾协议 → 发送验证码 → 放大人机验证本人点 → 6 位验证码自动登录",
            "  3) 命令行备用：python3 运行时/扫码登录.py（PNG 只在本机看）",
            "  登录成功进入大厅后直接重跑任务，脚本会正常关闭登录浏览器再启动。"):
        说(行)
    说(f"日志: {日志}")


def _等m7a(p: subprocess.Popen, 超时: int, 名: str, 说) -> int:
    try:
        rc = exitcodes.normalize(p.wait(timeout=超时 * 60))
        结论 = exitcodes.describe(rc)
        说(f"== 任务 {名} 结束：{结论} ==")
        return rc
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGTERM)
        time.sleep(5)
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        说(f"== 任务 {名} 超过 {超时} 分钟，已强制停止 ==")
        return exitcodes.TIMEOUT


def _结束提示(日志: Path, 名: str, rc: int, 说) -> None:
    """收尾最后几行：意外失败给一段能直接粘给 AI 的话，其余只报日志路径。

    - 码 1/3/124 是「该查一查」的失败：带上日志和 m7a 的错误截图，整段可复制。
    - 码 4/5 的引导里已经打过日志路径，这里不再重复（以前会连打两行）。
    - 块必须贴在日志最末：面板日志页只显示最后 10 行。
    """
    if rc in (exitcodes.ERROR, exitcodes.NOT_STARTED, exitcodes.TIMEOUT):
        for 行 in logs.发给AI块(日志, 名, rc, exitcodes.describe(rc)):
            说(行)
    elif rc not in (exitcodes.LOGIN_REQUIRED, exitcodes.CONSENT_REQUIRED):
        说(f"日志: {日志}")


def main() -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("任务", nargs="?", default="", help="序号 / 中文名 / task id")
    ap.add_argument("--列表", action="store_true", help="列出可跑的任务")
    ap.add_argument("--超时", type=int, default=120, help="任务总超时（分钟），默认 120")
    ap.add_argument("--不关浏览器", action="store_true",
                    help="跑完留着浏览器方便人工接手（下次跑任务前要先关掉它）")
    ap.add_argument("--画质", default=None, choices=["0", "1", "2", "3"],
                    help="不传就按面板的功耗模式：标准=0，低功耗=2")
    ap.add_argument("--来源", default="cli", choices=["cli", "ai", "panel", "web"],
                    help="谁起的（写进 .当前任务.json，方便事后查）")
    args = ap.parse_args()

    mode = state.PowerMode(P.power).get()
    quality = args.画质 if args.画质 is not None else QUALITY[mode]

    if args.列表 and args.任务:
        raise 启动失败("--列表 和任务名不能一起用：要列表就别给任务。")
    if args.列表 or not args.任务:
        print("可跑的任务（序号｜名字｜说明）：")
        print(tasks.listing())
        if not args.任务:
            print("\n用法：python3 运行时/跑任务.py 3")
        return exitcodes.OK

    task = tasks.resolve(args.任务)
    if task is None:
        建议 = tasks.near(args.任务)
        hint = f"\n你是不是想跑：{'、'.join(建议)}" if 建议 else ""
        raise 启动失败(f"没有「{args.任务}」这个任务。{hint}\n用 --列表 看全部。")
    if task.lock:
        raise 启动失败(f"「{task.name}」现在跑不了：{task.lock}\n换个任务吧，用 --列表 看能跑的。")

    try:
        cfg = config.load(paths=P)
    except config.ConfigError as e:
        raise 启动失败(str(e)) from e
    if not (cfg.m7a_dir / "main.py").is_file():
        raise 启动失败(f"三月七目录里没有 main.py：{cfg.m7a_dir}\n"
                       f"改 运行时/本机路径.yaml 的「三月七目录」。")

    _装信号处理()
    保留浏览器 = args.不关浏览器
    留浏览器 = "按你的要求"
    lock = 拿锁()
    rc: int | None = None
    started = False
    try:
        previous = state.read_object(P.task_state)
        P.ensure_runtime()
        P.logs.mkdir(parents=True, exist_ok=True)
        日志 = P.logs / f"{time.strftime('%m%d-%H%M')}-{task.task_id}.log"
        if 日志.exists() and 日志.stat().st_size:
            日志 = 日志.with_name(f"{日志.stem}-{time.time_ns()}.log")
        写开始(task, 日志, args.来源)
        started = True

        with open(日志, "w", encoding="utf-8") as fh:
            def 说(msg: str) -> None:
                """自己的检查点也写进任务日志，控制台只读一份就够。"""
                fh.write(msg + "\n")
                fh.flush()
                print(msg, flush=True)

            说(f"== 版本 {version.describe(P.repo)} ==")
            说(f"== 功耗模式：{MODE_NAME[mode]}（画质 {quality}）==")
            try:
                pending = 检查残留(cfg.profile, previous, 说)
            except 启动失败 as e:
                说(f"[没跑起来] {e}")
                rc = exitcodes.NOT_STARTED
                _结束提示(日志, task.name, rc, 说)
                return rc
            if pending:
                state.TaskState(P.task_state).update(登录预热=previous["登录预热"])
            if pending == "login":
                _打印扫码步骤(日志, 说)
                rc = exitcodes.LOGIN_REQUIRED
                return rc
            if pending == "consent":
                _打印等人步骤(日志, 说)
                rc = exitcodes.CONSENT_REQUIRED
                return rc
            if mode == "low":
                说("提示：低功耗模式用标清画质省电，截图识别可能下降；任务失败可切回标准模式重试。")
            清理旧文件(cfg.shot_limit_mb)
            说("== 预热：注入中文/画质 + 恢复登录态 + 打开云游戏 ==")
            warm = subprocess.Popen(
                [sys.executable, str(HERE / "预热.py"),
                 "--chromium", str(cfg.chromium), "--driver", str(cfg.chromedriver),
                 "--profile", str(cfg.profile), "--backup", str(cfg.backup),
                 "--quality", quality, "--hold"],
                stdout=fh, stderr=subprocess.STDOUT, text=True, start_new_session=True)
            try:
                ready = 等就绪(warm)
                if ready == "consent":
                    # 用户协议/隐私/实名/支付是本人的意思表示，AI 代点等于替人签约。
                    保留浏览器 = True
                    留浏览器 = "协议还没人同意"
                    _打印等人步骤(日志, 说)
                    rc = exitcodes.CONSENT_REQUIRED
                    return rc
                if ready == "login":
                    # 这一支绝不能关浏览器，否则用户没机会扫码，每试一次白排一次队。
                    保留浏览器 = True
                    登录态.标记待登录(p=P)
                    state.TaskState(P.task_state).update(登录预热=warm.pid)
                    _打印扫码步骤(日志, 说)
                    rc = exitcodes.LOGIN_REQUIRED
                    return rc

                说("== 大厅已就绪，交给三月七小助手 ==")
                env = dict(os.environ, MARCH7TH_DOCKER_STARTED="true",
                           PYTHONUNBUFFERED="1",
                           MARCH7TH_BROWSER_PATH=str(cfg.chromium),
                           MARCH7TH_DRIVER_PATH=str(cfg.chromedriver))
                命令 = [sys.executable, str(cfg.m7a_dir / "main.py"), task.task_id]
                说(f"== 开始「{task.name}」({task.task_id})，超时 {args.超时} 分钟 ==")
                p = subprocess.Popen(命令, cwd=str(cfg.m7a_dir), env=env,
                                     stdout=fh, stderr=subprocess.STDOUT,
                                     start_new_session=True)
                子进程["m7a"] = p
                stop = threading.Event()
                fallback = watcher.Fallback(日志, task.task_id, 说, watcher.CdpActions())
                threading.Thread(target=fallback.run, args=(stop,), daemon=True).start()
                try:
                    rc = _等m7a(p, args.超时, task.name, 说)
                finally:
                    stop.set()
            except 启动失败 as e:
                # 预热/大厅阶段的失败：这时日志已经开着，原因要落到日志里，
                # 不能只写 stderr——面板读的是任务日志，看不到 stderr。
                说(f"[没跑起来] {e}")
                rc = exitcodes.NOT_STARTED
            finally:
                收掉m7a()
                if rc == exitcodes.LOGIN_REQUIRED:
                    说("（登录浏览器已保留）")
                elif 保留浏览器:
                    说(f"（{留浏览器}，浏览器没关；下次跑任务前先关掉它）")
                else:
                    停止预热(warm)
                    说("== 浏览器已关闭 ==")

            # 低功耗只可能影响识别；超时/中断是别的原因，别往画质上赖。
            if mode == "low" and rc not in (exitcodes.OK, exitcodes.TIMEOUT,
                                            exitcodes.INTERRUPTED, exitcodes.TERMINATED):
                说("提示：低功耗模式画质较低，可能是识别失败；切回标准模式重试。")
            rc = rc if rc is not None else exitcodes.ERROR
            _结束提示(日志, task.name, rc, 说)
            return rc
    except 已停止:
        rc = exitcodes.TERMINATED
        raise
    except KeyboardInterrupt:
        rc = exitcodes.INTERRUPTED
        raise
    finally:
        try:
            # 先写结束再解锁，否则紧接着启动的任务可能读不到登录交接信息。
            if started:
                state.TaskState(P.task_state).finish(rc if rc is not None else exitcodes.ERROR,
                                                    int(time.time()))
        finally:
            lock.release()


if __name__ == "__main__":
    rc = exitcodes.ERROR
    try:
        rc = main()
    except 已停止:
        print("\n[收到终止信号] 已停止等待（浏览器会正常关掉）", file=sys.stderr)
        rc = exitcodes.TERMINATED
    except 启动失败 as e:
        print(f"\n[没跑起来] {e}", file=sys.stderr)
        rc = exitcodes.NOT_STARTED
    except locks.LockHeld as e:
        print(f"\n[没跑起来] {e}", file=sys.stderr)
        rc = exitcodes.NOT_STARTED
    except KeyboardInterrupt:
        print("\n已中断", file=sys.stderr)
        rc = exitcodes.INTERRUPTED
    except Exception as e:                      # noqa: BLE001 —— 真实退出码要写回状态文件
        print(f"\n[异常] {type(e).__name__}: {e}", file=sys.stderr)
        rc = exitcodes.ERROR
    raise SystemExit(rc)
