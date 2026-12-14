// 仓库定位 / 锁文件 / 功耗模式 / 日志尾巴 / 任务表缓存。
// 全部落在临时目录：不读真实仓库，也不往插件的 runs/ 里写东西。
import { after, test } from 'node:test'
import assert from 'node:assert/strict'
import {
  existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, utimesSync, writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import {
  AI_MARK, aiBlock, findRepo, readLockPid, readPowerMode, tailTaskLog, tasksCache, updateTasks,
  writePowerMode, 仓库候选,
} from '../lib/repo.js'

const 待删 = []

function 临时目录(前缀 = 'm7a-repo-') {
  const dir = mkdtempSync(path.join(tmpdir(), 前缀))
  待删.push(dir)
  return dir
}

after(() => {
  for (const dir of 待删) rmSync(dir, { recursive: true, force: true })
})

/** 造一个「看起来像仓库」的目录：只要有 运行时/跑任务.py 就算。 */
function 造仓库(dir) {
  mkdirSync(path.join(dir, '运行时'), { recursive: true })
  writeFileSync(path.join(dir, '运行时', '跑任务.py'), '# stub\n', 'utf8')
  return dir
}

/** 模拟插件安装位置：<repo>/插件/dsh-go-march7th。 */
function 造插件根(repo) {
  const 根 = path.join(repo, '插件', 'dsh-go-march7th')
  mkdirSync(path.join(根, 'lib'), { recursive: true })
  return 根
}

/** 造一份任务日志：<repo>/运行时/日志/1209-1200-routine.log */
function 写日志(repo, 内容) {
  const 目录 = path.join(repo, '运行时', '日志')
  mkdirSync(目录, { recursive: true })
  writeFileSync(path.join(目录, '1209-1200-routine.log'), 内容, 'utf8')
}

test('aiBlock：从「发给 AI」标记行复制到末尾，没有标记就空串', () => {
  const repo = 造仓库(临时目录())
  写日志(repo, [
    '跑起来了', '错误截图已保存: /tmp/x/error.png', '== 浏览器已关闭 ==',
    '== 发给 AI（整段复制）==', '任务「日常」异常结束（码 1）。先看日志末尾。',
    '日志: /tmp/x/1209-1200-routine.log', '截图: /tmp/x/error.png', '',
  ].join('\n'))
  const 块 = aiBlock(repo)
  assert.ok(块.startsWith(AI_MARK))
  assert.ok(块.includes('错误截图已保存') === false)   // 只要块本身，不带前面的日志
  assert.ok(块.trimEnd().endsWith('截图: /tmp/x/error.png'))
})

test('aiBlock：成功日志里没有块', () => {
  const repo = 造仓库(临时目录())
  写日志(repo, '== 任务 日常 结束：成功 ==\n日志: /tmp/x/a.log\n')
  assert.equal(aiBlock(repo), '')
})

test('仓库候选：固定四步，不写死任何用户名路径', () => {
  const 候选 = 仓库候选({
    env: {},
    home: path.join('/home', 'someone'),
    cwd: path.join('/tmp', 'somewhere'),
    pluginRoot: path.join('/tmp', 'repo', '插件', 'dsh-go-march7th'),
  })
  assert.equal(候选.length, 4)
  const 值 = 候选.map((取) => 取())
  assert.deepEqual(值, [
    undefined,
    path.join('/tmp', 'repo'),                                        // 插件位置往上两级
    path.join('/home', 'someone', 'workspace', 'dsh-go-march7th'),    // 通用安装位置
    path.join('/tmp', 'somewhere'),                                   // 最后才是当前目录
  ])
  // 候选全都来自注入的参数：没有任何写死的个人主目录
  const 字符串候选 = 值.filter((v) => typeof v === 'string')
  assert.ok(字符串候选.every((v) => v.startsWith('/tmp') || v.startsWith('/home/someone')))
})

test('findRepo：M7A_DIR → 插件位置 → ~/workspace → cwd 依次回退', () => {
  const base = 临时目录()
  const envRepo = 造仓库(path.join(base, 'env-repo'))
  const 插件根 = 造插件根(造仓库(base))            // 插件位置推断出 base 自己
  const home = path.join(base, 'home')
  const homeRepo = 造仓库(path.join(home, 'workspace', 'dsh-go-march7th'))
  const cwdRepo = 造仓库(path.join(base, 'cwd'))
  const 别处插件根 = path.join(base, '孤零零', '插件', 'dsh-go-march7th')
  mkdirSync(别处插件根, { recursive: true })       // 往上两级不是仓库

  // 1. 环境变量最优先
  assert.equal(findRepo({ env: { M7A_DIR: envRepo }, home, cwd: cwdRepo, pluginRoot: 插件根 }).dir, envRepo)
  // 2. M7A_DIR 指的不是仓库 → 掉到插件位置推断
  const 坏env = path.join(base, 'not-a-repo')
  assert.equal(findRepo({ env: { M7A_DIR: 坏env }, home, cwd: cwdRepo, pluginRoot: 插件根 }).dir, base)
  // 3. 插件位置也不是仓库 → ~/workspace/dsh-go-march7th
  assert.equal(findRepo({ env: {}, home, cwd: cwdRepo, pluginRoot: 别处插件根 }).dir, homeRepo)
  // 4. 通用安装位置也没有 → 当前目录
  const 空home = path.join(base, 'empty-home')
  assert.equal(findRepo({ env: {}, home: 空home, cwd: cwdRepo, pluginRoot: 别处插件根 }).dir, cwdRepo)
  // 5. 全都没有 → null（面板会说「没找到仓库」，不会瞎跑）
  assert.equal(findRepo({ env: {}, home: 空home, cwd: path.join(base, 'empty-cwd'), pluginRoot: 别处插件根 }), null)
})

test('findRepo：空字符串的 M7A_DIR 跳过，不把它当仓库', () => {
  const base = 临时目录()
  const repo = 造仓库(path.join(base, 'repo'))
  const r = findRepo({
    env: { M7A_DIR: '' }, home: path.join(base, 'home'), cwd: base, pluginRoot: 造插件根(repo),
  })
  assert.equal(r.dir, repo)
})

test('findRepo：Python 取 M7A_PYTHON → .venv → 内置名', () => {
  const base = 临时目录()
  const repo = 造仓库(path.join(base, 'repo'))
  const 空env = {}
  // 没有 .venv 也没有 M7A_PYTHON：退回 PATH 里的 python3
  assert.equal(findRepo({ env: 空env, home: path.join(base, 'home'), cwd: base, pluginRoot: 造插件根(repo) }).py, 'python3')
  // 仓库自带 .venv 优先
  const venvPy = path.join(repo, '.venv', 'bin', 'python3')
  mkdirSync(path.dirname(venvPy), { recursive: true })
  writeFileSync(venvPy, '')
  const r1 = findRepo({ env: 空env, home: path.join(base, 'home'), cwd: base, pluginRoot: 造插件根(repo) })
  assert.equal(r1.py, venvPy)
  // M7A_PYTHON 最优先
  const 指定 = path.join(base, 'bin', 'python3.12')
  mkdirSync(path.dirname(指定), { recursive: true })
  writeFileSync(指定, '')
  const r2 = findRepo({ env: { M7A_PYTHON: 指定 }, home: path.join(base, 'home'), cwd: base, pluginRoot: 造插件根(repo) })
  assert.equal(r2.py, 指定)
})

test('readLockPid：只认 pid，且 /proc 里确实是 跑任务.py', () => {
  const repo = 造仓库(临时目录())
  const 锁 = path.join(repo, '运行时', '.运行锁')

  // 还没有锁文件
  assert.equal(readLockPid(repo, () => 'python3 运行时/跑任务.py 3'), null)
  // 正常：锁里是 pid，命令行里是 跑任务.py
  writeFileSync(锁, '4242\n')
  assert.equal(readLockPid(repo, () => '/usr/bin/python3 /x/运行时/跑任务.py 3'), 4242)
  // pid 被系统复用了：命令行对不上就不认
  assert.equal(readLockPid(repo, () => 'chrome --headless=new'), null)
  // /proc 读不到（进程已经退了）
  assert.equal(readLockPid(repo, () => { throw new Error('ENOENT') }), null)
  // 锁文件是垃圾内容
  for (const 内容 of ['', 'abc', '0', '-5', '   \n']) {
    writeFileSync(锁, 内容)
    assert.equal(readLockPid(repo, () => '跑任务.py'), null, `内容=${JSON.stringify(内容)}`)
  }
  // 锁文件前面带空白也能解析
  writeFileSync(锁, ' 777 \n')
  assert.equal(readLockPid(repo, () => '跑任务.py'), 777)
  // 目录不存在
  assert.equal(readLockPid(path.join(repo, '不存在'), () => '跑任务.py'), null)
})

test('readLockPid：默认读真实 /proc（自己这个测试进程不是任务）', (t) => {
  if (!existsSync('/proc/self/cmdline')) {
    t.skip('/proc 不可用')
    return
  }
  const repo = 造仓库(临时目录())
  writeFileSync(path.join(repo, '运行时', '.运行锁'), String(process.pid))
  assert.equal(readLockPid(repo), null)
})

test('功耗模式：读写 + 坏文件回退标准模式', () => {
  const repo = 临时目录()
  const 文件 = path.join(repo, '运行时', '.功耗.json')
  assert.equal(readPowerMode(repo), 'standard')            // 还没有文件
  assert.equal(writePowerMode(repo, 'low'), 'low')
  assert.equal(readPowerMode(repo), 'low')
  assert.deepEqual(JSON.parse(readFileSync(文件, 'utf8')), { mode: 'low' })
  assert.equal(writePowerMode(repo, 'standard'), 'standard')
  assert.equal(readPowerMode(repo), 'standard')
  // 不认识的档位一律当标准模式，别把画质留在低档
  assert.equal(writePowerMode(repo, 'weird'), 'standard')
  assert.equal(readPowerMode(repo), 'standard')
  // 坏 JSON 不影响跑任务
  writeFileSync(文件, '{坏 json', 'utf8')
  assert.equal(readPowerMode(repo), 'standard')
})

test('tailTaskLog：读最新任务日志、去 ANSI、截断长行、只留最近 N 行', () => {
  const repo = 临时目录()
  const dir = path.join(repo, '运行时', '日志')
  mkdirSync(dir, { recursive: true })
  const 旧 = path.join(dir, '01-旧.log')
  const 新 = path.join(dir, '02-新.log')
  writeFileSync(旧, '旧的东西\n', 'utf8')
  const 长行 = '长'.repeat(300)
  const 新内容 = ['\x1b[32m开始\x1b[0m', '', ...Array.from({ length: 20 }, (_, i) => `第${i}行`), 长行]
  writeFileSync(新, `${新内容.join('\n')}\n`, 'utf8')
  utimesSync(旧, new Date(1000), new Date(1000))   // 旧文件更旧

  const t = tailTaskLog(repo, 5)
  assert.equal(t.name, '02-新.log')
  assert.equal(t.lines.length, 5)
  const 末行 = t.lines[t.lines.length - 1]
  assert.equal([...末行].length, 201)
  assert.ok(末行.endsWith('…'))
  assert.equal(t.text, t.lines.join('\n'))
  assert.ok(!t.text.includes('\x1b['))

  // 行数放大就能看到那行带颜色的「开始」——ANSI 已被剥掉
  const t2 = tailTaskLog(repo, 50)
  assert.ok(t2.text.includes('开始'))
  assert.ok(!t2.text.includes('\x1b['))
  // 空行不留
  assert.ok(!t2.lines.some((x) => x === ''))
})

test('tailTaskLog：只读尾部 64KB，不把几十 MB 的日志整个拉进来', () => {
  const repo = 临时目录()
  const dir = path.join(repo, '运行时', '日志')
  mkdirSync(dir, { recursive: true })
  const 文件 = path.join(dir, '大.log')
  writeFileSync(文件, `HEAD\n${'x'.repeat(70_000)}\nTAIL\n`, 'utf8')
  assert.ok(statSync(文件).size > 64 * 1024)

  const t = tailTaskLog(repo, 2)
  assert.equal(t.name, '大.log')
  assert.equal(t.lines[t.lines.length - 1], 'TAIL')
  assert.ok(!t.text.includes('HEAD'))
})

test('tailTaskLog：没有任务日志时退回 控制台.log', () => {
  const repo = 临时目录()
  const dir = path.join(repo, '运行时', '日志')
  mkdirSync(dir, { recursive: true })
  writeFileSync(path.join(dir, '控制台.log'), '控制台在跑\n', 'utf8')
  const t = tailTaskLog(repo)
  assert.equal(t.name, '控制台.log')
  assert.deepEqual(t.lines, ['控制台在跑'])
})

test('tailTaskLog：目录 / 文件不存在时形状不变', () => {
  const 空 = { name: '', lines: [], text: '' }
  assert.deepEqual(tailTaskLog(临时目录()), 空)
  assert.deepEqual(tailTaskLog(path.join(临时目录(), '不存在')), 空)
})

test('任务表缓存：只接受非空数组，坏文件不覆盖上一次', () => {
  const base = 临时目录()
  const 文件 = path.join(base, 'tasks.json')
  assert.equal(tasksCache(文件), null)
  writeFileSync(文件, '{坏', 'utf8')
  assert.equal(tasksCache(文件), null)
  writeFileSync(文件, '{"no":1}', 'utf8')      // 不是数组
  assert.equal(tasksCache(文件), null)

  const 表 = [{ no: 1, name: '日常' }, { no: 6, name: '差分宇宙' }]
  assert.equal(updateTasks(表, 文件), true)
  assert.deepEqual(tasksCache(文件), 表)

  // 面板偶尔给空表：保留上一次能用的，别把面板清空
  assert.equal(updateTasks([], 文件), false)
  assert.deepEqual(tasksCache(文件), 表)
  assert.equal(updateTasks('not-array', 文件), false)
  assert.deepEqual(tasksCache(文件), 表)

  // 目录不存在时自动建
  const 深 = path.join(base, 'a', 'b', 'tasks.json')
  assert.equal(updateTasks(表, 深), true)
  assert.deepEqual(tasksCache(深), 表)
})
