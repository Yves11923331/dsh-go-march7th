// 和本仓库的 Python 脚本打交道：找仓库、找解释器、跑一次性命令、记任务状态。
// 插件目录是链接进 profile 的，删掉插件目录就没了，所以状态文件也放这里。
import { spawn } from 'node:child_process'
import {
  chmodSync, closeSync, existsSync, mkdirSync, openSync, readFileSync, readdirSync, readSync,
  renameSync, statSync, unlinkSync, writeFileSync,
} from 'node:fs'
import { homedir } from 'node:os'
import path from 'node:path'

const PLUGIN_ROOT = path.resolve(import.meta.dirname, '..')
export const RUNS = path.join(PLUGIN_ROOT, 'runs')
const TASKS_FILE = path.join(RUNS, 'tasks.json')
/** 控制台访问码落盘（0600）：控制台已在跑时，插件还要能重建带码的登录页地址。 */
const CONSOLE_TOKEN_FILE = path.join(RUNS, 'console.token')

/** 插件在 `<repo>/插件/dsh-go-march7th/`（lib 的上一级）：再往上两级就是仓库根。
 *  插件被软链进 profile 时 import.meta.dirname 仍是仓库里的真实路径，所以这条最可靠。
 *  从 npm 装到 profile 里时它推出来的不是仓库，会自然落到后面的通用候选。 */
function 插件所在仓库(pluginRoot) {
  return path.resolve(pluginRoot, '..', '..')
}

/** 找仓库的候选顺序。导出只为测试；正常调用不用传参。
 *  这里的选项都可注入，测试才能不碰真实用户目录。 */
export function 仓库候选({
  env = process.env,
  home = homedir(),
  cwd = process.cwd(),
  pluginRoot = PLUGIN_ROOT,
} = {}) {
  return [
    () => env.M7A_DIR,
    () => 插件所在仓库(pluginRoot),
    () => path.join(home, 'workspace', 'dsh-go-march7th'),
    () => cwd,
  ]
}

/** 找 dsh-go-march7th 仓库；找到后连带选一个能用的 Python。
 *  顺序：M7A_DIR → 插件位置推断 → 通用安装位置 → 当前目录。
 *  不写死任何用户名路径。 */
export function findRepo(选项 = {}) {
  const {
    env = process.env,
    home = homedir(),
    cwd = process.cwd(),
    pluginRoot = PLUGIN_ROOT,
  } = 选项
  for (const 取 of 仓库候选({ env, home, cwd, pluginRoot })) {
    let dir
    try {
      dir = 取()
    } catch {
      continue
    }
    if (typeof dir !== 'string' || dir === '') continue
    if (!existsSync(path.join(dir, '运行时', '跑任务.py'))) continue
    return { dir, py: pythonFor(dir, env, home) }
  }
  return null
}

function pythonFor(dir, env = process.env, home = homedir()) {
  const 候选 = [
    env.M7A_PYTHON,
    path.join(dir, '.venv', 'bin', 'python3'),
    path.join(home, '.venv-dsh-go-march7th', 'bin', 'python3'),
  ]
  for (const py of 候选) {
    if (typeof py === 'string' && py !== '' && existsSync(py)) return py
  }
  return 'python3'
}

