// 面板视图：只画结构，动态文字一律绑定 data.*，由 index.js 推送。
// 用视图 v1，老 App 也能画；不写样式，交给 App 决定。
// WORDS 导出只为测试（中英文案键必须一一对应），业务代码请用 words(caps)。
export const WORDS = {
  zh: {
    title: '三月七控制台',
    status: '状态', last: '最近', login: '登录', storage: '占用',
    hint: '先点一个任务，再按「开始运行」。云游戏按分钟计费，非必要别跑完整运行。',
    pick: '还没选任务。',
    picked: '已选：',
    start: '▶ 开始运行', stop: '■ 停止', stopMins: (m) => `■ 停止 · ${m} 分`,
    logs: '日志', maint: '维护',
    ai: 'AI 陪跑',
    aiRun: '开始运行 + AI 陪跑',
    aiRunReady: '已新开对话并在里面开始陪跑',
    aiRunWhy: '新对话没开成：',
    aiRunNoSend: '对话开了，但没确认送达：',
    startSlow: '任务没起来，先看日志',
    records: '介入记录', recordsTitle: '介入记录',
    recordsHint: '最近 15 条。点一条在浏览器打开预填的 GitHub issue（已脱敏）；生成过提交链接的，可在「维护 → 清理 → C5」删掉。',
    recordsEmpty: '还没有记录。AI 陪跑碰到处理不了的问题时才会写。',
    recordsNone: '没找到记录目录', recordsDev: '记录目录在 私人/介入记录/',
    recordsOpened: '已打开 GitHub 新建 issue，确认后自己点提交',
    hintHelp: 'AI 陪跑卡住了，等你处理；打开「介入记录」看它遇到什么。',
    stripHelp: '⚠ 需介入',
    refresh: '刷新', home: '回主控', web: '开控制台', locked: '跑不了', task: '任务',
    logCopy: '复制全文', logCopied: '日志已复制',
    logAi: '复制失败信息（发给 AI）', logAiSub: '只有失败后才有：任务、退出码、日志、错误截图路径',
    logAiDone: '已复制失败信息', logAiNone: '这段日志里没有失败信息',
    logOpen: '看全文（控制台）', logOpened: '已复制日志页地址，用浏览器打开看全文',
    version: '版本',
    repoUpstream: '外部依赖 · 三月七小助手', repoOurs: '本项目 · dsh-go-march7th',
    repoNote: '三月七小助手与本项目均为 GPL-3.0；只做启动编排，不含它的代码。',
    askAi: '不会用？在对话里问 AI，它会按仓库里的使用指南带你走。',
    loginGuideTitle: '初次登录 / 登录失效',
    loginGuideSub: '点一下把引导指令放进输入框（写明目标、要读的技能和边界），AI 逐步引导（每步需你确认）',
    loginGuideDone: '已放进输入框，点发送',
    loginGuideCmd: '带我登录三月七云游戏（米哈游）。先加载 dsh-go-march7th-guide 技能（.agents/skills/dsh-go-march7th-guide/SKILL.md），按第 3 节、特别是 3.7 带我：先只读检查登录态、有没有浏览器/控制台，已有登录页就复用、别重开；每次只做一步，先说清要做什么、风险和怎么保密，等我确认再做下一步。默认走本机控制台「登录」页：二维码，或「手机号登录」——手机号、协议勾选、点「获取验证码」、放大人机验证都我本人在控制台操作，控制台会自动同步并在填满 6 位验证码时自动登录；你只给步骤提示，不代填、不代勾、不代点。二维码、手机号、验证码只在本机，不要贴进对话；不点协议/同意，不识别验证码，不 kill -9 浏览器；登录成功后先正常关浏览器让 cookie 落盘，等我同意再快照。',
    loading: '还没读到任务表。点「刷新」；一直这样就看 运行时/面板.py 能不能单独跑。',
    noRepo: '没找到 dsh-go-march7th 仓库。设 M7A_DIR 指向它，或放到 ~/workspace/dsh-go-march7th。',
    noRepoShort: '没找到 dsh-go-march7th 仓库',
    logTitle: '运行日志', logHint: '只显示最近 10 行；看全文点下面的「看全文（控制台）」。',
    latestLog: '日志：', emptyLog: '还没有日志。',
    maintTitle: '维护',
    cleanHint: '清理只动截图 / 日志 / 缓存，登录态不在删除范围。',
    c1: 'C1 看存储', c1d: '只统计，不删',
    c2: 'C2 清理日常', c2d: '截图 + 日志，每目录 50MB（没到 50MB 不删）',
    c3: 'C3 只清图片', c3d: '清 .png/.jpg/.webp，日志留着',
    c4: 'C4 彻底清理', c4d: '再加浏览器缓存，省 40~50MB（浏览器在跑时会跳过）',
    c5: 'C5 清理介入记录', c5d: '只删生成过提交链接的；其余保留',
    recordsConfirmHint: '确认清理介入记录？只删生成过提交链接的，其余不删。',
    confirmRecords: '清理已处理记录',
    recordCleaned: '没有可清的：还没有生成过提交链接的记录',
    loginHint: '登录态：登录一次要扫码，掉了先恢复备份。',
    snap: '快照登录态', snapd: 'Cookies 等复制到备份',
    restore: '恢复登录态', restored: '从备份写回 profile（确认后覆盖）',
    storageRow: '存储', loginRow: '登录态', backupRow: '备份',
    running: '运行中', idle: '空闲', readFail: '面板读不出来',
    none: '还没有运行记录',
    ok: '成功', failed: '没跑起来', needLogin: '待扫码', needConsent: '待确认协议',
    timeout: '超时', interrupted: '已中断', exitCode: '退出码',
    justNow: '刚刚', minAgo: ' 分钟前', hourAgo: ' 小时前', dayAgo: ' 天前', minute: ' 分钟',
    loggedInBackup: '已登录 · 已备份', loggedInNoBackup: '已登录 · 备份缺失',
    loggedInStaleBackup: '已登录 · 本次登录未备份', loginStale: '登录已失效 · 需重新登录',
    loggedInUnknownBackup: '已登录 · 备份状态未知', loggedInExpiredBackup: '已登录 · 备份已过期',
    loggedOut: '未登录（要扫码）', unknown: '读不出来',
    shots: '截图', cache: '缓存', backupOk: '有', backupNone: '没有', backupOld: '上次登录的备份', backupExpired: '已过期',
    relogged: '（之后已重新登录）',
    hintConsent: '停在协议确认：需要你本人处理，面板不会代点。',
    hintLogin: '需要登录：点「登录 / 扫码」。控制台「登录」页可选二维码，或「手机号登录」（自动同步手机号、放大人机验证、填满 6 位自动登录）；凭证只在本机，别贴进对话。',
    hintLoginStale: '登录已失效（本地还留着旧凭证，页面要求重新登录）：点「登录 / 扫码」重登；登录成功后关浏览器，再快照登录态。',
    hintSnapshot: '登录好了：先关浏览器让 cookie 落盘，再去「维护」点一次「快照登录态」，下次掉线才救得回来。',
    backupWarn: '先备份登录态',
    backupWarnOld: '备份早于本次登录，请重新快照', backupWarnExpired: '备份凭证已过期，请重新快照',
    hintFirstRun: '第一次跑？建议先点 17 界面自检——看到浏览器起来，就说明这条路通了。',
    hintFail: '上次没跑起来：点「日志」看原因，末尾那段可以整段复制给 AI。',
    noTask: '没有这个任务', selected: '已选 ', pickFirst: '先点一个任务',
    busy: '已经有一个在跑了', startFail: '起不来：',
    started: (name) => `已开始：${name}（后台跑）`,
    notRunning: '现在没有在跑的任务', stopFail: '停不下来，去日志看看',
    stopping: '已让它收尾，约 30 秒', cleaning: '清理中', cleaned: '已清理', clean: '清理',
    nothingToClean: '检查完成：没超过上限，不用清（没到 50MB 不会删）',
    opFail: '没成功：', snapshotting: '快照中', restoring: '恢复中',
    snapDone: '已快照登录态', restoreDone: '已恢复登录态',
    restoreBusy: '跑任务时不能恢复登录态',
    snapshotBusy: '跑任务时先别快照，等结束再存',
    snapshotBrowserOpen: '先关云游戏浏览器（让 cookie 落盘），再快照',
    snapNoLogin: '备份里没读到登录态：先关浏览器让 cookie 落盘，再快照',
    webOpened: '控制台已开，已复制带访问码的地址',
    webFail: '起不来控制台，看日志',
    webD: '起 8099 网页控制台（登录二维码 / 看画面 / 跑任务），地址带访问码，自动复制',
    loginPanel: '登录 / 扫码', loginOpened: '已复制登录页地址',
    consoleAlready: '控制台已开着，进「登录」页',
    stopConsole: '关控制台', stopConsoleD: '停掉 8099 网页控制台，不影响任务',
    consoleStarting: '正在启动控制台', consoleBusy: '正在切换控制台',
    closeBrowser: '关云游戏浏览器', closeBrowserD: '只关云游戏 Chrome，不关控制台；任务在跑时不给关',
    closedBrowser: '已让浏览器退出（会落盘 cookie）',
    noBrowser: '没有开着的浏览器', browserBusy: '任务在跑，不能关浏览器',
    statusRow: '状态',
    needSetup: '待配置', stripSetup: '三月七 · 待配置',
    hintSetup: '配置不全：先点「体检」看缺什么，或把修复命令贴进终端跑一遍。',
    setupTitle: (n) => `还差 ${n} 项就能跑：先配好本机路径。`,
    setupKeys: '缺：',
    setupHint2: '跑一次修复命令，再回来点刷新；只改路径也行：运行时/本机路径.yaml 五条。',
    setupCmd: 'python3 运行时/体检.py --修复',
    groupClean: '清理', groupLogin: '登录态', groupSettings: '设置',
    powerRow: '功耗模式', powerStd: '标准', powerLow: '低功耗',
    powerHint: '低功耗把画质降到标清省电；截图识别可能下降，失败先切回标准重试。',
    powerLowToast: '低功耗模式：画质标清', powerStdToast: '标准模式：超清画质',
    powerAside: '低功耗模式画质较低，失败可切回标准重试。',
    powerFail: '上次失败可能是低功耗画质导致的识别问题；切回标准模式再试。',
    doctor: '体检 依赖 / 浏览器 / 后端', doctorD: '缺什么会列出来；修复用上面那条命令',
    doctoring: '体检中', doctorOk: '全部就绪', doctorErr: '体检没跑起来',
    doctorFail: (n) => `缺 ${n} 项`,
    copyCmd: '把修复命令放进输入框', copied: '命令已放进输入框',
    checking: '检查中', cancel: '取消', cancelled: '已取消',
    nothingToDo: '先点上面的清理档位或恢复',
    consoleStopped: '控制台已关', consoleNotRunning: '控制台没开',
    restoreConfirmHint: '确认恢复？会用备份覆盖 profile 里的 Cookies。',
    confirmRestore: '恢复登录态',
    stripIdle: '三月七 · 空闲', stripRun: '跑',
    stripConsent: '待你确认协议', stripScan: '待扫码登录', stripFail: '上次没跑起来',
    stripNoRepo: '三月七 · 未配置',
  },
  en: {
    title: 'March7th',
    status: 'Status', last: 'Last', login: 'Login', storage: 'Disk',
    hint: 'Tap a task, then run. Cloud gaming bills by the minute.',
    pick: 'No task selected.',
    picked: 'Selected: ',
    start: '▶ Run', stop: '■ Stop', stopMins: (m) => `■ Stop · ${m}m`,
    logs: 'Log', maint: 'Maint',
    ai: 'AI copilot',
    aiRun: 'Run + AI copilot',
    aiRunReady: 'New chat opened; copilot is running',
    aiRunWhy: 'New chat failed: ',
    aiRunNoSend: 'Chat opened, delivery unconfirmed: ',
    startSlow: 'Task did not start; check the log',
    records: 'Incidents', recordsTitle: 'Incident records',
    recordsHint: 'Latest 15. Tap one to open a prefilled GitHub issue; already redacted, review before submitting.',
    recordsEmpty: 'No records yet. The copilot writes one only when it gets stuck.',
    recordsNone: 'Record folder not found', recordsDev: 'Records live in 私人/介入记录/',
    recordsOpened: 'Opened a prefilled GitHub issue; submit it yourself after review',
    hintHelp: 'The copilot is stuck and needs you; open Incidents to see what it hit.',
    stripHelp: '⚠ Needs you',
    refresh: 'Refresh', home: 'Back', web: 'Web console', locked: 'locked', task: 'task',
    logCopy: 'Copy all', logCopied: 'Log copied',
    logAi: 'Copy failure for AI', logAiSub: 'After a failure: task, code, log, screenshot path',
    logAiDone: 'Copied the failure info', logAiNone: 'No failure info in this log',
    logOpen: 'Full log (console)', logOpened: 'Copied log page URL; open it in a browser for the full log',
    version: 'version',
    repoUpstream: 'External · March7thAssistant', repoOurs: 'This repo · dsh-go-march7th',
    repoNote: 'Both March7thAssistant and this repo are GPL-3.0; orchestration only, no code copied from it.',
    askAi: 'Not sure? Ask the AI in chat; it follows the repo usage guide.',
    loginGuideTitle: 'First login / lost session',
    loginGuideSub: 'Tap to put the guided-login prompt (goal, skill to read, boundaries) in the composer; the AI walks you through, step by step.',
    loginGuideDone: 'Placed in composer; send it',
    loginGuideCmd: 'Help me sign in to the March 7th cloud game (miHoYo). Load the dsh-go-march7th-guide skill (.agents/skills/dsh-go-march7th-guide/SKILL.md) and follow section 3, especially 3.7, step by step: first only check login state and whether a browser/console is already running, reuse an existing login page instead of reopening; do one step at a time, explain what you will do, the risk and how credentials stay private, and wait for my confirmation. By default use the local console login page: QR code, or phone login — I type the phone number, tick the agreement, send the code and tap the enlarged captcha myself; the console syncs the fields and logs in automatically at 6 digits. You only give step hints: do not fill fields for me, do not tick consent for me, do not click the captcha for me. Keep the QR code, phone number and codes local, never paste them in chat; do not solve captchas, do not kill -9 the browser; after login, close the browser normally so cookies land on disk, then snapshot only after I agree.',
    loading: 'Task list not loaded yet. Tap Refresh.',
    noRepo: 'dsh-go-march7th repo not found. Set M7A_DIR or clone to ~/workspace/dsh-go-march7th.',
    noRepoShort: 'dsh-go-march7th repo not found',
    logTitle: 'Run log', logHint: 'Latest 10 lines only; tap Full log (console) for everything.',
    latestLog: 'Log: ', emptyLog: 'No log yet.',
    maintTitle: 'Maintenance',
    cleanHint: 'Cleanup only touches screenshots, logs, cache; cookies are never deleted.',
    c1: 'C1 Disk usage', c1d: 'Report only',
    c2: 'C2 Daily cleanup', c2d: 'Screenshots + logs, 50MB each (nothing deleted below that)',
    c3: 'C3 Images only', c3d: 'Remove .png/.jpg/.webp, keep logs',
    c4: 'C4 Deep cleanup', c4d: 'Adds browser cache, ~40-50MB (skipped while a browser runs)',
    c5: 'C5 Clean incident records', c5d: 'Only records that got a submit link; others stay',
    recordsConfirmHint: 'Clean incident records? Only ones with a generated submit link are deleted.',
    confirmRecords: 'Clean processed records',
    recordCleaned: 'Nothing to clean: no record has a submit link yet',
    loginHint: 'Login state: scanning a QR is expensive; restore the backup if lost.',
    snap: 'Snapshot login', snapd: 'Copy cookies etc. to backup',
    restore: 'Restore login', restored: 'Write backup back to profile (overwrites)',
    storageRow: 'Disk', loginRow: 'Login', backupRow: 'Backup',
    running: 'Running', idle: 'Idle', readFail: 'panel unreadable',
    none: 'No runs yet',
    ok: 'ok', failed: 'did not start', needLogin: 'scan needed', needConsent: 'consent needed',
    timeout: 'timed out', interrupted: 'interrupted', exitCode: 'exit',
    justNow: 'just now', minAgo: 'm ago', hourAgo: 'h ago', dayAgo: 'd ago', minute: 'm',
    loggedInBackup: 'logged in · backed up', loggedInNoBackup: 'logged in · no backup',
    loggedInStaleBackup: 'logged in · new login not backed up', loginStale: 'session expired · log in again',
    loggedInUnknownBackup: 'logged in · backup unknown', loggedInExpiredBackup: 'logged in · backup expired',
    loggedOut: 'not logged in', unknown: 'unreadable',
    shots: 'shots', cache: 'cache', backupOk: 'yes', backupNone: 'none', backupOld: 'previous login', backupExpired: 'expired',
    relogged: ' (logged in since)',
    hintConsent: 'Stopped at a consent dialog: only you can accept it.',
    hintLogin: 'Login needed: tap Login / QR. The console Login page offers QR, or phone login (fields sync, captcha is enlarged, 6-digit code logs in automatically); keep credentials local.',
    hintLoginStale: 'Login expired (old local cookies remain, but the page asked to log in again): tap Login / QR to sign in, then close the browser and snapshot the login.',
    hintSnapshot: 'Logged in: close the browser first so cookies flush, then snapshot the login in Maintenance so it survives next time.',
    backupWarn: 'Back up the login',
    backupWarnOld: 'Backup predates this login — snapshot again', backupWarnExpired: 'Backup expired — snapshot again',
    hintFirstRun: 'First run? Try 17 UI self-check: if the browser opens, the chain works.',
    hintFail: 'Last run did not start; open Log and copy the last block for the AI.',
    noTask: 'No such task', selected: 'Selected ', pickFirst: 'Pick a task first',
    busy: 'A task is already running', startFail: 'Cannot start: ',
    started: (name) => `Started: ${name} (background)`,
    notRunning: 'Nothing is running', stopFail: 'Cannot stop; check the log',
    stopping: 'Stopping, ~30s', cleaning: 'Cleaning', cleaned: 'Cleaned', clean: 'cleanup',
    nothingToClean: 'Checked: under the limit, nothing to delete (no delete below 50MB)',
    opFail: 'Failed: ', snapshotting: 'Snapshotting', restoring: 'Restoring',
    snapDone: 'Login snapshot saved', restoreDone: 'Login restored',
    restoreBusy: 'Cannot restore while running',
    snapshotBusy: 'Cannot snapshot while running; wait for it to finish',
    snapshotBrowserOpen: 'Close the cloud browser first so cookies flush, then snapshot',
    snapNoLogin: 'No login found in backup: close the browser so cookies flush, then snapshot again',
    webOpened: 'Started; copied URL with access code',
    webFail: 'Cannot start console',
    webD: 'Start the 8099 console (login QR / live view / run tasks); URL with access code copied',
    loginPanel: 'Login / QR', loginOpened: 'Login page URL copied',
    consoleAlready: 'Console is running; open its Login tab',
    stopConsole: 'Close console', stopConsoleD: 'Stop the 8099 web console; tasks unaffected',
    consoleStarting: 'Starting console', consoleBusy: 'Switching console',
    closeBrowser: 'Close cloud browser', closeBrowserD: 'Closes the cloud-game Chrome only; console stays; blocked while running',
    closedBrowser: 'Browser asked to quit',
    noBrowser: 'No tagged browser open', browserBusy: 'Task running; cannot close',
    statusRow: 'Status',
    needSetup: 'Not set up', stripSetup: 'March7th · not set up',
    hintSetup: 'Setup incomplete: tap Check to see what is missing.',
    setupTitle: (n) => `${n} thing(s) left before the first run.`,
    setupKeys: 'Missing: ',
    setupHint2: 'Run the fix command once, then tap Refresh. Or edit 运行时/本机路径.yaml.',
    setupCmd: 'python3 运行时/体检.py --修复',
    groupClean: 'Cleanup', groupLogin: 'Login', groupSettings: 'Settings',
    powerRow: 'Power mode', powerStd: 'Standard', powerLow: 'Low power',
    powerHint: 'Low power drops the stream to SD to save battery; recognition may suffer, so switch back on failure.',
    powerLowToast: 'Low power: SD quality', powerStdToast: 'Standard: HD quality',
    powerAside: 'Low-power mode: lower quality; switch back if it fails.',
    powerFail: 'Last failure may be caused by low-power video quality; retry in standard mode.',
    doctor: 'Check deps / browser / backend', doctorD: 'Lists what is missing',
    doctoring: 'Checking', doctorOk: 'All ready', doctorErr: 'Check did not run',
    doctorFail: (n) => `${n} missing`,
    copyCmd: 'Put fix command in composer', copied: 'Command placed in composer',
    checking: 'Checking', cancel: 'Cancel', cancelled: 'Cancelled',
    nothingToDo: 'Pick a cleanup or restore first',
    consoleStopped: 'Console closed', consoleNotRunning: 'Console is not running',
    restoreConfirmHint: 'Confirm restore? This overwrites profile cookies.',
    confirmRestore: 'Restore',
    stripIdle: 'March7th · idle', stripRun: 'Run ',
    stripConsent: 'Consent needed', stripScan: 'Scan needed', stripFail: 'Last run failed',
    stripNoRepo: 'March7th · unset',
  },
}

