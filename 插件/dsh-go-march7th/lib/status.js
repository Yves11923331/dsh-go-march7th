// 状态链：跑没在跑、上次结果、要不要提示——只在这里算一遍。
//
// 以前状态条、主控台、维护各算一遍「谁在跑」，口径还不一样：
// 状态条看锁文件内容、面板看 /proc、维护又看别的，锁文件被截空时
// 状态条说「空闲」而任务其实在跑。现在真相只有一个：
//   在不在跑 → 运行时/面板.py 用 flock 判（run.running）
//   跑的是哪个 → 插件自己写的 runs/state.json
//   跑完什么结果 → 跑任务.py 外壳写的 runs/result.json
import path from 'node:path'
import { readFileSync } from 'node:fs'
import { findRepo, run, tasksCache, updateTasks } from './repo.js'

/** 面板最多 15 秒刷一次，快照留 10 秒，三个面板共用一次 Python。 */
const TTL = 10_000
const 启动窗口 = 120_000

let 缓存 = { at: 0, value: null, inflight: null }
/** 插件刚点了开始的任务：flock 出现前用它显示名字，窗口过后作废。 */
let 最近启动 = null
let TASKS = tasksCache()
let TASKS_KEY = TASKS ? JSON.stringify(TASKS) : ''
const 订阅 = new Set()

/** 一份快照给状态条 / 主控台 / 日志 / 维护共用；force 会等掉正在取的那次再重取。 */
export async function 快照(force = false) {
  if (force && 缓存.inflight) {
    try { await 缓存.inflight } catch { /* 上一次失败也照样重取 */ }
  }
  if (!force && 缓存.value && Date.now() - 缓存.at < TTL) return 缓存.value
  if (缓存.inflight) return 缓存.inflight
  const p = (async () => {
    try {
      const repo = findRepo()
      if (!repo) return { ok: false, error: 'no-repo' }
      const r = await run(repo.py, [path.join(repo.dir, '运行时', '面板.py')], {
        cwd: repo.dir, timeout: 12_000,
      })
      let v
      try {
        v = JSON.parse(r.out)
      } catch {
        v = { ok: false, error: (r.err || r.out || '面板.py 没有输出').slice(-160) }
      }
      if (v && v.ok && Array.isArray(v.tasks)) 记住任务(v.tasks)
      return v
    } finally {
      缓存.inflight = null
    }
  })()
  缓存.inflight = p
  const v = await p
  缓存.value = v
  缓存.at = Date.now()
  return v
}

/** 点「开始」之后立刻记一笔，状态条不用等仓库那边写完文件。 */
export function 记启动(task) {
  最近启动 = { at: Date.now(), no: task.no, name: task.name }
}

/** 最近一次快照里的配置状况：缺哪些键（面板顶上的「还差几项」靠它）。 */
export function 配置() {
  const v = 缓存.value
  const missing = Array.isArray(v?.config?.missing) ? v.config.missing : []
  return { ok: v?.config?.ok !== false, missing }
}

/** 丢掉 TTL，让下一次取数真的去读。 */
export function 作废() {
  缓存.at = 0
}

function 记住任务(tasks) {
  const key = JSON.stringify(tasks)
  TASKS = tasks
  if (key !== TASKS_KEY) {
    TASKS_KEY = key
    updateTasks(tasks)
  }
}

export function 任务表() {
  return Array.isArray(TASKS) ? TASKS : []
}

export function 任务(no) {
  return 任务表().find((t) => t.no === Number(no)) ?? null
}

export function 键(scope) {
  return typeof scope?.sessionId === 'string' && scope.sessionId !== '' ? scope.sessionId : 'default'
}

/** 动作（开始/停止/清理）之后手动叫醒状态条，不用等它下一个 20 秒。 */
export function 订阅状态(fn) {
  订阅.add(fn)
  return () => 订阅.delete(fn)
}

export function 唤醒() {
  for (const fn of [...订阅]) {
    try { fn() } catch { /* 单个订阅坏了不影响别的 */ }
  }
}

export function 截(s, n = 24) {
  const chars = [...String(s ?? '')]
  return chars.length > n ? `${chars.slice(0, n - 1).join('')}…` : chars.join('')
}

