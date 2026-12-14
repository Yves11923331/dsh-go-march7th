// 从一层 ctx 上取服务。
//
// 为什么要单拎出来：Cordis 0.3 起 `ctx.root` 要先 `inject` 才许碰，读一下就会抛
// `cannot get property "root" without inject`。以前 `[ctx, ctx.root]` 这种数组字面量
// 会**立刻**求值，于是「新开对话」整条链路直接炸在取服务这一步。
//
// 规矩：一律 try/catch；`get()` 在没注入时也可能抛；拿不到就返回 undefined，让调用方报人话。
import { randomUUID } from 'node:crypto'

export function 取服务(ctx, name) {
  return 试(ctx, name) ?? 试(根(ctx), name)
}

function 试(ctx, name) {
  if (!ctx) return undefined
  try {
    const v = ctx.get?.(name)
    if (v) return v
  } catch { /* 未注入时 get 也会抛，接着看属性 */ }
  try {
    const v = ctx[name]
    if (v) return v
  } catch { /* 同上 */ }
  return undefined
}

function 根(ctx) {
  try {
    return ctx?.root
  } catch {
    return undefined
  }
}

/** 造一条用户消息。
 *
 * DSH 的 `createUserMessage` 只补 id / role，但这个插件不在 profile 的 node_modules 里，
 * `import '@deepseek-ai/dsh-llm'` 在仓库路径上解析不到，所以按同样的字段手写一份。
 */
export function 用户消息(文本) {
  return {
    id: randomUUID(),
    role: 'user',
    content: [{ type: 'text', text: String(文本 ?? '') }],
    source: { kind: 'user' },
  }
}

/** 把一条指令投进指定会话，并等它落盘。
 *
 * 这是 dsh-session-relay 的投递思路（它建会话后也是这么启动的）：
 *   resolveAgent → agent.followup（空闲 / 冷会话会被唤醒成新一轮） → sessions.flush。
 * 会话自己开始跑，就不依赖用户切过去点发送，也就不需要在指令里让模型核对标题。
 *
 * @returns {{ agent: object, 落盘: boolean }} 落盘只在拿到 sessions.flush 时才有意义。
 */
export async function 投递指令(ctx, sessionId, 文本, 引擎 = {}) {
  const controller = 引擎.controller ?? 取服务(ctx, 'sessionController')
  const sessions = 引擎.sessions ?? 取服务(ctx, 'sessions')
  const found = await controller?.resolveAgent?.(sessionId)
  const agent = found?.agent
  if (!agent) throw new Error('新会话没有可投递的 Agent')
  if (typeof agent.followup !== 'function') throw new Error('Agent 不支持 followup')
  agent.followup(用户消息(文本))
  let 落盘
  try {
    落盘 = typeof sessions?.flush === 'function' ? await sessions.flush(agent.session) : undefined
  } catch (e) {
    throw new Error(`指令没落盘：${e?.message ?? e}`)
  }
  return { agent, 落盘: 落盘 === true }
}
