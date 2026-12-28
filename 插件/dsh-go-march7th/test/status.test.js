// 状态合成：在跑 / 启动中 / 上次结果 / 登录态 / 配置缺失 / 陪跑求助。
// 全部用构造快照，不跑 Python、不读真实仓库（快照里带 repo 指向临时目录）。
import { after, test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, rmSync, unlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import {
  作废, 存储文案, 截, 时间差, 登录文案, 结果文案, 条文案, 状态,
} from '../lib/status.js'
import { words } from '../lib/view.js'

const w = words({ locale: 'zh' })
const 待删 = []

function 临时目录(前缀 = 'm7a-status-') {
  const dir = mkdtempSync(path.join(tmpdir(), 前缀))
  待删.push(dir)
  return dir
}

after(() => {
  for (const dir of 待删) rmSync(dir, { recursive: true, force: true })
})

/** 一个空仓库目录：状态() 找 `.陪跑.json` 时只会看快照指向的这里。 */
const repoDir = (() => {
  const dir = 临时目录()
  mkdirSync(path.join(dir, '运行时'), { recursive: true })
  return dir
})()

const 秒 = (偏移 = 0) => Math.floor(Date.now() / 1000) + 偏移

/** 面板.py 输出的一份最小快照；测试只需要关心被测字段。 */
function 快照(extra = {}) {
  return {
    ok: true,
    repo: repoDir,
    config: { ok: true, missing: [] },
    run: { running: false, pid: null, name: null, startedAt: null, source: null },
    last: null,
    login: { profile: true, backup: true, backup_exists: true },
    storage: { shotsMB: 1.5, cacheMB: 2 },
    attention: '',
    ...extra,
  }
}

test('空闲：已登录 + 没跑过 → 空闲 / 首次运行建议', () => {
  const s = 状态(快照(), w)
  assert.equal(s.running, false)
  assert.equal(s.starting, false)
  assert.equal(s.statusText, w.idle)
  assert.equal(s.lastText, w.none)
  assert.equal(s.hintKind, '')
  assert.equal(s.hintText, w.hintFirstRun)
  assert.equal(s.loginText, w.loggedInBackup)
  assert.equal(s.backupText, w.backupOk)
  assert.equal(条文案(s, w).icon, 'robot')
})

test('登录了没备份：主页给红色提示行，灰字建议不再重复同一句', () => {
  const s = 状态(快照({ login: { profile: true, backup: false, backup_exists: false } }), w)
  assert.equal(s.backupText, w.backupNone)
  assert.equal(s.backupHint.length, 1)
  assert.equal(s.backupHint[0].tone, 'bad')
  assert.equal(s.backupHint[0].action, 'maint')       // 点一下直接去「维护」快照
  assert.equal(s.backupHint[0].title, w.backupWarn)
  assert.equal(s.backupHint[0].subtitle, w.hintSnapshot)
  assert.equal(s.hintText, '')
})

test('有备份：没有红色提示行', () => {
  assert.deepEqual(状态(快照(), w).backupHint, [])
})

test('在跑：名字和分钟数来自面板快照', () => {
  const snap = 快照({
    run: { running: true, pid: 4242, name: '清体力', startedAt: 秒(-125), source: 'panel' },
    attention: 'running',
  })
  const s = 状态(snap, w)
  assert.equal(s.running, true)
  assert.equal(s.starting, false)
  assert.equal(s.pid, 4242)
  assert.equal(s.source, 'panel')
  assert.equal(s.taskName, '清体力')
  assert.equal(s.mins, 2)
  assert.equal(s.hintKind, '')
  assert.equal(s.hintText, '')
  assert.equal(s.statusText, `${w.running} · 清体力 2${w.minute}`)
  const 条 = 条文案(s, w)
  assert.equal(条.icon, 'running')
  assert.equal(条.tone, 'info')
  assert.ok(条.text.startsWith(w.stripRun))
})

test('启动中：点过开始但锁还没写出来，按在跑显示', async () => {
  // 最近启动是模块级状态：用带 query 的独立实例，别污染其它用例。
  const 独立 = await import('../lib/status.js?start-window=1')
  独立.记启动({ no: 6, name: '差分宇宙' })
  const s = 独立.状态(快照(), w)
  assert.equal(s.running, true)
  assert.equal(s.starting, true)
  assert.equal(s.taskName, '差分宇宙')
  assert.equal(s.mins, 0)
  assert.equal(s.lastText, w.none)
  assert.ok(s.statusText.includes('差分宇宙'))

  // 这一轮的结果写回来之后，启动窗口让位给「上次结果」。
  const s2 = 独立.状态(快照({ last: { no: 6, name: '差分宇宙', code: 0, at: 秒(0) } }), w)
  assert.equal(s2.running, false)
  assert.equal(s2.starting, false)
  assert.equal(s2.statusText, w.idle)
  assert.ok(s2.lastText.includes(w.ok))
})

test('旧 exit 4 但之后页面确认过登录：不提示扫码', () => {
  // 真实踩过的坑：登录成功后，登录之前留下的 exit 4 一直把状态条钉在「待扫码」。
  const snap = 快照({
    last: { no: 1, name: '日常', code: 4, at: 秒(-300) },
    login: { profile: true, backup: true, backup_exists: true, verified_at: 秒(-60) },
    attention: 'login',
  })
  const s = 状态(snap, w)
  assert.equal(s.loggedIn, true)
  assert.equal(s.hintKind, '')
  assert.equal(s.hintText, '')
  assert.ok(!s.hintText.includes('扫码'))
  const 条 = 条文案(s, w)
  assert.equal(条.icon, 'robot')
  assert.equal(条.text, 截(w.stripIdle, 24))
  assert.ok(s.lastText.includes(w.relogged))
})

test('本地还有旧 cookie，但页面刚要求重新登录：显示登录已失效', () => {
  // 旧凭证看着还在，服务端已经不认了：别把“有 cookie”当成“已登录”。
  const snap = 快照({
    last: { no: 1, name: '日常', code: 4, at: 秒(-60) },
    login: { profile: true, backup: true, backup_exists: true, verified_at: 秒(-3600) },
    attention: 'login',
  })
  const s = 状态(snap, w)
  assert.equal(s.hintKind, 'login')
  assert.equal(s.hintText, w.hintLoginStale)
  assert.equal(s.loggedIn, false)
  assert.equal(s.loginText, w.loginStale)
  assert.equal(s.loginTone, 'bad')
  assert.equal(条文案(s, w).icon, 'qr')
})

test('登录 cookie 已过期：即使没有新任务，也提示重新登录', () => {
  const snap = 快照({
    login: { profile: true, backup: true, backup_exists: true,
      profile_login_expires: 秒(-60), backup_login_expires: 秒(-60) },
  })
  const s = 状态(snap, w)
  assert.equal(s.hintKind, 'login')
  assert.equal(s.hintText, w.hintLoginStale)
  assert.equal(s.loginText, w.loginStale)
})

test('正常续期不会把已备份误判为旧，包括相差 135 秒和多日', () => {
  const t = 秒(365 * 86400)
  for (const gap of [60, 61, 135, 86400, 65 * 86400]) {
    const s = 状态(快照({ login: { profile: true, backup: true, backup_exists: true,
      profile_login_expires: t, backup_login_expires: t - gap } }), w)
    assert.equal(s.loginText, w.loggedInBackup)
    assert.equal(s.backupText, w.backupOk)
    assert.deepEqual(s.backupHint, [])
  }
})

test('已确认重新登录，早于这次登录的备份即使到期时间相同也提示快照', () => {
  const t = 秒(365 * 86400)
  const snap = 快照({
    login: { profile: true, backup: true, backup_exists: true,
      profile_login_expires: t, backup_login_expires: t, backup_before_login: true },
  })
  const s = 状态(snap, w)
  assert.equal(s.loginText, w.loggedInStaleBackup)
  assert.equal(s.loginTone, 'warn')
  assert.equal(s.backupText, w.backupOld)
  assert.equal(s.backupHint.length, 1)
  assert.equal(s.backupHint[0].title, w.backupWarnOld)
})

test('过期、读不出、空备份分别提示；登录失效时不建议覆盖备份', () => {
  const login = { profile: true, backup: true, backup_exists: true, backup_login_expires: 秒(-1) }
  const expired = 状态(快照({ login }), w)
  assert.equal(expired.loginText, w.loggedInExpiredBackup)
  assert.equal(expired.backupText, w.backupExpired)
  assert.equal(expired.backupHint[0].title, w.backupWarnExpired)
  const unknown = 状态(快照({ login: { ...login, backup: null } }), w)
  assert.equal(unknown.loginText, w.loggedInUnknownBackup)
  assert.equal(unknown.backupText, w.unknown)
  assert.deepEqual(unknown.backupHint, [])
  assert.equal(状态(快照({ login: { ...login, backup: false } }), w).backupText, w.backupNone)
  assert.deepEqual(状态(快照({ login, last: { code: 4, at: 秒() } }), w).backupHint, [])
})

test('备份跟上最新登录后不再提示旧备份', () => {
  const t = 秒(3600 * 24 * 365)
  const snap = 快照({
    login: { profile: true, backup: true, backup_exists: true,
      profile_login_expires: t, backup_login_expires: t },
  })
  const s = 状态(snap, w)
  assert.equal(s.loginText, w.loggedInBackup)
  assert.equal(s.backupText, w.backupOk)
  assert.deepEqual(s.backupHint, [])
})

test('日志尾巴说 login，但已经登录：同样不提示扫码', () => {
  const s = 状态(快照({ attention: 'login' }), w)
  assert.equal(s.hintKind, '')
  assert.equal(条文案(s, w).icon, 'robot')
})

test('没登录：直接提示扫码（不用等下次跑任务）', () => {
  const s = 状态(快照({ login: { profile: false, backup: false, backup_exists: false } }), w)
  assert.equal(s.hintKind, 'login')
  assert.equal(s.hintText, w.hintLogin)
  assert.equal(s.loginText, w.loggedOut)
  assert.equal(s.loginTone, 'bad')
  const 条 = 条文案(s, w)
  assert.equal(条.icon, 'qr')
  assert.equal(条.tone, 'warn')
  assert.equal(条.text, 截(w.stripScan, 24))
})

test('旧 exit 4 + 没登录：提示扫码', () => {
  const snap = 快照({
    login: { profile: false, backup: false, backup_exists: false },
    last: { no: 1, name: '日常', code: 4, at: 秒(-60) },
    attention: 'login',
  })
  assert.equal(状态(snap, w).hintKind, 'login')
})

test('exit 5 停在协议：待确认协议，且不提示扫码', () => {
  const snap = 快照({ last: { no: 1, name: '日常', code: 5, at: 秒(-60) } })
  const s = 状态(snap, w)
  assert.equal(s.hintKind, 'consent')
  assert.equal(s.hintText, w.hintConsent)
  assert.ok(s.lastText.includes(w.needConsent))
  const 条 = 条文案(s, w)
  assert.equal(条.tone, 'warn')
  assert.equal(条.text, 截(w.stripConsent, 24))
})

test('exit 3 没跑起来：提示看日志', () => {
  const snap = 快照({ last: { no: 1, name: '日常', code: 3, at: 秒(-60) } })
  const s = 状态(snap, w)
  assert.equal(s.hintKind, 'fail')
  assert.equal(s.hintText, w.hintFail)
  assert.ok(s.lastText.includes(w.failed))
  assert.equal(条文案(s, w).text, 截(w.stripFail, 24))
})

test('attention=consent（没有 last）也走协议提示', () => {
  const s = 状态(快照({ attention: 'consent' }), w)
  assert.equal(s.hintKind, 'consent')
})

test('超时 / 中断：只影响「上次结果」，不抢提示', () => {
  const 超时 = 状态(快照({ last: { no: 1, name: '日常', code: 124, at: 秒(-60) } }), w)
  assert.equal(超时.hintKind, '')
  assert.ok(超时.lastText.includes(w.timeout))

  const 中断 = 状态(快照({ last: { no: 1, name: '日常', code: 130, at: 秒(-60) } }), w)
  assert.equal(中断.hintKind, '')
  assert.ok(中断.lastText.includes(w.interrupted))
})

test('配置缺失压过其它提示（在跑 / 失败 / 未登录都让位）', () => {
  const 缺 = ['三月七目录（路径不对）', 'chromedriver', '浏览器']
  const snap = 快照({
    config: { ok: false, missing: 缺 },
    run: { running: true, pid: 1, name: '日常', startedAt: 秒(-60), source: 'panel' },
    last: { no: 1, name: '日常', code: 3, at: 秒(-60) },
    login: { profile: false, backup: false, backup_exists: false },
  })
  const s = 状态(snap, w)
  assert.equal(s.配置好, false)
  assert.deepEqual(s.配置缺, 缺)
  assert.equal(s.hintKind, 'setup')
  assert.equal(s.hintText, w.hintSetup)
  // 「（路径不对）」只是给人看的后缀，状态行里去掉；超过两项折成「等 N 项」。
  assert.equal(s.statusText, `${w.needSetup} · 三月七目录、chromedriver 等 3 项`)
  const 条 = 条文案(s, w)
  assert.equal(条.tone, 'warn')
  assert.equal(条.text, 截(w.stripSetup, 24))
})

test('配置缺失：两项时直接列出来，不加「等 N 项」', () => {
  const s = 状态(快照({ config: { ok: false, missing: ['浏览器', '驱动'] } }), w)
  assert.equal(s.statusText, `${w.needSetup} · 浏览器、驱动`)
})

test('配置缺失：没有 missing 明细时状态行不出现空列表', () => {
  const s = 状态(快照({ config: { ok: false, missing: [] } }), w)
  assert.equal(s.statusText, `${w.needSetup} · 0`)
})

test('陪跑需介入：读的是快照里的仓库，hint=help', () => {
  const dir = 临时目录('m7a-help-')
  mkdirSync(path.join(dir, '运行时'), { recursive: true })
  const 标记 = path.join(dir, '运行时', '.陪跑.json')
  writeFileSync(标记, JSON.stringify({ 状态: '需介入', 更新: 秒(0) }), 'utf8')
  try {
    const s = 状态(快照({ repo: dir, run: { running: true, pid: 1, name: '日常', startedAt: 秒(-60) } }), w)
    assert.equal(s.hintKind, 'help')
    assert.equal(s.hintText, w.hintHelp)
    assert.equal(条文案(s, w).tone, 'warn')
    assert.equal(条文案(s, w).text, 截(w.stripHelp, 24))
  } finally {
    unlinkSync(标记)
  }
  assert.equal(状态(快照({ repo: dir }), w).hintKind, '')
})

test('陪跑需介入：只认快照仓库，不认别的目录', () => {
  const 有标记 = 临时目录('m7a-help-a-')
  const 快照仓库 = 临时目录('m7a-help-b-')
  mkdirSync(path.join(有标记, '运行时'), { recursive: true })
  writeFileSync(path.join(有标记, '运行时', '.陪跑.json'),
    JSON.stringify({ 状态: '需介入', 更新: 秒(0) }), 'utf8')
  // 快照指向没有标记的仓库：即使别处有求助标记也不该提示。
  assert.equal(状态(快照({ repo: 快照仓库 }), w).hintKind, '')
})

test('陪跑标记过期（10 分钟没更新）就当结束', () => {
  const dir = 临时目录('m7a-help-old-')
  mkdirSync(path.join(dir, '运行时'), { recursive: true })
  const 标记 = path.join(dir, '运行时', '.陪跑.json')
  writeFileSync(标记, JSON.stringify({ 状态: '需介入', 更新: 秒(-3600) }), 'utf8')
  assert.equal(状态(快照({ repo: dir }), w).hintKind, '')
})

test('无人接管时 help 压过「在跑」', () => {
  const dir = 临时目录('m7a-help-run-')
  mkdirSync(path.join(dir, '运行时'), { recursive: true })
  const 标记 = path.join(dir, '运行时', '.陪跑.json')
  writeFileSync(标记, JSON.stringify({ 状态: '需介入', 更新: 秒(-60) }), 'utf8')
  try {
    const s = 状态(快照({ repo: dir, run: { running: true, pid: 9, name: '日常', startedAt: 秒(-60) } }), w)
    assert.equal(s.hintKind, 'help')
    assert.equal(s.running, true)
  } finally {
    unlinkSync(标记)
  }
})

test('面板读不出来：空闲 + 读失败，不误报在跑', () => {
  const s = 状态({ ok: false, error: 'boom', repo: repoDir }, w)
  assert.equal(s.running, false)
  assert.equal(s.statusText, `${w.idle} · ${w.readFail}`)
  assert.equal(s.lastText, w.none)
  assert.equal(s.hintKind, '')
})

test('结果文案：各退出码的固定译法', () => {
  const 表 = [
    [0, w.ok], [3, w.failed], [4, w.needLogin], [5, w.needConsent], [124, w.timeout],
    [130, w.interrupted], [143, w.interrupted], [-15, w.interrupted], [-2, w.interrupted],
    [241, w.interrupted],
  ]
  for (const [code, 期望] of 表) assert.equal(结果文案(code, w), 期望, `code=${code}`)
  assert.equal(结果文案(42, w), `${w.exitCode} 42`)
  // 读不到退出码 ≠ 「退出码 NaN」
  assert.equal(结果文案(undefined, w), w.unknown)
  assert.equal(结果文案(NaN, w), w.unknown)
  assert.equal(结果文案(null, w), w.unknown)
})

test('登录文案：三种登录态 + 读不出来', () => {
  assert.equal(登录文案({ login: { profile: true, backup: true } }, w), w.loggedInBackup)
  assert.equal(登录文案({ login: { profile: true, backup: false } }, w), w.loggedInNoBackup)
  assert.equal(登录文案({ login: { profile: false, backup: true } }, w), w.loggedOut)
  assert.equal(登录文案({ login: {} }, w), w.unknown)
  assert.equal(登录文案({}, w), w.unknown)
  assert.equal(登录文案(null, w), w.unknown)
})

test('登录态用颜色说话：已登录不上色', () => {
  assert.equal(状态(快照(), w).loginTone, '')
  assert.equal(状态(快照({ login: { profile: null, backup: false } }), w).loginTone, 'warn')
  assert.equal(状态(快照({ login: { profile: false, backup: false } }), w).loginTone, 'bad')
})

test('时间差：刚刚 / 分钟 / 小时 / 天，坏时间不吐 NaN', () => {
  assert.equal(时间差(秒(0), w), w.justNow)
  assert.equal(时间差(秒(-5 * 60), w), `5${w.minAgo}`)
  assert.equal(时间差(秒(-2 * 3600), w), `2${w.hourAgo}`)
  assert.equal(时间差(秒(-3 * 86400), w), `3${w.dayAgo}`)
  // 未来时间（时钟回拨）也算刚刚，不能出现负数或 NaN。
  assert.equal(时间差(秒(600), w), w.justNow)
  assert.equal(时间差(undefined, w), w.justNow)
  assert.equal(时间差(null, w), w.justNow)
  assert.equal(时间差('abc', w), w.justNow)
})

test('存储文案：缺字段不显示 undefined', () => {
  assert.equal(存储文案({}, w), '—')
  assert.equal(存储文案({ storage: { shotsMB: 1.5, cacheMB: 2 } }, w),
    `${w.shots} 1.5MB · ${w.cache} 2MB`)
  assert.equal(存储文案({ storage: {} }, w), `${w.shots} 0MB · ${w.cache} 0MB`)
})

test('截：超长按字符截断并加省略号，长度不超过上限', () => {
  assert.equal(截('短', 10), '短')
  const 长 = 截('一二三四五六七八九十', 5)
  assert.equal([...长].length, 5)
  assert.ok(长.endsWith('…'))
  assert.equal(截(undefined, 5), '')
})

test('作废只清 TTL，不抛错', () => {
  assert.doesNotThrow(() => 作废())
})