export function 时间差(ts, w) {
  // at 是秒（int(time.time())）；缺失 / 空串 / 非数字 / 未来时间（时钟回拨）都按「刚刚」，
  // 以前会算成 NaN，显示「NaN 天前」。
  const 秒 = Number(ts)
  if (!Number.isFinite(秒) || 秒 <= 0) return w.justNow
  const min = Math.floor((Date.now() - 秒 * 1000) / 60000)
  if (min < 1) return w.justNow
  if (min < 60) return `${min}${w.minAgo}`
  const h = Math.floor(min / 60)
  if (h < 24) return `${h}${w.hourAgo}`
  return `${Math.floor(h / 24)}${w.dayAgo}`
}

export function 结果文案(code, w) {
  // 读不到退出码（旧状态文件 / 字段缺失）不是「退出码 NaN」。
  if (!Number.isFinite(code)) return w.unknown
  switch (code) {
    case 0: return w.ok
    case 3: return w.failed
    case 4: return w.needLogin
    case 5: return w.needConsent
    case 124: return w.timeout
    // 信号退出：Python 里是 -15/-2，经 shell 会变成 241；旧状态文件也可能留着 -15。
    case -15:
    case -2:
    case 130:
    case 143:
    case 241: return w.interrupted
    default: return `${w.exitCode} ${code}`
  }
}

/**
 * 登录态不是「cookie 文件里有没有名字」这么简单：
 * 页面检查过（verified_at）的时间比最后一次「需要登录」（exit 4）新，才算真的登录过；
 * 到期时间会自动续期，只能与当前时间比较。备份是否早于本轮登录由运行时确认。
 * 只有本地有凭证但页面刚刚要过登录时，显示「登录已失效」，不再硬说已登录。
 */
function 登录事实(snap) {
  const l = snap?.login ?? {}
  const last = snap?.last && Number.isFinite(Number(snap.last.code)) ? snap.last : null
  const 有凭证 = l.profile === true
  const verifiedAt = Number(l.verified_at) || 0
  const lastAt = last ? Number(last.at) || 0 : 0
  const 凭证过期 = 有凭证 && Number(l.profile_login_expires) > 0
    && Number(l.profile_login_expires) <= Math.floor(Date.now() / 1000)
  const 登录失败未刷新 = Boolean(有凭证 && last && last.code === 4 && verifiedAt <= lastAt)
  const 失效 = 有凭证 && (登录失败未刷新 || 凭证过期)
  const 已登录 = 有凭证 && !失效
  const 重新登录 = Boolean(有凭证 && last && last.code === 4 && verifiedAt > lastAt)
  const bExp = Number(l.backup_login_expires) || 0
  const 备份过期 = l.backup === true && bExp > 0 && bExp <= Math.floor(Date.now() / 1000)
  const 备份旧 = l.backup === true && l.backup_before_login === true
  const 需快照 = 已登录 && (l.backup === false || 备份旧 || 备份过期)
  return { 有凭证, 未登录: l.profile === false, 失效, 已登录, 重新登录,
    备份旧, 备份过期, 需快照, verifiedAt, lastAt }
}

export function 登录文案(snap, w) {
  const l = snap?.login ?? {}
  const f = 登录事实(snap)
  if (f.失效) return w.loginStale
  if (l.profile === true) {
    if (l.backup === false) return w.loggedInNoBackup
    if (l.backup !== true) return w.loggedInUnknownBackup
    if (f.备份过期) return w.loggedInExpiredBackup
    if (f.备份旧) return w.loggedInStaleBackup
    return w.loggedInBackup
  }
  if (l.profile === false) return w.loggedOut
  return w.unknown
}

export function 存储文案(snap, w) {
  const s = snap?.storage
  if (!s) return '—'
  const mb = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0)
  return `${w.shots} ${mb(s.shotsMB)}MB · ${w.cache} ${mb(s.cacheMB)}MB`
}

/**
 * 把快照（面板.py 汇的仓库状态）合成一份「现在是什么状况」。
 * 所有面板和状态条都吃这一份，口径不会再分叉。
 *
 * 在不在跑、跑的是哪个都来自仓库那一份 .当前任务.json，
 * 插件只额外记一个「我刚点了开始」的窗口，用来盖住 flock 出现前的一两秒。
 */
