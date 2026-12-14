// 面板视图：中英文案键一致、渲染不出 undefined、动作 id 都在 index.js 注册过。
// 纯字符串 / 纯对象检查：不装 App、不发请求。
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { WORDS, consoleView, logView, maintView, recordsView, words } from '../lib/view.js'

const 插件根 = path.resolve(import.meta.dirname, '..')
const index源码 = readFileSync(path.join(插件根, 'lib', 'index.js'), 'utf8')

const 任务表 = [
  { no: 1, name: '日常', time: '约 10 分钟', desc: '一条命令', lock: '' },
  { no: 6, name: '差分宇宙', time: '约 20 分钟', desc: '看账号解锁', lock: '没解锁' },
]

/** 递归收集视图里的动作 / 选项 / 确认 id。 */
function 收集动作(node, out = []) {
  if (!node || typeof node !== 'object') return out
  if (Array.isArray(node)) {
    for (const x of node) 收集动作(x, out)
    return out
  }
  if (typeof node.action === 'string') out.push(node.action)
  else if (node.action && typeof node.action.id === 'string') out.push(node.action.id)
  if (node.type === 'options' && typeof node.id === 'string') out.push(node.id)
  if (node.type === 'confirm' && typeof node.id === 'string') out.push(node.id)
  for (const 子 of ['children', 'items']) if (node[子]) 收集动作(node[子], out)
  return out
}

/** 一份覆盖各面板 / 各状态的视图样本。 */
function 视图样本() {
  return [
    consoleView(任务表, { locale: 'zh' }),
    consoleView(任务表, { locale: 'en' }),
    consoleView([], { locale: 'zh' }),
    consoleView([], { locale: 'en' }),
    consoleView([], { locale: 'zh' }, { ok: false, missing: ['浏览器', '驱动'] }),
    logView({ locale: 'zh' }),
    logView({ locale: 'en' }),
    maintView({ locale: 'zh' }),
    maintView({ locale: 'en', components: ['collapsible'] }, { kind: 'restore' }),
    maintView({ locale: 'en' }, { kind: 'records' }),
    recordsView({ locale: 'zh' }, [
      { title: '⚠ 日常', subtitle: 'x · 2 条事件', action: { id: 'record:open', args: { id: 'x' } } },
    ], true),
    recordsView({ locale: 'en' }, [], false),
  ]
}

test('中英文案键一一对应，值的类型也一样', () => {
  const zh = Object.keys(WORDS.zh).sort()
  const en = Object.keys(WORDS.en).sort()
  assert.deepEqual(zh, en)
  for (const 键 of zh) {
    assert.equal(typeof WORDS.zh[键], typeof WORDS.en[键], `键 ${键} 的类型不一致`)
  }
})

test('words：按 locale 选文案，缺省中文', () => {
  assert.equal(words({ locale: 'en' }), WORDS.en)
  assert.equal(words({ locale: 'en-US' }), WORDS.en)
  assert.equal(words({ locale: 'zh-CN' }), WORDS.zh)
  assert.equal(words({ locale: '' }), WORDS.zh)
  assert.equal(words(undefined), WORDS.zh)
  assert.equal(words({}), WORDS.zh)
})

test('视图里的动作 id 都能在 index.js 找到实现', () => {
  const ids = new Set(视图样本().flatMap((v) => 收集动作(v)))
  assert.ok(ids.size >= 15, `动作太少：${[...ids].join(',')}`)
  for (const id of ids) {
    assert.ok(index源码.includes(id), `index.js 里没有动作 ${id}`)
  }
})

test('两种语言渲染都没有 undefined / NaN', () => {
  for (const 视图 of 视图样本()) {
    const 文本 = JSON.stringify(视图)
    assert.ok(!文本.includes('undefined'), `渲染出 undefined：${文本.slice(0, 200)}`)
    assert.ok(!文本.includes('NaN'), `渲染出 NaN：${文本.slice(0, 200)}`)
  }
})

test('主控台：语言切换只换文案，结构不变', () => {
  const zh = consoleView(任务表, { locale: 'zh' })
  const en = consoleView(任务表, { locale: 'en' })
  assert.equal(zh.title, WORDS.zh.title)
  assert.equal(en.title, WORDS.en.title)
  assert.deepEqual(收集动作(zh), 收集动作(en))
  assert.equal(zh.children.length, en.children.length)
})

test('主控台：有任务表时列出任务、带锁的标「跑不了」', () => {
  const 文本 = JSON.stringify(consoleView(任务表, { locale: 'zh' }))
  assert.ok(!文本.includes(WORDS.zh.loading))
  assert.ok(文本.includes('1 日常'))
  assert.ok(文本.includes('6 差分宇宙'))
  assert.ok(文本.includes(WORDS.zh.locked))
  assert.ok(收集动作(consoleView(任务表, { locale: 'zh' })).includes('run:toggle'))
})