export function words(caps) {
  return String(caps?.locale ?? '').startsWith('en') ? WORDS.en : WORDS.zh
}

/** 版本行：只在主控台底部画一行。版本只从插件 package.json 读，面板和网页控制台各留一处，
 *  其余页面不重复写，免得一个号出现好几遍还要同步。 */
const 版本行 = (w, v) => (v ? [{ type: 'text', text: `${w.version} v${v}`, tone: 'muted' }] : [])

const kv = (label, value) => ({ label, value: { $: value } })
/** 带颜色的 kv：tone 也是数据绑定，没登录显示红。 */
const kvt = (label, value, tone) => ({ label, value: { $: value }, tone: { $: tone } })

/** 主控台：状态 + 任务表 + 四个按钮。任务表在打开时已经读到。
 *  配置不全时换成「还差什么」向导——新用户装完插件第一步就在这儿。 */
export function consoleView(tasks, caps, setup = { ok: true, missing: [] }, version = '') {
  const w = words(caps)
  if (!setup.ok) {
    const 缺 = Array.isArray(setup.missing) ? setup.missing : []
    return {
      type: 'stack',
      title: w.title,
      children: [
        { type: 'callout', text: w.setupTitle(缺.length), tone: 'warn' },
        { type: 'text', text: `${w.setupKeys}${缺.join('、') || '—'}`, tone: 'muted' },
        { type: 'text', text: w.setupHint2, tone: 'muted' },
        { type: 'text', text: w.setupCmd },
        { type: 'text', text: w.askAi, tone: 'muted' },
        { type: 'list', items: { $: 'data.doctorRows' } },
        {
          type: 'actions',
          items: [
            { label: w.doctor, action: 'doctor', style: 'primary' },
            { label: w.copyCmd, action: 'copy:fix' },
            { label: w.refresh, action: 'refresh' },
          ],
        },
        ...版本行(w, version),
      ],
    }
  }
  const children = [
    {
      type: 'keyValue',
      items: [kv(w.status, 'data.statusText'), kv(w.last, 'data.lastText'),
        kvt(w.login, 'data.loginText', 'data.loginTone'), kv(w.storage, 'data.storageText')],
    },
    { type: 'text', text: { $: 'data.hintText' }, tone: 'muted' },
    // 未备份时这里是那条红色提示（点它去「维护」快照）；有备份时数据是空数组，什么都不画。
    { type: 'list', items: { $: 'data.backupHint' } },
    { type: 'text', text: { $: 'data.selectedLabel' }, tone: 'muted' },
  ]
  if (!Array.isArray(tasks) || tasks.length === 0) {
    children.unshift({ type: 'callout', text: w.loading, tone: 'warn' })
    children.push({ type: 'actions', items: [{ label: w.refresh, action: 'refresh' }] })
    return { type: 'stack', title: w.title, children }
  }
  children.push({
    type: 'list',
    items: tasks.map((t) => ({
      title: `${t.no} ${t.name}`,
      subtitle: `${t.time} · ${t.desc}`,
      trailing: t.lock ? w.locked : '',
      action: { id: 'pick', args: { no: t.no } },
    })),
  })
  children.push({
    type: 'actions',
    items: [
      // 开始 / 停止合成一个：有锁就是「停」，没锁就是「开」，标签跟状态走。
      { label: { $: 'data.runLabel' }, action: 'run:toggle', style: 'primary' },
      { label: w.logs, action: 'logs' },
      { label: w.maint, action: 'maint' },
    ],
  })
  // 开始运行 + AI 陪跑：和上面的开始/停止同样的开关逻辑，空闲时起任务并新开一个低推理对话。
  children.push({
    type: 'actions',
    items: [{ label: { $: 'data.aiRunLabel' }, action: 'run:aiCopilot', icon: 'sparkle' }],
  })
  children.push({
    type: 'actions',
    items: [{ label: w.records, action: 'records' }],
  })
  // 扫码要去控制台；一个开关：没开就起服务并复制地址，开着再点就关掉。
  // 按钮文字绑 data.*，状态变了不用重建视图。
  children.push({
    type: 'actions',
    items: [{ label: { $: 'data.consoleLabel' }, action: 'console:toggle' },
      { label: w.loginPanel, action: 'console:login' }],
  })
  // 初次登录：把「带我登录」放进输入框，剩下的由 AI 一步一步带（每步确认）。
  children.push({
    type: 'list',
    items: [{ title: w.loginGuideTitle, subtitle: w.loginGuideSub, action: 'login:guide' }],
  })
  // 仓库声明：三月七小助手是外部依赖，本项目只做启动编排。点一行去 GitHub。
  children.push({
    type: 'list',
    items: [
      { title: w.repoUpstream, subtitle: 'github.com/moesnow/March7thAssistant', trailing: '↗', action: 'repo:upstream' },
      { title: w.repoOurs, subtitle: 'github.com/Yves11923331/dsh-go-march7th', trailing: '↗', action: 'repo:ours' },
    ],
  })
  children.push({ type: 'text', text: w.repoNote, tone: 'muted' })
  children.push({ type: 'text', text: w.askAi, tone: 'muted' })
  children.push(...版本行(w, version))
  return { type: 'stack', title: w.title, children }
}

