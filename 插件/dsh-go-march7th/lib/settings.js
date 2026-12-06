// 面板里的设置：看门狗节奏、AI 巡检间隔和目标。落在 runs/settings.json，
// 改完立即生效——状态条每 5 秒看一眼文件，变了就按新间隔走。
import path from 'node:path'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { RUNS } from './repo.js'

const FILE = path.join(RUNS, 'settings.json')

export const 默认 = Object.freeze({
  /** 状态条多久刷新一次（秒），15 ~ 3600。 */
  watchdogSec: 20,
  /** AI 巡检间隔（秒），0 = 不用；引擎定时任务最小 1 分钟。 */
  patrolSec: 0,
  /** 巡检消息投哪儿：this_session / new_once / new。 */
  patrolTarget: 'new_once',
})

/** 允许的范围；面板给档位，AI 或手改文件可以填任意值。 */
export const 范围 = Object.freeze({ watchdogSec: [15, 3600], patrolSec: [0, 86400] })

function 夹紧(k, v) {
  const [lo, hi] = 范围[k]
  const n = Math.round(Number(v))
  if (!Number.isFinite(n)) return 默认[k]
  return Math.min(hi, Math.max(lo, n))
}

export function 读设置() {
  let raw = {}
  try {
    raw = JSON.parse(readFileSync(FILE, 'utf8'))
  } catch {
    raw = {}
  }
  const 目标 = ['this_session', 'new_once', 'new'].includes(raw.patrolTarget)
    ? raw.patrolTarget
    : 默认.patrolTarget
  // 旧版按分钟存 patrolMin；读的时候迁到 patrolSec，写回时只保留新字段。
  const 旧秒 = Number.isFinite(Number(raw.patrolMin)) ? Math.round(Number(raw.patrolMin) * 60) : undefined
  return {
    watchdogSec: 夹紧('watchdogSec', raw.watchdogSec ?? 默认.watchdogSec),
    patrolSec: 夹紧('patrolSec', raw.patrolSec ?? 旧秒 ?? 默认.patrolSec),
    patrolTarget: 目标,
  }
}

export function 写设置(patch) {
  const 新 = 读设置()
  for (const k of Object.keys(patch)) {
    if (!(k in 新)) continue
    新[k] = k === 'patrolTarget' ? patch[k] : 夹紧(k, patch[k])
  }
  const 存 = { watchdogSec: 新.watchdogSec, patrolSec: 新.patrolSec, patrolTarget: 新.patrolTarget }
  try {
    mkdirSync(RUNS, { recursive: true })
    writeFileSync(FILE, `${JSON.stringify(存, null, 1)}\n`, 'utf8')
  } catch {
    return 新
  }
  return 新
}

/** 秒 → 「20 秒 / 5 分钟 / 1 小时」，给面板显示用。 */
export function 人类间隔(sec) {
  if (sec < 60) return `${sec} 秒`
  if (sec < 3600) return `${Math.round(sec / 60)} 分钟`
  return `${Math.round(sec / 36) / 100} 小时`.replace('.0', '')
}