export function 状态(snap, w) {
  const run = snap?.run ?? {}
  const last = snap?.last && Number.isFinite(snap.last.code) ? snap.last : null
  // 登录态是「现在」的事实；last / attention 只是过去某次运行留下的证据。
  // 两者冲突时以现在为准，否则登录成功后旧的 exit 4 会一直把状态条钉在「待扫码登录」。
  const 登录 = snap?.login ?? {}
  const 事实 = 登录事实(snap)
  const 已登录 = 事实.已登录
  const 未登录 = 登录.profile === false
  const 起 = 最近启动
  const 起内 = Boolean(起) && Date.now() - 起.at < 启动窗口
  // 结果时间是秒（int(time.time())），比较也取秒，别被毫秒截断骗成「还没结束」。
  const 起秒 = 起 ? Math.floor(起.at / 1000) : 0
  const 起后已有结果 = Boolean(last && 起 && last.at >= 起秒)
  const 启动中 = !run.running && 起内 && !起后已有结果
  const running = Boolean(run.running) || 启动中

  const 文件开始 = Number(run.startedAt) * 1000 || 0
  const startedAt = run.running ? (文件开始 || (起内 ? 起.at : 0)) : (启动中 ? 起.at : 0)
  const 名 = run.running
    ? (run.name || (起内 ? 起.name : '') || w.task)
    : (启动中 ? 起.name : w.task)
  const mins = running && startedAt ? Math.floor((Date.now() - startedAt) / 60000) : 0

  const 配置缺 = Array.isArray(snap?.config?.missing) ? snap.config.missing : []
  const 配置好 = snap?.config?.ok !== false
  const lastTask = last ? 任务(last.no) : null
  // 结果算不算「这一轮」的：插件刚点过开始，就只认开始之后写的那条。
  const 结果新鲜 = last && (!起 || last.at >= 起秒)

  let hintKind = ''
  if (!配置好) hintKind = 'setup'
  else if (!running) {
    if (结果新鲜) {
      if (last.code === 5) hintKind = 'consent'
      // 除非之后页面又确认过登录（verified_at 更新），否则 exit 4 就是当前失效的证据。
      else if (last.code === 4 && !已登录) hintKind = 'login'
      else if (last.code === 3) hintKind = 'fail'
    }
    if (!hintKind && snap?.attention === 'consent') hintKind = 'consent'
    // 日志尾巴里的「需要扫码」同样可能是登录前的旧消息，已登录就跳过。
    if (!hintKind && snap?.attention === 'login' && !已登录) hintKind = 'login'
    // 现在确实没有登录凭证：直接提示扫码，不用等下一次跑任务再发现。
    // 放在协议/失败之后，避免把更具体的「待确认协议」「上次没跑起来」挤掉。
    if (!hintKind && (未登录 || 事实.失效)) hintKind = 'login'
  }
  // 兜底：任何路径都不许让「待扫码」压过已经确认的登录态。
  if (hintKind === 'login' && 已登录) hintKind = ''
  // 陪跑卡住比「在跑」更该被看见：状态条变黄，点开有求助简报。
  if (陪跑需介入(snap)) hintKind = 'help'

  // 登录了却没备份 / 备份旧了：主页单独一条红色提示（点它去「维护」快照）。
  const 需快照 = 事实.需快照

  return {
    running,
    starting: 启动中,
    配置好,
    配置缺,
    pid: run.pid ?? null,
    source: run.source ?? '',
    taskName: 名,
    mins,
    hintKind,
    // 给条文案() 再挡一道：已登录时 login hint 永远不显示。
    loggedIn: 已登录,
    statusText: !配置好
      ? `${w.needSetup} · ${缺项(配置缺)}`
      : (running
        ? `${w.running} · ${名}${mins ? ` ${mins}${w.minute}` : ''}`
        : (snap && snap.ok === false ? `${w.idle} · ${w.readFail}` : w.idle)),
    lastText: last
      ? `${lastTask ? `${lastTask.no} ${lastTask.name}` : `#${last.no}`} · ${结果文案(last.code, w)} · ${时间差(last.at, w)}${事实.重新登录 ? w.relogged : ''}`
      : w.none,
    hintText: 建议文案(snap, { w, running, hintKind, last, 需快照, 登录失效: 事实.失效 }),
    // 没备份/备份旧了走红色提示行，不再混在灰字里：颜色能看见，点一下就去「维护」。
    backupHint: 需快照
      ? [{ title: 事实.备份过期 ? w.backupWarnExpired : 事实.备份旧 ? w.backupWarnOld : w.backupWarn,
          subtitle: w.hintSnapshot, tone: 'bad', action: 'maint' }]
      : [],
    loginText: 登录文案(snap, w),
    // 登录态用颜色说话：没登录/已失效红；备份缺失或旧了黄；其它按原来。
    loginTone: (未登录 || 事实.失效) ? 'bad'
      : (需快照 || 登录.backup !== true) ? 'warn'
        : (登录.profile === true ? '' : 'warn'),
    storageText: 存储文案(snap, w),
    backupText: 登录.backup === false ? w.backupNone : 登录.backup !== true ? w.unknown
      : 事实.备份过期 ? w.backupExpired : 事实.备份旧 ? w.backupOld : w.backupOk,
    logName: snap?.log?.name ?? '',
  }
}