test('主控台：任务表为空时给「刷新」和加载提示，不给开始按钮', () => {
  const v = consoleView([], { locale: 'zh' })
  const 文本 = JSON.stringify(v)
  assert.ok(文本.includes(WORDS.zh.loading))
  assert.deepEqual(收集动作(v), ['refresh'])
})

test('主控台：配置不全时换成「还差什么」向导', () => {
  const v = consoleView([], { locale: 'zh' }, { ok: false, missing: ['浏览器', '驱动'] })
  assert.equal(v.children[0].type, 'callout')
  assert.equal(v.children[1].text, `${WORDS.zh.setupKeys}浏览器、驱动`)
  const ids = 收集动作(v)
  assert.deepEqual(ids, ['doctor', 'copy:fix', 'refresh'])
  assert.ok(JSON.stringify(v).includes(WORDS.zh.setupCmd))
})

test('维护：支持折叠时才用 collapsible，否则退回 stack 分组', () => {
  const 折叠 = JSON.stringify(maintView({ locale: 'zh', components: ['collapsible'] }))
  assert.ok(折叠.includes('"collapsible"'))
  const 平铺 = JSON.stringify(maintView({ locale: 'zh' }))
  assert.ok(!平铺.includes('"collapsible"'))
  assert.ok(平铺.includes(WORDS.zh.groupClean))
})

test('维护：只有点了「恢复」才出现确认卡', () => {
  const 无 = maintView({ locale: 'zh' })
  assert.ok(!收集动作(无).includes('do:restore'))
  const 有 = maintView({ locale: 'zh' }, { kind: 'restore' })
  assert.ok(收集动作(有).includes('do:restore'))
  assert.ok(JSON.stringify(有).includes(WORDS.zh.restoreConfirmHint))
  const 记录 = maintView({ locale: 'zh' }, { kind: 'records' })
  assert.ok(收集动作(记录).includes('do:cleanRecords'))
})

test('日志页：绑定 data.logName / data.p1，动作齐全', () => {
  const v = logView({ locale: 'zh' })
  const 文本 = JSON.stringify(v)
  assert.ok(文本.includes('data.logName'))
  assert.ok(文本.includes('data.p1'))
  // 面板里的 text 不可选中，「复制」只能做成列表行；只留一行「失败信息」，别叠第二行。
  assert.deepEqual(收集动作(v),
    ['log:copyAI', 'refresh', 'console:logs', 'log:copy', 'home'])
  const 行 = v.children.find((c) => c.type === 'list').items
  assert.deepEqual(行.map((x) => x.action), ['log:copyAI'])
  assert.ok(行[0].title && 行[0].subtitle)
})

test('版本行：只在主控台画一处，值来自插件的 package.json', () => {
  const 包 = JSON.parse(readFileSync(path.join(插件根, 'package.json'), 'utf8'))
  const 主控台 = consoleView(任务表, { locale: 'zh' }, { ok: true, missing: [] }, 包.version)
  assert.ok(JSON.stringify(主控台).includes(`v${包.version}`))
  // 别的面板不重复写版本号：一个号只留一处，改版时不用满仓库同步。
  for (const 视图 of [logView({ locale: 'zh' }), maintView({ locale: 'zh' }), recordsView({ locale: 'zh' }, [], true)]) {
    assert.ok(!JSON.stringify(视图).includes(`v${包.version}`), `不该出现版本行：${视图.title}`)
  }
  // index.js 里读版本的路径必须指向插件自己的 package.json（lib/../package.json）。
  assert.ok(index源码.includes("new URL('../package.json', import.meta.url)"),
    'index.js 不再从插件 package.json 读版本号')
  // 读不到版本号时整行不画：宁可没有，也不要一个光秃秃的「版本」。
  assert.ok(!JSON.stringify(consoleView(任务表, { locale: 'zh' }, { ok: true, missing: [] }, ''))
    .includes(WORDS.zh.version))
})

test('主页：未备份的红色提示行只留一个绑定，内容由数据决定', () => {
  const v = consoleView(任务表, { locale: 'zh' })
  const 列表 = v.children.filter((c) => c.type === 'list')
    .find((c) => JSON.stringify(c.items) === JSON.stringify({ $: 'data.backupHint' }))
  assert.ok(列表, '主控台没有绑定 data.backupHint 的提示行')
  assert.deepEqual(收集动作(列表), [])   // 点按走数据里的 action，不在视图里写死
})

test('介入记录：空、没目录、有记录三种样子', () => {
  const 空 = JSON.stringify(recordsView({ locale: 'zh' }, [], true))
  assert.ok(空.includes(WORDS.zh.recordsEmpty))
  assert.ok(!空.includes(WORDS.zh.recordsNone))
  const 没目录 = JSON.stringify(recordsView({ locale: 'zh' }, [], false))
  assert.ok(没目录.includes(WORDS.zh.recordsNone))
  const 有 = recordsView({ locale: 'en' }, [{ title: 't', subtitle: 's', action: { id: 'record:open', args: { id: 'a' } } }], true)
  assert.ok(JSON.stringify(有).includes(WORDS.en.recordsTitle))
  assert.ok(收集动作(有).includes('record:open'))
})
