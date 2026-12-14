// 三月七控制台：把 运行时/跑任务.py 那套编排搬进 dsh-go 的原生面板。
// 点按 → 直接调 Python 脚本 → 面板显示结果；模型不参与，也不需要用户敲命令。
//
// 这一版把「谁在跑」收敛成一个地方（status.js）：
//   状态条、主控台、维护都吃同一份 状态()，动作之后再 唤醒() 让状态条立刻变，
//   破坏性操作（清理 / 恢复登录态）改成两步确认。
import path from 'node:path'
import { appendFileSync, mkdirSync, readFileSync, readdirSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import {
  RUNS, aiBlock, closeTaggedBrowsers, consolePid, findRepo, launchConsole, launchTask, readConsoleToken,
  readLockPid, readPowerMode, run, stopConsole, taggedBrowserPids, tailTaskLog, writePowerMode,
} from './repo.js'
import {
  任务, 任务表, 快照, 作废, 唤醒, 订阅状态, 条文案, 截, 记启动, 状态, 配置, 键,
} from './status.js'
import { consoleView, logView, maintView, recordsView, words } from './view.js'
import { 取服务, 投递指令 } from './services.js'

export const name = 'dsh-go-march7th'

/** 每个对话选中的任务；引擎重启就没了，只影响「选了哪个」。 */
const picked = new Map()
/** 清理 / 恢复登录态的第二步确认；存的是「刚才点了什么」。 */
const 待确认 = new Map()
/** 防双击：pending 还没回来时再点一次别再起一个；也代表「刚点过开始」。 */
let 点过开始 = 0
/** 最近一次体检没过的项；首屏向导里绑 data.doctorRows。 */
let 体检行 = []
/** 点完开始到锁文件写出来之间的空窗：这段时间按钮就该显示「停止」。 */
const 启动窗口 = 15_000
/** 点完停止到锁释放之间的空窗（关 m7a / 浏览器要几十秒）：按钮先显示「开始」。 */
const 收尾窗口 = 120_000
const 确认时限 = 120_000
/** 网页控制台地址；固定 8099（控制台.py 的默认端口）。 */
const CONSOLE_URL = 'http://127.0.0.1:8099/'
/** 控制台开关：刚点完的一小段时间用期望值兜住启动/退出的延迟，其余以 /proc 为准。 */
let 控制台期望 = null
let 控制台期望到 = 0
let 控制台启动中 = false
/** 两个仓库：三月七小助手是外部依赖，本项目只做启动编排。 */
const REPO_UPSTREAM = 'https://github.com/moesnow/March7thAssistant'
const REPO_OURS = 'https://github.com/Yves11923331/dsh-go-march7th'
/** 版本号：唯一来源是这个插件自己的 package.json（运行时/m7a/version.py 读的同一份），
 *  面板、网页控制台表头、任务日志首行因此不会各说一套。读不到就空着，别写死兜底。 */
const 版本 = (() => {
  try {
    const pkg = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8'))
    return typeof pkg.version === 'string' ? pkg.version : ''
  } catch {
    return ''
  }
})()


function 语言(event) {
  return words({ locale: event?.locale })
}

function 已确认(event) {
  return event?.value?.confirmed === true
}

function 确认中(scope) {
  const k = 键(scope)
  const a = 待确认.get(k)
  if (!a) return null
  if (Date.now() - a.at > 确认时限) {
    待确认.delete(k)
    return null
  }
  return a
}

/** 主控台 / 维护 / 日志 共用的几段文字和提示行。 */
function 文本组(s) {
  return {
    storageText: s.storageText, loginText: s.loginText, loginTone: s.loginTone, backupText: s.backupText,
    // 快照/恢复成功后这两项要跟着变，否则红色提示和灰字建议会停在旧状态。
    hintText: s.hintText, backupHint: s.backupHint,
  }
}

async function 控制台就绪(token, 限时 = 6_000) {
  // 进程起来不等于端口在听：控制台要先 import 画面/Playwright，慢的时候两三秒。
  // 用一次带访问码的 HTTP 请求确认真的能打开，再复制地址。
  const 到 = Date.now() + 限时
  while (Date.now() < 到) {
    try {
      const r = await fetch(`${CONSOLE_URL}?t=${encodeURIComponent(token)}`, {
        signal: AbortSignal.timeout(500),
      })
      if (r.ok) return true
    } catch {
      // 还没监听
    }
    await new Promise((r) => { setTimeout(r, 150) })
  }
  return false
}

function 控制台在跑() {
  if (consolePid()) return true
  return 控制台期望 === true && Date.now() < 控制台期望到
}

/** 开关按钮的文字 / 说明；视图里绑 data.consoleLabel / data.consoleDesc。 */
function 控制台字段(w, on = 控制台在跑()) {
  return {
    consoleLabel: on ? w.stopConsole : w.web,
    consoleDesc: on ? w.stopConsoleD : w.webD,
  }
}

/** 按钮要反映「刚点过」，不能等 15 秒轮询：点下去和状态文件更新之间有一段空窗。
 *  启动中 = 刚点过开始、锁还没写出来；收尾中 = 刚点过停止、锁还没释放。
 *  两者互斥：开始成功清停止标记，点停止时清启动标记，按钮不会卡在上一个动作上。 */
function 过渡态() {
  const now = Date.now()
  const 启动中 = 点过开始 > 0 && now - 点过开始 < 启动窗口
  return {
    启动中,
    收尾中: !启动中 && 停止标记 > 0 && now - 停止标记 < 收尾窗口,
  }
}

/** 开始 / 停止是同一个按钮，文案只由「在不在跑」决定，别在两处各算一遍。 */
function 按钮字段(w, 在跑, mins) {
  return {
    runLabel: 在跑 ? (mins ? w.stopMins(mins) : w.stop) : w.start,
    aiRunLabel: 在跑 ? w.stop : w.aiRun,
  }
}

async function 控制台数据(scope, caps) {
  const w = words(caps)
  const repo = findRepo()
  if (!repo) {
    return {
      statusText: w.noRepo, lastText: '—', loginText: '—', storageText: '—',
      hintText: '', backupHint: [], selectedLabel: '', logName: '',
      consoleLabel: w.web, consoleDesc: w.webD,
    }
  }
  const snap = await 快照()
  const s = 状态(snap, w)
  const t = 任务(picked.get(键(scope)))
  const 低功耗 = readPowerMode(repo.dir) === 'low'
  // 低功耗只是「可能的原因」，不能盖掉更具体的建议（待确认协议 / 待扫码 / 没配置）。
  // 只在这一轮确实按失败提示时接上；超时、中断、待登录都不算识别失败。
  const 低功耗提示 = !低功耗 ? '' : (s.hintKind === 'fail' ? w.powerFail : w.powerAside)
  // 刚点下去、状态还没跟上的那一小段，也要让按钮跟上：启动中算在跑，收尾中算已停。
  const { 启动中, 收尾中: 收尾 } = 过渡态()
  const 收尾中 = s.running && 收尾
  const 显示在跑 = (s.running || 启动中) && !收尾中
  return {
    statusText: s.statusText,
    lastText: s.lastText,
    doctorRows: 体检行,
    ...文本组(s),
    // 开始 / 停止是同一个按钮：标签跟着「有没有锁」走，不用记两个键。
    ...按钮字段(w, 显示在跑, s.mins),
    // 这一行是给人看的：只说「卡住了、要你处理、去哪看」，不要事件数/文档名。
    hintText: [s.hintText,
      收尾中 ? w.stopping : '', s.running ? '' : 低功耗提示].filter(Boolean).join(' '),
    selectedLabel: t ? `${w.picked}${t.no} ${t.name}（${t.time}）` : w.pick,
    logName: s.logName,
    ...控制台字段(w),
  }
}

function 日志数据(scope, caps) {
  const w = words(caps)
  const repo = findRepo()
  const t = repo ? tailTaskLog(repo.dir, 10) : { name: '', lines: [], text: '' }
  // 面板只给最近 10 行；全文在控制台的「日志」页（看全文按钮会复制地址）。
  return {
    logName: t.name ? `${w.latestLog} ${t.name}` : '',
    empty: t.lines.length ? '' : w.emptyLog,
    p1: String(t.text || '').slice(-1900),
  }
}

async function 维护数据(scope, caps) {
  const w = words(caps)
  const snap = await 快照()
  const s = 状态(snap, w)
  const repo = findRepo()
  return {
    ...文本组(s),
    statusText: s.statusText,
    selPower: repo ? readPowerMode(repo.dir) : 'standard',
    ...控制台字段(w),
  }
}

function 记录目录(repo) {
  return repo ? path.join(repo.dir, '私人', '介入记录') : ''
}

/** 记录目录里最近的条目，给「介入记录」面板用。 */
function 记录行() {
  const repo = findRepo()
  if (!repo) return []
  const dir = 记录目录(repo)
  let files = []
  try {
    files = readdirSync(dir).filter((f) => f.endsWith('.json'))
  } catch {
    return []
  }
  return files.sort().reverse().slice(0, 15).map((f) => {
    try {
      const d = JSON.parse(readFileSync(path.join(dir, f), 'utf8'))
      return {
        title: `${d.需介入 ? '⚠ ' : ''}${d.任务 || '任务'} · ${d.结束 || d.开始 || ''}`,
        subtitle: `${d.id} · ${(d.事件 || []).length} 条事件${d.结论 ? ' · 已写结论' : ''}`,
        action: { id: 'record:open', args: { id: d.id } },
      }
    } catch {
      return null
    }
  }).filter(Boolean)
}

/** 刚点过停止的时间：跑任务.py 收尾（关 m7a / 浏览器）期间锁还没释放，
 *  面板光看锁会一直停在「停止」。记一笔，让按钮先变回「开始运行」。 */
let 停止标记 = 0

/** 有锁就停：普通开始、AI 陪跑、单独的停止按钮共用这一条。 */
function 停任务(pid, w) {
  try {
    process.kill(pid, 'SIGTERM')
  } catch {
    return { toast: 截(w.stopFail, 40) }
  }
  停止标记 = Date.now()
  点过开始 = 0
  作废()
  唤醒()
  // 锁要等收尾才释放，先把按钮按「已停」画出来，别等下一轮轮询。
  return {
    toast: 截(w.stopping, 40),
    patch: { ...按钮字段(w, false), hintText: w.stopping },
    refresh: true,
  }
}

/** 真正起任务：普通开始和「开始+AI陪跑」共用这一段，检查只有一套。 */
async function 真开跑(scope, event) {
  const w = 语言(event)
  const repo = findRepo()
  if (!repo) return { ok: false, toast: 截(w.noRepoShort, 40) }
  if (Date.now() - 点过开始 < 启动窗口) return { ok: false, toast: 截(w.busy, 40) }
  const t = 任务(picked.get(键(scope)))
  if (!t) return { ok: false, toast: 截(w.pickFirst, 40) }
  if (t.lock) return { ok: false, toast: 截(`${w.locked}: ${t.lock}`, 40) }
  // 先占住：pending 走 async，双击的第二下不该也进检查流程。
  点过开始 = Date.now()
  // 起进程前问一次 flock：网页控制台那边起的任务这里也要拦住。
  const snap = await 快照(true)
  if (snap?.run?.running) {
    点过开始 = 0
    return { ok: false, toast: 截(w.busy, 40) }
  }
  const d = new Date()
  const stamp = `${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`
    + `-${String(d.getHours()).padStart(2, '0')}${String(d.getMinutes()).padStart(2, '0')}`
  const logPath = path.join(RUNS, `${stamp}-${t.no}-${t.id}.log`)
  try {
    launchTask({ repo: repo.dir, py: repo.py, task: t, logPath })
    停止标记 = 0   // 真起来了：上一次收尾的窗口到此为止
    记启动(t)
  } catch (e) {
    点过开始 = 0
    return { ok: false, toast: 截(`${w.startFail} ${e?.message ?? e}`, 40) }
  }
  作废()
  唤醒()
  return { ok: true, task: t }
}

function 开跑(scope, event) {
  const w = 语言(event)
  const repo = findRepo()
  if (!repo) return { toast: 截(w.noRepoShort, 40) }
  if (Date.now() - 点过开始 < 启动窗口) return { toast: 截(w.busy, 40) }
  const t = 任务(picked.get(键(scope)))
  if (!t) return { toast: 截(w.pickFirst, 40) }
  if (t.lock) return { toast: 截(`${w.locked}: ${t.lock}`, 40) }
  return {
    pending: { label: 截(w.checking, 16), timeoutMs: 15_000 },
    result: async () => {
      const r = await 真开跑(scope, event)
      return r.ok
        ? { toast: 截(w.started(r.task.name), 40), patch: { ...按钮字段(w, true), hintText: '' } }
        : { toast: r.toast }
    },
  }
}

/** 新对话的第一句话：只说目标、手边有哪些工具、哪些事不能做；节奏和怎么处理由 AI 自己判断。
 *  明确写「你自己跑」：新对话里不要再开子代理。
 *  不再写「标题应该是…」：指令由插件直接投进新会话（见 投递指令），
 *  不需要模型再自己核对标题，那行只会让它在标题对不上时停下来。 */
export function 陪跑对话指令(任务名) {
  return [
    `三月七「开始运行 + AI 陪跑」：任务「${任务名}」已经由面板起来了，这个对话就是它的陪跑。目标：跟到任务结束，中途卡住或出错时自己判断怎么处理，结束后用一句人话汇报。不要开子代理、不要委派给别人。`,
    '',
    '能用上的东西（按需用）：',
    '- `python3 运行时/陪跑.py attach`：后台起。它跟着这次运行看日志和页面，能自愈的会自己动，判不了的写 `私人/介入记录/求助-*.md`（你不用再写一份）。',
    '- `python3 运行时/报告.py`：一句话状态 + 关键日志 + 当前画面的截图路径；需要时用 `read_image` 看它。',
    '- `python3 运行时/面板.py`：当前状态、日志尾巴。',
    '- `出问题怎么办.md`：各症状的预案。',
    '- `python3 运行时/操作.py <动作> --同意 "<用户原话>"`：会改状态的动作；动手前先问用户拿原话（`操作.py 状态` 只读，不用 `--同意`）。',
    '- `python3 运行时/介入.py 记 <id> "<看到什么、做了什么、结果>"` 写回记录；`介入.py 链接 <id>` 生成已脱敏的 issue 链接（提交由用户在浏览器点）。',
    '- `python3 运行时/跑任务.py <任务名> --来源 ai`：需要重跑时用，先跟用户说一声。',
    '',
    '什么时候看、看多频繁、要不要看图（视觉 token 最贵）、什么时候出手，都由你自己判断；用户会在对话里直接说，照他说的来。',
    '硬边界：不点同意/协议/支付、不扫码、不 kill -9；不代用户提交 issue；任务结束就收工，用一句人话汇报。',
  ].join('\n')
}

/** 新建对话失败要能事后查：原因写 runs/copilot.log，不靠猜。 */
function 记陪跑日志(行) {
  try {
    mkdirSync(RUNS, { recursive: true })
    appendFileSync(path.join(RUNS, 'copilot.log'), `${new Date().toISOString()} ${行}\n`)
  } catch { /* 日志写不了就算了 */ }
}

/** 新开一个普通对话给陪跑：低推理，只改这一个会话，不动全局默认。
 *  指令直接投进这个会话让它自己开跑（和 dsh-session-relay 建会话后一样），
 *  不放输入框、不要求用户切过去点发送；宿主没有这些服务时抛错。 */
async function 开陪跑对话(hostCtx, 任务名, 引擎 = {}) {
  const repo = findRepo()
  const registry = 引擎.registry ?? 取服务(hostCtx, 'workspaceRegistry')
  const controller = 引擎.controller ?? 取服务(hostCtx, 'sessionController')
  if (!controller?.create) throw new Error('sessionController 不可用')
  if (!registry) throw new Error('workspaceRegistry 不可用')
  记陪跑日志(`开始：repo=${repo?.dir}`)
  // 同一个仓库复用已有工作区；没有才新建，别每点一次就多一个。
  let ws = null
  try { ws = await registry.resolveByPath?.(repo.dir) } catch (e) { 记陪跑日志(`resolveByPath 失败：${e}`) }
  if (!ws && typeof registry.list === 'function') {
    ws = registry.list().find((w) => w.path === repo.dir) ?? null
  }
  if (!ws) ws = await registry.create(repo.dir)
  if (!ws?.id) throw new Error('工作区没就绪')
  记陪跑日志(`workspace=${ws.id}`)
  const created = await controller.create({ workspaceId: ws.id })
  记陪跑日志(`session=${created.sessionId}`)
  const found = await controller.resolveAgent(created.sessionId)
  const agent = found?.agent
  if (!agent) throw new Error('新会话没起来')
  // 标题让用户一眼认出来；失败不影响陪跑。先写标题再投指令：标题来源成 user 之后，
  // DSH 的自动标题（按第一条消息生成）就不会再覆盖它。
  const 标题 = `AI 陪跑 · ${任务名}`
  let 标题写好 = false
  try {
    await controller.rename?.({ sessionId: created.sessionId, title: 标题 })
    标题写好 = typeof controller.rename === 'function'
  } catch (e) { 记陪跑日志(`改标题失败：${e}`) }
  // 推理调到低；provider / model 跟随当前默认，读不到就用工作区这套。
  let base = {}
  try { base = 取服务(hostCtx, 'agentDefaultModel')?.currentSelection?.() ?? {} } catch { base = {} }
  const selection = {
    provider: base.provider ?? 'deepseek-official',
    model: base.model ?? 'deepseek-flash',
    reasoningEffort: 'low',
  }
  try {
    await 取服务(hostCtx, 'llm')?.resolveCallConfig?.(selection)   // 先校验，别让会话带着无效路由
    if (typeof controller.selectModel === 'function') {
      await controller.selectModel({ sessionId: created.sessionId, ...selection })
    } else {
      agent.model?.select?.(selection)
    }
  } catch {
    try { agent.model?.select?.(selection) } catch { /* 选不了就按默认强度跑 */ }
  }
  // 投递失败要单独标出来：会话已经建好，和「连会话都没建起来」不是一回事。
  let 投递错 = null
  try {
    const 投递 = await 投递指令(hostCtx, created.sessionId, 陪跑对话指令(任务名), 引擎)
    记陪跑日志(`投递：落盘=${投递.落盘}`)
  } catch (e) {
    记陪跑日志(`投递失败：${e?.stack ?? e}`)
    投递错 = e
  }
  // 第一个 rename 可能因为会话刚建好还没加载而失败；投递之后它一定活着，补一次。
  // 投递失败也补：至少用户能按标题找到那个会话。
  if (!标题写好) {
    try {
      await controller.rename?.({ sessionId: created.sessionId, title: 标题 })
      记陪跑日志('补改标题成功')
    } catch (e) { 记陪跑日志(`补改标题失败：${e}`) }
  }
  if (投递错) {
    const 错 = new Error(String(投递错?.message ?? 投递错))
    错.阶段 = '投递'
    throw 错
  }
  记陪跑日志(`完成：低推理=${selection.provider}/${selection.model}/${selection.reasoningEffort}`)
  return created.sessionId
}

export function apply(ctx) {
  // 新会话要用引擎服务（sessionController / workspaceRegistry）：用根 ctx，
  // 不用 dshGo 注入出来的那层，免得服务看不见。
  const hostCtx = ctx
  // 新对话要的服务用 inject 声明依赖：0.3 起 ctx.root 要 inject 才许摸，
  // 光靠 get() 不一定看得见。拿不到就一直空着，开陪跑时再报人话，不影响面板其它功能。
  const 引擎 = { controller: null, registry: null, sessions: null }
  ctx.inject(['sessionController', 'workspaceRegistry'], (c) => {
    引擎.controller = c.sessionController ?? null
    引擎.registry = c.workspaceRegistry ?? null
  })
  // 落盘确认用的服务单独声明：它要是没挂上，控制器/工作区照样能用，只是少了「落盘=？」。
  ctx.inject(['sessions'], (c) => { 引擎.sessions = c.sessions ?? null })
  ctx.inject(['dshGo'], (ctx) => {
    void 快照(true).catch(() => {})

    // 输入框上方的两个入口：一个胶囊，一个常驻状态条（点状态条也进面板）。
    ctx.dshGo.on('open', () => ({ open: 'panel:console' }))

    ctx.dshGo.strip('status', (scope, emit, caps) => {
      const w = words(caps)
      let stopped = false
      let 上次 = Date.now()
      const push = async (force = false) => {
        if (stopped) return
        if (!findRepo()) {
          emit({ text: 截(w.stripNoRepo), icon: 'warning', tone: 'bad' })
          return
        }
        const snap = await 快照(force)
        if (stopped) return
        emit(条文案(状态(snap, w), w))
      }
      void push()
      // 状态条固定 20 秒读一次（不做成设置）；点按钮会立刻刷。
      const hb = setInterval(() => {
        if (stopped) return
        if (Date.now() - 上次 < 20_000) return
        上次 = Date.now()
        void push()
      }, 5_000)
      // 点开始 / 停止 / 清理之后立刻刷一次，不等看门狗。
      const off = 订阅状态(() => {
        上次 = Date.now()
        void push(true)
      })
      return () => {
        stopped = true
        clearInterval(hb)
        off()
      }
    })

    /** 恢复登录态：先记住点了哪个，再由确认卡真正执行（会覆盖 profile 的 Cookies）。 */
    const 问确认 = (kind) => (scope) => {
      待确认.set(键(scope), { kind, at: Date.now() })
      return { refresh: true }
    }

    // 起控制台（不起就只复制地址）；hash 用来直接落到某一页，比如 #login。
    const 开控制台 = (scope, event, hash) => {
      const w = 语言(event)
      const repo = findRepo()
      if (!repo) return { toast: 截(w.noRepoShort, 40) }
      控制台启动中 = true
      控制台期望 = true
      控制台期望到 = Date.now() + 10_000
      const token = randomBytes(18).toString('base64url')
      return {
        pending: { label: 截(w.consoleStarting, 16), timeoutMs: 10_000 },
        result: async () => {
          控制台启动中 = false
          try {
            launchConsole({ repo: repo.dir, py: repo.py, logPath: path.join(RUNS, 'console.log'), token })
          } catch {
            控制台期望 = null
            return { toast: 截(w.webFail, 40), patch: 控制台字段(w, false) }
          }
          // 进程起来不等于端口在听；等它真的能打开再复制地址。
          if (!await 控制台就绪(token)) {
            控制台期望 = null
            stopConsole()
            return { toast: 截(w.webFail, 40), patch: 控制台字段(w, false) }
          }
          return {
            copy: `${CONSOLE_URL}?t=${encodeURIComponent(token)}${hash || ''}`,
            toast: 截(hash === '#login' ? w.loginOpened
              : hash === '#logs' ? w.logOpened : w.webOpened, 40),
            patch: 控制台字段(w, true),
          }
        },
      }
    }

    const 共用 = {
      refresh: () => {
        作废()
        return { refresh: true }
      },
      home: () => ({ open: 'panel:console' }),
      logs: () => ({ open: 'panel:logs' }),
      // 面板显示有限，给一份完整日志到剪贴板（bridge 的 copy 上限 8000 字）
      'log:copy': (scope, event) => {
        const w = 语言(event)
        const repo = findRepo()
        const t = repo ? tailTaskLog(repo.dir, 400) : { text: '' }
        if (!t.text) return { toast: 截(w.emptyLog, 40) }
        return { copy: t.text.slice(-7900), toast: 截(w.logCopied, 40) }
      },
      // 失败那一段（任务 + 码 + 日志 + 错误截图）：整段进剪贴板，用户自己决定发给谁。
      'log:copyAI': (scope, event) => {
        const w = 语言(event)
        const repo = findRepo()
        const 块 = repo ? aiBlock(repo.dir) : ''
        if (!块) return { toast: 截(w.logAiNone, 40) }
        return { copy: 块, toast: 截(w.logAiDone, 40) }
      },
      maint: () => ({ open: 'panel:maint' }),
      records: () => ({ open: 'panel:records' }),
      // 网页控制台开关：没开就起服务并把地址复制到剪贴板（桥只允许 https，
      // 本地 http 打不开浏览器）；已经在跑就再点一下关掉，不用记两个按钮。
      'console:toggle': (scope, event) => {
        const w = 语言(event)
        if (控制台启动中 && Date.now() < 控制台期望到) return { toast: 截(w.consoleBusy, 40) }
        控制台启动中 = false
        if (consolePid()) {
          const n = stopConsole()
          控制台期望 = false
          控制台期望到 = Date.now() + 5_000
          return {
            toast: 截(n ? w.consoleStopped : w.consoleNotRunning, 40),
            patch: 控制台字段(w, false),
          }
        }
        return 开控制台(scope, event, '')
      },
      // 登录页直达：QR、手机号/验证码、点图都在那一页，凭证不进对话。
      'console:login': (scope, event) => {
        const w = 语言(event)
        if (控制台启动中 && Date.now() < 控制台期望到) return { toast: 截(w.consoleBusy, 40) }
        控制台启动中 = false
        if (consolePid()) {
          // 控制台已经在跑：用落盘的访问码把登录页地址再复制一次，
          // 不要求用户先点「关控制台」再重开。
          const token = readConsoleToken()
          if (token) {
            return {
              copy: `${CONSOLE_URL}?t=${encodeURIComponent(token)}#login`,
              toast: 截(w.loginOpened, 40),
              patch: 控制台字段(w, true),
            }
          }
          return { toast: 截(w.consoleAlready, 40), patch: 控制台字段(w, true) }
        }
        return 开控制台(scope, event, '#login')
      },
      // 日志页直达：面板只给最近 10 行，全文在控制台的「日志」页。
      'console:logs': (scope, event) => {
        const w = 语言(event)
        if (控制台启动中 && Date.now() < 控制台期望到) return { toast: 截(w.consoleBusy, 40) }
        控制台启动中 = false
        if (consolePid()) {
          const token = readConsoleToken()
          if (token) {
            return {
              copy: `${CONSOLE_URL}?t=${encodeURIComponent(token)}#logs`,
              toast: 截(w.logOpened, 40),
              patch: 控制台字段(w, true),
            }
          }
          return { toast: 截(w.consoleAlready, 40), patch: 控制台字段(w, true) }
        }
        return 开控制台(scope, event, '#logs')
      },
      // 初次登录：把引导指令放进输入框（发不发送由用户决定）。
      'login:guide': (scope, event) => {
        const w = 语言(event)
        return { insert: w.loginGuideCmd, toast: 截(w.loginGuideDone, 40) }
      },
      // 仓库声明：点一行去 GitHub（https，桥允许；App 会先确认）。
      'repo:upstream': () => ({ link: REPO_UPSTREAM }),
      'repo:ours': () => ({ link: REPO_OURS }),
      // 关浏览器也要先问 flock：跑任务时关掉会毁掉这次会话（cookie 也来不及落盘）。
      'browser:close': (scope, event) => {
        const w = 语言(event)
        const repo = findRepo()
        if (!repo) return { toast: 截(w.noRepoShort, 40) }
        return {
          pending: { label: 截(w.checking, 16), timeoutMs: 15_000 },
          result: async () => {
            const snap = await 快照(true)
            if (snap?.run?.running) return { toast: 截(w.browserBusy, 40) }
            const n = closeTaggedBrowsers()
            return { toast: 截(n ? w.closedBrowser : w.noBrowser, 40) }
          },
        }
      },
      // 新用户第一站：体检。缺什么直接列出来，修复用仓库存好的命令。
      doctor: (scope, event) => {
        const w = 语言(event)
        const repo = findRepo()
        if (!repo) return { toast: 截(w.noRepoShort, 40) }
        return {
          pending: { label: 截(w.doctoring, 16), timeoutMs: 60_000 },
          result: async (signal) => {
            const r = await run(repo.py, [path.join(repo.dir, '运行时', '体检.py'), '--json'], {
              cwd: repo.dir, timeout: 55_000, signal,
            })
            let rows = []
            try {
              rows = JSON.parse(r.out).rows ?? []
            } catch {
              return { toast: 截(w.doctorErr, 40) }
            }
            const bad = rows.filter((x) => !x.ok)
            体检行 = bad.map((x) => ({
              title: x.id,
              subtitle: [x.detail, x.hint].filter(Boolean).join(' · '),
            }))
            作废()
            // 延迟结果只允许 insert/copy/toast/patch，不能带 refresh
            if (bad.length === 0) return { toast: 截(w.doctorOk, 40), patch: { doctorRows: 体检行 } }
            return {
              toast: 截(`${w.doctorFail(bad.length)}：${bad[0].id}`, 40),
              patch: { doctorRows: 体检行 },
            }
          },
        }
      },
      'set:power': (scope, event) => {
        const w = 语言(event)
        const repo = findRepo()
        if (!repo) return { toast: 截(w.noRepoShort, 40) }
        const 值 = writePowerMode(repo.dir, event?.value?.value === 'low' ? 'low' : 'standard')
        return {
          patch: { selPower: 值 },
          toast: 截(值 === 'low' ? w.powerLowToast : w.powerStdToast, 40),
        }
      },
      'copy:fix': (scope, event) => {
        const w = 语言(event)
        return { insert: w.setupCmd, toast: 截(w.copied, 40) }
      },
      'clean:status': 清理('status'),
      'clean:daily': 清理('daily'),
      'clean:image': 清理('image'),
      'clean:full': 清理('full'),
      'login:snapshot': 登录态操作('snapshot'),
      'ask:cleanRecords': 问确认('records'),
      'do:cleanRecords': (scope, event) => {
        const w = 语言(event)
        const armed = 确认中(scope)
        待确认.delete(键(scope))
        if (!armed || armed.kind !== 'records') return { toast: 截(w.nothingToDo, 40), refresh: true }
        if (!已确认(event)) return { toast: 截(w.cancelled, 40), refresh: true }
        const repo = findRepo()
        if (!repo) return { toast: 截(w.noRepoShort, 40) }
        return {
          pending: { label: 截(w.cleaning, 16), timeoutMs: 15_000 },
          result: async (signal) => {
            const r = await run(repo.py, [path.join(repo.dir, '运行时', '清理.py'), '--预设', '介入'], {
              cwd: repo.dir, timeout: 12_000, signal,
            })
            if (r.code !== 0) return { toast: 截(w.opFail, 40) }
            const n = (String(r.out).match(/已清理 (\d+) 个文件/) || [])[1]
            return { toast: 截(n ? `已清理 ${n} 个已处理的记录` : w.recordCleaned, 40) }
          },
        }
      },
      'ask:restore': 问确认('restore'),
      'do:restore': (scope, event) => {
        const w = 语言(event)
        const armed = 确认中(scope)
        待确认.delete(键(scope))
        if (!armed || armed.kind !== 'restore') return { toast: 截(w.nothingToDo, 40), refresh: true }
        if (!已确认(event)) return { toast: 截(w.cancelled, 40), refresh: true }
        return 登录态操作('restore')(scope, event)
      },
    }

    ctx.dshGo.panel('console', {
      view: (scope, caps) => consoleView(任务表(), caps, 配置(), 版本),
      data: (scope, emit, caps) => {
        let stopped = false
        const push = async () => {
          const data = await 控制台数据(scope, caps)
          if (!stopped) emit(data)
        }
        void push()
        const timer = setInterval(() => { void push() }, 15_000)
        return () => {
          stopped = true
          clearInterval(timer)
        }
      },
      actions: {
        ...共用,
        pick: (scope, event) => {
          const w = 语言(event)
          const t = 任务(event?.value?.no)
          if (!t) return { toast: w.noTask }
          if (t.lock) return { toast: 截(`${w.locked}: ${t.lock}`, 40) }
          picked.set(键(scope), t.no)
          return {
            patch: { selectedLabel: `${w.picked}${t.no} ${t.name}（${t.time}）` },
            toast: 截(`${w.selected}${t.no} ${t.name}`, 40),
          }
        },
        start: (scope, event) => 开跑(scope, event),
        // 一个按钮：有锁就停，没锁就开。锁在 /proc 里校验过，pid 复用的不算。
        'run:toggle': (scope, event) => {
          const w = 语言(event)
          const repo = findRepo()
          if (!repo) return { toast: 截(w.noRepoShort, 40) }
          const pid = readLockPid(repo.dir)
          if (pid) return 停任务(pid, w)
          return 开跑(scope, event)
        },
        // 开始运行 + AI 陪跑：同一个开关逻辑（在跑就是停），空闲时起任务并新开一个低推理对话。
        // 指令由插件直接投进新会话（followup），新会话自己开跑；不在当前对话里起子代理。
        'run:aiCopilot': (scope, event) => {
          const w = 语言(event)
          const repo = findRepo()
          if (!repo) return { toast: 截(w.noRepoShort, 40) }
          const pid = readLockPid(repo.dir)
          if (pid) return 停任务(pid, w)
          if (Date.now() - 点过开始 < 启动窗口) return { toast: 截(w.busy, 40) }
          const t = 任务(picked.get(键(scope)))
          if (!t) return { toast: 截(w.pickFirst, 40) }
          if (t.lock) return { toast: 截(`${w.locked}: ${t.lock}`, 40) }
          return {
            pending: { label: 截(w.checking, 16), timeoutMs: 20_000 },
            result: async () => {
              // 点按钮时没读到锁，不代表一定空闲：控制台刚起的任务可能正在写锁。
              // 这里再读一次，读到就按「停止」处理——别把停止变成「新开一个对话」。
              const late = readLockPid(repo.dir)
              if (late) return 停任务(late, w)
              const r = await 真开跑(scope, event)
              if (!r.ok) return { toast: r.toast }
              // 起进程成功 ≠ 任务真起来了（可能被锁/端口挡住）。等锁写进来再开对话，
              // 免得任务没跑起来却新开一个空对话。
              let 起来了 = false
              for (let i = 0; i < 10; i += 1) {
                await new Promise((ok) => setTimeout(ok, 200))
                if (readLockPid(repo.dir)) { 起来了 = true; break }
              }
              if (!起来了) return { toast: 截(w.startSlow, 40) }
              // 延迟结果只能带 insert/copy/toast/patch；不返回 refresh。
              // 开陪跑对话会顺手把指令投进去，用户不用切过去粘：标题和「在跑」在新会话里同时成立。
              try {
                await 开陪跑对话(hostCtx, r.task.name, 引擎)
                return { toast: 截(w.aiRunReady, 40), patch: { ...按钮字段(w, true), hintText: '' } }
              } catch (e) {
                记陪跑日志(`新建对话失败：${e?.stack ?? e}`)
                const why = String(e?.message ?? e).replace(/\s+/g, ' ').slice(0, 18)
                const 前缀 = e?.阶段 === '投递' ? w.aiRunNoSend : w.aiRunWhy
                return { toast: 截(`${前缀}${why}`, 40) }
              }
            },
          }
        },
        stop: (scope, event) => {
          const w = 语言(event)
          const repo = findRepo()
          const pid = repo ? readLockPid(repo.dir) : null
          if (!pid) return { toast: 截(w.notRunning, 40) }
          return 停任务(pid, w)
        },
      },
    })

    ctx.dshGo.panel('logs', {
      view: (scope, caps) => logView(caps),
      data: (scope, emit, caps) => {
        let stopped = false
        let last = null
        const push = () => {
          if (stopped) return
          const data = 日志数据(scope, caps)
          const key = JSON.stringify(data)   // 整份数据比，别漏了新加的 p1..p8
          if (key === last) return          // 没变化就不推，省电
          last = key
          emit(data)
        }
        push()
        const timer = setInterval(push, 1000)   // 实时；和网页控制台同一份日志
        return () => {
          stopped = true
          clearInterval(timer)
        }
      },
      actions: { ...共用 },
    })

    // 介入记录：陪跑写在本机（私人/介入记录/），这里只负责列出来；
    // 点一条 → 生成已脱敏的 GitHub issue 预填地址，提交这一步永远由人在浏览器里点。
    ctx.dshGo.panel('records', {
      view: (scope, caps) => recordsView(caps, 记录行(), Boolean(记录目录(findRepo()))),
      data: () => {},
      actions: {
        ...共用,
        'record:open': (scope, event) => {
          const w = 语言(event)
          const repo = findRepo()
          const id = String(event?.value?.id ?? event?.args?.id ?? '')
          if (!repo || !id) return { toast: 截(w.recordsNone, 40) }
          // 同步生成链接：link 效果不能在 pending 的延迟结果里返回（App 会丢掉），
          // 这一步只是读本地记录 + 拼 URL，几十毫秒，值得。
          try {
            const out = execFileSync(repo.py, [path.join(repo.dir, '运行时', '介入.py'), '链接', id], {
              cwd: repo.dir, timeout: 8_000, encoding: 'utf8',
            })
            const url = (String(out).match(/https:\/\/\S+/) || [])[0]
            if (!url) return { toast: 截(w.opFail, 40) }
            return { link: url, toast: 截(w.recordsOpened, 40) }
          } catch {
            return { toast: 截(w.opFail, 40) }
          }
        },
      },
    })

    ctx.dshGo.panel('maint', {
      view: (scope, caps) => maintView(caps, 确认中(scope)),
      data: (scope, emit, caps) => {
        let stopped = false
        const push = async () => {
          const data = await 维护数据(scope, caps)
          if (!stopped) emit(data)
        }
        void push()
        // 控制台可能在别处被开/关，维护页也按节奏对一下，不只在打开时读一次。
        const timer = setInterval(() => { void push() }, 15_000)
        return () => { stopped = true; clearInterval(timer) }
      },
      actions: { ...共用 },
    })
  })
}

/** 清理预设；结果回 toast，并把新的占用数字补进面板。 */
function 清理(preset) {
  return (scope, event) => {
    const w = 语言(event)
    return {
      pending: { label: 截(preset === 'status' ? w.checking : w.cleaning, 16), timeoutMs: 60_000 },
      result: async (signal) => {
        const repo = findRepo()
        if (!repo) return { toast: 截(w.noRepoShort, 40) }
        const args = [path.join(repo.dir, '运行时', '清理.py')]
        if (preset === 'status') args.push('--看')
        else args.push('--预设', { daily: '日常', image: '图片', full: '彻底' }[preset])
        const r = await run(repo.py, args, { cwd: repo.dir, timeout: 55_000, signal })
        作废()
        const snap = await 快照(true)
        const s = 状态(snap, w)
        if (r.code !== 0) return { toast: 截(`${w.opFail} ${w.clean}`, 40), patch: 文本组(s) }
        if (preset === 'status') {
          return { toast: 截(s.storageText, 40), patch: 文本组(s) }
        }
        const m = r.out.match(/合计释放\s*([\d.]+)MB/)
        const mb = m ? Number(m[1]) : 0
        const skipped = /跳过浏览器缓存/.test(r.out)
        let msg
        if (skipped) msg = `${w.cleaned} ${mb.toFixed(1)}MB（浏览器在跑，缓存跳过）`
        else if (mb > 0.05) msg = `${w.cleaned} ${mb.toFixed(1)}MB`
        else msg = w.nothingToClean
        return {
          toast: 截(msg, 40),
          patch: 文本组(s),
        }
      },
    }
  }
}

/** 登录态快照 / 恢复；在跑任务时都不做，恢复会写坏 cookie，快照可能拿到半截。 */
function 登录态操作(kind) {
  return (scope, event) => {
    const w = 语言(event)
    return {
      pending: { label: 截(kind === 'snapshot' ? w.snapshotting : w.restoring, 16), timeoutMs: 45_000 },
      result: async (signal) => {
        const repo = findRepo()
        if (!repo) return { toast: 截(w.noRepoShort, 40) }
        // 跑任务时恢复会把 cookie 写坏；快照也可能复制到正在写的库。
        const 现在 = await 快照(true)
        if (现在?.run?.running) {
          return { toast: 截(kind === 'restore' ? w.restoreBusy : w.snapshotBusy, 40) }
        }
        // 浏览器开着时 cookie 可能还在内存里；先让它正常退出落盘再快照。
        if (kind === 'snapshot' && taggedBrowserPids().length) {
          return { toast: 截(w.snapshotBrowserOpen, 40) }
        }
        const r = await run(repo.py, [path.join(repo.dir, '运行时', '登录态.py'), kind], {
          cwd: repo.dir, timeout: 40_000, signal,
        })
        作废()
        const snap = await 快照(true)
        const s = 状态(snap, w)
        if (r.code !== 0) return { toast: 截(`${w.opFail} ${kind === 'snapshot' ? w.snap : w.restore}`, 40), patch: 文本组(s) }
        // 命令成功不等于备份里真有登录态：cookie 可能还没落盘。
        if (kind === 'snapshot' && snap?.login?.backup !== true) {
          return { toast: 截(w.snapNoLogin, 40), patch: 文本组(s) }
        }
        return {
          toast: 截(kind === 'snapshot' ? w.snapDone : w.restoreDone, 40),
          patch: 文本组(s),
        }
      },
    }
  }
}
