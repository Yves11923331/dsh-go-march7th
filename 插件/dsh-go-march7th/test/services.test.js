// 取服务：Cordis 0.3 的 `ctx.root` 要 inject 才许碰，读一下就抛。
// 这条链路以前用数组字面量提前求值，结果「开始运行 + AI 陪跑」整条炸掉。
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { 取服务, 用户消息, 投递指令 } from '../lib/services.js'
import { 陪跑对话指令 } from '../lib/index.js'

test('取服务：get() 能拿到就不碰 root', () => {
  const ctx = {
    get(name) {
      assert.notEqual(name, 'root', '不该去摸 root')
      return name === 'workspaceRegistry' ? { id: 'w1' } : undefined
    },
  }
  assert.deepEqual(取服务(ctx, 'workspaceRegistry'), { id: 'w1' })
  assert.equal(取服务(ctx, 'sessionController'), undefined)
})

test('取服务：root 抛错也只返回 undefined，不把调用方带崩', () => {
  const ctx = {
    get() {
      throw new Error('cannot get property "x" without inject')
    },
    get root() {
      throw new Error('cannot get property "root" without inject')
    },
  }
  assert.equal(取服务(ctx, 'sessionController'), undefined)
})

test('取服务：属性上直接挂的服务也能取到', () => {
  const service = { create: () => {} }
  assert.equal(取服务({ sessionController: service }, 'sessionController'), service)
})

test('index.js 不许再把 ctx.root 放进字面量里提前求值', () => {
  const 源码 = readFileSync(new URL('../lib/index.js', import.meta.url), 'utf8')
  assert.ok(!源码.includes('ctx?.root'), 'index.js 又在直接读 ctx.root 了')
})

test('用户消息：字段和 DSH 的 createUserMessage 一致', () => {
  const m = 用户消息('你好')
  assert.equal(m.role, 'user')
  assert.deepEqual(m.source, { kind: 'user' })
  assert.deepEqual(m.content, [{ type: 'text', text: '你好' }])
  assert.match(m.id, /^[0-9a-f-]{36}$/)
  assert.notEqual(用户消息('你好').id, m.id, '每条消息都要有自己的 id')
})

test('投递指令：followup 进目标会话，再 flush 等落盘', async () => {
  const calls = []
  const agent = {
    session: { id: 's1' },
    followup(m) { calls.push(['followup', m]) },
  }
  const controller = { resolveAgent: async (id) => { calls.push(['resolve', id]); return { agent } } }
  const sessions = { flush: async (s) => { calls.push(['flush', s.id]); return true } }
  const r = await 投递指令({}, 's1', '干活', { controller, sessions })
  assert.equal(r.落盘, true)
  assert.deepEqual(calls.map((c) => c[0]), ['resolve', 'followup', 'flush'])
  assert.equal(calls[1][1].content[0].text, '干活')
  assert.equal(calls[1][1].source.kind, 'user')
})

test('投递指令：没有 Agent 就报错，不静默丢消息', async () => {
  await assert.rejects(
    投递指令({}, 's1', '干活', { controller: { resolveAgent: async () => ({ error: new Error('cold') }) } }),
    /没有可投递的 Agent/,
  )
})

test('投递指令：flush 抛错时说明「没落盘」，调用方能区分阶段', async () => {
  const agent = { session: {}, followup() {} }
  await assert.rejects(
    投递指令({}, 's1', '干活', {
      controller: { resolveAgent: async () => ({ agent }) },
      sessions: { flush: async () => { throw new Error('disk full') } },
    }),
    /指令没落盘：disk full/,
  )
})

test('陪跑指令不再让模型核对标题，指令由插件投递', () => {
  const 源码 = readFileSync(new URL('../lib/index.js', import.meta.url), 'utf8')
  assert.ok(!源码.includes('这个对话的标题应该是'), '不该再让模型自己核对标题')
  assert.ok(源码.includes('投递指令('), '开陪跑对话要把指令投进新会话')
  assert.ok(!/insert:\s*指令/.test(源码), '指令不该再塞回当前输入框')
})

test('陪跑指令：只给目标、工具和边界，节奏由 AI 自己判断', () => {
  const 指令 = 陪跑对话指令('日常')
  assert.ok(指令.includes('任务「日常」'), '任务名要写进指令')
  for (const 工具 of ['运行时/陪跑.py attach', '运行时/报告.py', 'read_image', '运行时/面板.py',
    '出问题怎么办.md', '运行时/操作.py', '运行时/介入.py', '运行时/跑任务.py']) {
    assert.ok(指令.includes(工具), `工具没告诉 AI：${工具}`)
  }
  assert.ok(指令.includes('都由你自己判断'), '节奏/看不看画面要交给 AI 判断')
  assert.ok(指令.includes('用户会在对话里直接说'), '用户可以在对话里改')
  assert.ok(!指令.includes('每 30 秒'), '不该再写死间隔')
  assert.ok(!指令.includes('必须 `read_image`'), '不该再写死必看条件')
  assert.ok(指令.includes('不点同意/协议/支付'), '硬边界不能少')
})