/** 日志：只放最近 10 行（能换行的 text）；全文去控制台的「日志」页。 */
export function logView(caps) {
  const w = words(caps)
  return {
    type: 'stack',
    title: w.logTitle,
    children: [
      { type: 'text', text: w.logHint, tone: 'muted' },
      { type: 'text', text: { $: 'data.logName' } },
      { type: 'text', text: { $: 'data.empty' }, tone: 'muted' },
      // 只放最近 10 行，能换行显示整行；全文去控制台
      { type: 'text', text: { $: 'data.p1' }, style: { size: 'mono' } },
      // 原生面板的 text 不可选中，所以「复制」只能做成行；只放真正要复制的东西，
      // 别把每行日志都铺成行——长行会被截断，日志就不是日志了。
      {
        type: 'list',
        items: [{ title: w.logAi, subtitle: w.logAiSub, action: 'log:copyAI' }],
      },
      {
        type: 'actions',
        items: [
          { label: w.refresh, action: 'refresh' },
          { label: w.logOpen, action: 'console:logs' },
          { label: w.logCopy, action: 'log:copy' },
          { label: w.home, action: 'home' },
        ],
      },
    ],
  }
}

/** 介入记录：一条一行，点了去 GitHub 预填 issue（提交仍在浏览器里由人点）。 */
export function recordsView(caps, rows = [], found = true) {
  const w = words(caps)
  const children = [{ type: 'text', text: w.recordsHint, tone: 'muted' }]
  if (!found) children.push({ type: 'callout', text: w.recordsNone, tone: 'warn' })
  if (!rows.length) {
    children.push({ type: 'text', text: w.recordsEmpty, tone: 'muted' })
  } else {
    children.push({ type: 'list', items: rows })
  }
  children.push({
    type: 'actions',
    items: [
      { label: w.refresh, action: 'refresh' },
      { label: w.home, action: 'home' },
    ],
  })
  return { type: 'stack', title: w.recordsTitle, children }
}