/** 跑一次短命令（面板取数、清理、登录态），超时/中断都能收尾。 */
export function run(cmd, args, { cwd, timeout = 15000, signal, env } = {}) {
  return new Promise((resolve) => {
    let out = ''
    let err = ''
    let settled = false
    let timer = null
    const finish = (code, extra = {}) => {
      if (settled) return
      settled = true
      if (timer) clearTimeout(timer)
      resolve({ code, out, err, ...extra })
    }
    let child
    try {
      child = spawn(cmd, args, {
        cwd,
        env: { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8', ...env },
        stdio: ['ignore', 'pipe', 'pipe'],
      })
    } catch (e) {
      finish(-1, { error: String(e && e.message ? e.message : e) })
      return
    }
    child.stdout.on('data', (d) => { out += d.toString('utf8') })
    child.stderr.on('data', (d) => { err += d.toString('utf8') })
    child.on('error', (e) => finish(-1, { error: String(e && e.message ? e.message : e) }))
    child.on('close', (code) => finish(code ?? -1))
    timer = setTimeout(() => {
      try { child.kill('SIGTERM') } catch { /* 已经退了 */ }
      finish(124, { timedOut: true })
    }, timeout)
    if (signal) {
      if (signal.aborted) {
        try { child.kill('SIGTERM') } catch { /* 已经退了 */ }
        finish(130, { aborted: true })
      } else {
        signal.addEventListener('abort', () => {
          try { child.kill('SIGTERM') } catch { /* 已经退了 */ }
          finish(130, { aborted: true })
        }, { once: true })
      }
    }
  })
}

function readJson(file, fallback = null) {
  try {
    return JSON.parse(readFileSync(file, 'utf8'))
  } catch {
    return fallback
  }
}

function writeJson(file, value) {
  try {
    mkdirSync(path.dirname(file), { recursive: true })
    const tmp = `${file}.tmp`
    writeFileSync(tmp, JSON.stringify(value), 'utf8')
    renameSync(tmp, file)
    return true
  } catch {
    return false
  }
}

/** 访问码只让本用户读；控制台已在跑时，登录页地址靠它重建。 */
function writeConsoleToken(token) {
  try {
    mkdirSync(RUNS, { recursive: true })
    writeFileSync(CONSOLE_TOKEN_FILE, String(token), { mode: 0o600 })
    chmodSync(CONSOLE_TOKEN_FILE, 0o600)
    return true
  } catch {
    return false
  }
}

export function readConsoleToken() {
  try {
    return readFileSync(CONSOLE_TOKEN_FILE, 'utf8').trim()
  } catch {
    return ''
  }
}

function clearConsoleToken() {
  try {
    unlinkSync(CONSOLE_TOKEN_FILE)
  } catch {
    /* 没有就没有 */
  }
}

/**
 * 跑任务.py 用 flock 锁文件表示「正在跑」，里面写的是 pid。
 * 这里只拿 pid 做事（发 SIGTERM）；**在不在跑**由 面板.py 的 flock 判，
 * 不再靠文件内容猜——锁文件可能被截空，旧 pid 也可能被系统复用。
 * 读 /proc 的那一步可注入（第二个参数），测试用它代替真实 /proc。
 */
export function readLockPid(dir, 读命令 = 读进程命令) {
  let pid
  try {
    pid = Number.parseInt(readFileSync(path.join(dir, '运行时', '.运行锁'), 'utf8').trim(), 10)
  } catch {
    return null
  }
  if (!Number.isFinite(pid) || pid <= 0) return null
  try {
    const cmd = String(读命令(pid))
    return cmd.includes('跑任务.py') ? pid : null
  } catch {
    return null
  }
}

function 读进程命令(pid) {
  return readFileSync(`/proc/${pid}/cmdline`, 'utf8').replaceAll('\0', ' ')
}

function q(s) {
  return `'${String(s).replaceAll("'", `'\\''`)}'`
}

/** 起一个和引擎解绑的后台任务；立刻返回，任务跑几分钟到几十分钟。 */
export function launchTask({ repo, py, task, logPath }) {
  mkdirSync(RUNS, { recursive: true })
  const script = path.join(repo, '运行时', '跑任务.py')
  // 外壳只做两件事：把输出落到插件日志、把自己和引擎解绑。
  // 「谁在跑、跑的是哪个」由 跑任务.py 自己写 运行时/.当前任务.json，
  // 所以面板、AI、网页控制台起的任务看到的是同一份状态。
  const shell = [
    `exec >> ${q(logPath)} 2>&1`,
    `cd ${q(repo)}`,
    `${q(py)} ${q(script)} ${q(String(task.no))} --来源 panel`,
  ].join('\n')
  const child = spawn('bash', ['-c', shell], {
    cwd: repo,
    detached: true,
    stdio: 'ignore',
    env: { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' },
  })
  // spawn 失败是异步 error 事件；不接住会把整个引擎带崩。
  child.on('error', () => {})
  child.unref()
  pruneLogs()
  return { pid: child.pid }
}

/** 找带三月七 TAG 的 chrome（和 跑任务.py 用同一个标记），返回 pid 列表。 */
export function taggedBrowserPids() {
  const hits = []
  let names = []
  try { names = readdirSync('/proc') } catch { return hits }
  for (const name of names) {
    if (!/^\d+$/.test(name)) continue
    let cmd = ''
    try { cmd = readFileSync(`/proc/${name}/cmdline`, 'utf8').replaceAll('\0', ' ') } catch { continue }
    if (cmd.includes('--march-7th-assistant-sr-cloud-game')) hits.push(Number(name))
  }
  return hits
}

/** 扫码后正常关浏览器：SIGTERM 让它落盘 cookie；绝不能 kill -9。 */
export function closeTaggedBrowsers() {
  let n = 0
  for (const pid of taggedBrowserPids()) {
    try { process.kill(pid, 'SIGTERM'); n += 1 } catch { /* 已经退了 */ }
  }
  return n
}

/** 起网页控制台（扫码用）；它自己会一直跑，和任务互不影响。 */
export function launchConsole({ repo, py, logPath, token }) {
  mkdirSync(RUNS, { recursive: true })
  const script = path.join(repo, '运行时', '控制台.py')
  // 访问码走环境变量，不进 argv（ps / /proc/<pid>/cmdline 看不到），
  // 同时落一份 0600 的副本：控制台已经在跑时，插件还能重建登录页地址。
  if (token) writeConsoleToken(token)
  // 最后一步用 exec：bash 自己变成 python，开关关的时候拿到的是真进程，
  // 不会只剩一个 bash 壳、python 还在后台占着 8099。
  const wrapper = [
    `exec >> ${q(logPath)} 2>&1`,
    `cd ${q(repo)}`,
    `exec ${q(py)} ${q(script)}`,
  ].join('\n')
  const child = spawn('bash', ['-c', wrapper], {
    cwd: repo,
    detached: true,
    stdio: 'ignore',
    env: {
      ...process.env,
      PYTHONUNBUFFERED: '1',
      PYTHONIOENCODING: 'utf-8',
      ...(token ? { M7A_CONSOLE_TOKEN: token } : {}),
    },
  })
  child.on('error', () => {})
  child.unref()
  return child.pid
}

/** 只留最近 10 份外壳日志，多的真删掉——以前是清空成 0 字节，目录里越堆越多。 */
function pruneLogs() {
  try {
    const files = readdirSync(RUNS)
      .filter((n) => n.endsWith('.log'))
      .map((n) => {
        const p = path.join(RUNS, n)
        try { return { p, t: statSync(p).mtimeMs } } catch { return null }
      })
      .filter(Boolean)
      .sort((a, b) => b.t - a.t)
    for (const { p } of files.slice(10)) {
      try { unlinkSync(p) } catch { /* 删不掉就算了 */ }
    }
  } catch {
    /* 目录还不存在 */
  }
}

/** 网页控制台（控制台.py）的进程；重复点「开控制台」不该再起一个。 */
function consolePids() {
  const hits = []
  try {
    for (const name of readdirSync('/proc')) {
      if (!/^\d+$/.test(name)) continue
      let cmd = ''
      try { cmd = readFileSync(`/proc/${name}/cmdline`, 'utf8').replaceAll('\0', ' ') } catch { continue }
      if (cmd.includes('控制台.py')) hits.push(Number(name))
    }
  } catch { /* /proc 读不了就当没开 */ }
  return hits
}

export function consolePid() {
  return consolePids()[0] ?? null
}

/** 关控制台：把找到的进程都 SIGTERM（老版本起的可能同时有 bash 壳和 python）。 */
export function stopConsole() {
  let n = 0
  for (const pid of consolePids()) {
    try { process.kill(pid, 'SIGTERM'); n += 1 } catch { /* 已经退了 */ }
  }
  clearConsoleToken()
  return n
}

/** 任务表缓存。文件路径可注入（测试用临时文件，别动真实 runs/）。 */
export function tasksCache(file = TASKS_FILE) {
  const v = readJson(file, null)
  return Array.isArray(v) ? v : null
}

/** 任务表只能被非空数组覆盖：面板偶尔返回空表时，保留上一次能用的。 */
export function updateTasks(tasks, file = TASKS_FILE) {
  if (Array.isArray(tasks) && tasks.length > 0) return writeJson(file, tasks)
  return false
}


/** 功耗模式：standard = 超清（画质 0），low = 标清（画质 2）。 */
export function readPowerMode(repo) {
  try {
    const d = JSON.parse(readFileSync(path.join(repo, '运行时', '.功耗.json'), 'utf8'))
    return d.mode === 'low' ? 'low' : 'standard'
  } catch {
    return 'standard'
  }
}

export function writePowerMode(repo, mode) {
  const m = mode === 'low' ? 'low' : 'standard'
  try {
    const f = path.join(repo, '运行时', '.功耗.json')
    mkdirSync(path.dirname(f), { recursive: true })
    writeFileSync(f, `${JSON.stringify({ mode: m })}\n`, 'utf8')
  } catch {
    // 写不进去就让跑任务.py 按标准模式跑
  }
  return m
}

/** 失败日志里那段「发给 AI」的块：从标记行到文件末尾（块由 跑任务.py 贴在最后）。
 *  字面量和 `运行时/m7a/logs.py` 的 `发给AI标记` 一致，改一边要在两边同时改。 */
export const AI_MARK = '== 发给 AI'

/** 取不到就返回空串：调用方据此给一句「这段日志里没有失败块」。 */
export function aiBlock(repoDir) {
  const t = tailTaskLog(repoDir, 400)
  if (!t.text) return ''
  const lines = t.text.split('\n')
  const 起 = lines.findLastIndex((line) => line.startsWith(AI_MARK))
  return 起 < 0 ? '' : lines.slice(起).join('\n')
}

/** 和网页控制台「日志」页读同一份：运行时/日志 下最新的任务日志，兜底 控制台.log。
 *  只读尾部 64KB，避免把几十 MB 的日志拉进来；去 ANSI、截断超长行。 */
export function tailTaskLog(repoDir, maxLines = 12, limit = 64 * 1024) {
  const dir = path.join(repoDir, '运行时', '日志')
  let file = ''
  try {
    const logs = readdirSync(dir).filter((f) => f.endsWith('.log') && f !== '控制台.log')
    if (logs.length) {
      logs.sort((a, b) => statSync(path.join(dir, b)).mtimeMs - statSync(path.join(dir, a)).mtimeMs)
      file = path.join(dir, logs[0])
    } else {
      file = path.join(dir, '控制台.log')
    }
    const size = statSync(file).size
    const n = Math.min(size, limit)
    const buf = Buffer.alloc(n)
    const fd = openSync(file, 'r')
    try { readSync(fd, buf, 0, n, Math.max(0, size - limit)) } finally { closeSync(fd) }
    const text = buf.toString('utf8').replace(/\x1b\[[0-9;]*m/g, '')
    const lines = text.split(/\r?\n/).filter((x) => x.length)
      .slice(-maxLines)
      .map((x) => (x.length > 200 ? `${x.slice(0, 200)}…` : x))
    return { name: path.basename(file), lines, text: lines.join('\n') }
  } catch {
    // 没日志 / 目录读不到：形状要和成功时一致，调用方会直接取 lines.length
    return { name: '', lines: [], text: '' }
  }
}