/**
 * 面板上那行灰字建议：新用户最常卡的三步按顺序给。
 * 配置 → 协议/扫码/失败 → 登录后没快照 → 还没跑过。
 */
function 建议文案(snap, ctx) {
  const w = ctx.w
  if (ctx.hintKind) {
    return {
      consent: w.hintConsent,
      login: ctx.登录失效 ? w.hintLoginStale : w.hintLogin,
      fail: w.hintFail, setup: w.hintSetup,
      help: w.hintHelp,
    }[ctx.hintKind] ?? ''
  }
  if (ctx.running) return ''
  // 已登录但没备份/备份旧了：这条建议由主页的红色提示行承担，灰字里不再重复一遍。
  if (ctx.需快照) return ''
  if (!ctx.last && snap?.config?.ok !== false) return w.hintFirstRun
  return ''
}

/** 陪跑写下的求助标记：10 分钟没更新就当它已经结束。
 *  仓库取自快照（`snap.repo` 就是 面板.py 读的那一份所在的仓库），
 *  不再自己 `findRepo()`：否则状态说 A 仓库、求助标记却读了 B 仓库。 */
function 陪跑需介入(snap) {
  const dir = typeof snap?.repo === 'string' && snap.repo !== '' ? snap.repo : (findRepo()?.dir ?? '')
  if (!dir) return false
  try {
    const d = JSON.parse(readFileSync(path.join(dir, '运行时', '.陪跑.json'), 'utf8'))
    const 更新 = Number(d?.更新)
    return d?.状态 === '需介入' && Number.isFinite(更新) && Date.now() / 1000 - 更新 < 600
  } catch {
    return false
  }
}

/** 「还差哪几项」：最多列两个，多的折成「等 N 项」。 */
function 缺项(list) {
  const 名 = list.map((x) => String(x).replace(/（路径不对）$/, ''))
  if (名.length === 0) return '0'
  const 前 = 名.slice(0, 2).join('、')
  return 名.length > 2 ? `${前} 等 ${名.length} 项` : 前
}

/** 状态条那一行（≤24 字）：未配置 → 在跑 → 待处理 → 空闲。 */
export function 条文案(s, w) {
  if (!s.配置好) return { text: 截(w.stripSetup, 24), icon: 'warning', tone: 'warn' }
  if (s.hintKind === 'help') return { text: 截(w.stripHelp, 24), icon: 'warning', tone: 'warn' }
  if (s.running) {
    const tail = s.mins ? ` · ${s.mins}${w.minute}` : ''
    return { text: 截(`${w.stripRun}${s.taskName}${tail}`, 24), icon: 'running', tone: 'info' }
  }
  if (s.hintKind === 'consent') return { text: 截(w.stripConsent, 24), icon: 'warning', tone: 'warn' }
  // 登录态是现在的事实：已登录就不显示「待扫码」，哪怕还留着旧结果（状态() 也会先挡一道）。
  if (s.hintKind === 'login' && !s.loggedIn) return { text: 截(w.stripScan, 24), icon: 'qr', tone: 'warn' }
  if (s.hintKind === 'fail') return { text: 截(w.stripFail, 24), icon: 'warning', tone: 'warn' }
  return { text: 截(w.stripIdle, 24), icon: 'robot' }
}