/** 维护：状态 + 快捷动作在上，清理 / 登录态 / 设置折叠收纳，避免一屏堆满。 */
export function maintView(caps, armed = null) {
  const w = words(caps)
  const 能折叠 = Array.isArray(caps?.components) && caps.components.includes('collapsible')
  const 组 = (label, children) => (能折叠
    ? { type: 'collapsible', label, expanded: false, children }
    : { type: 'stack', title: label, children })

  const 登录组 = [
    { type: 'text', text: w.loginHint, tone: 'muted' },
    {
      type: 'list',
      items: [
        { title: w.snap, subtitle: w.snapd, action: 'login:snapshot' },
        { title: w.restore, subtitle: w.restored, action: 'ask:restore' },
      ],
    },
  ]
  if (armed?.kind === 'restore') {
    登录组.push({ type: 'callout', text: w.restoreConfirmHint, tone: 'warn' })
    登录组.push({ type: 'confirm', id: 'do:restore', confirmLabel: w.confirmRestore, cancelLabel: w.cancel })
  }

  return {
    v: 2,
    type: 'stack',
    title: w.maintTitle,
    children: [
      {
        type: 'keyValue',
        items: [kv(w.statusRow, 'data.statusText'), kvt(w.loginRow, 'data.loginText', 'data.loginTone'),
          kv(w.storageRow, 'data.storageText'), kv(w.backupRow, 'data.backupText')],
      },
      {
        type: 'list',
        items: [
          { title: { $: 'data.consoleLabel' }, subtitle: { $: 'data.consoleDesc' }, action: 'console:toggle' },
          { title: w.closeBrowser, subtitle: w.closeBrowserD, action: 'browser:close' },
          { title: w.doctor, subtitle: w.doctorD, action: 'doctor' },
        ],
      },
      组(w.groupClean, [
        { type: 'text', text: w.cleanHint, tone: 'muted' },
        {
          type: 'list',
          items: [
            { title: w.c1, subtitle: w.c1d, action: 'clean:status' },
            { title: w.c2, subtitle: w.c2d, action: 'clean:daily' },
            { title: w.c3, subtitle: w.c3d, action: 'clean:image' },
            { title: w.c4, subtitle: w.c4d, action: 'clean:full' },
            { title: w.c5, subtitle: w.c5d, action: 'ask:cleanRecords' },
          ],
        },
        ...(armed?.kind === 'records'
          ? [{ type: 'callout', text: w.recordsConfirmHint, tone: 'warn' },
            { type: 'confirm', id: 'do:cleanRecords', confirmLabel: w.confirmRecords, cancelLabel: w.cancel }]
          : []),
      ]),
      组(w.groupLogin, 登录组),
      组(w.groupSettings, [
        { type: 'text', text: w.powerRow },
        {
          type: 'options',
          id: 'set:power',
          selected: { $: 'data.selPower' },
          options: [
            { label: w.powerStd, value: 'standard' },
            { label: w.powerLow, value: 'low' },
          ],
        },
        { type: 'text', text: w.powerHint, tone: 'muted' },
      ]),
      { type: 'actions', items: [{ label: w.refresh, action: 'refresh' }, { label: w.home, action: 'home' }] },
    ],
  }
}
