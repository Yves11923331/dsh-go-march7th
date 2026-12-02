# dsh-march7th

> **本作仅仅是三月七小助手在 Android 上的 Linux 容器（主要是各 DSH 安卓启动器）运行的方案尝试。**

把《崩坏：星穹铁道》的云游戏网页版跑在容器里，交给
[三月七小助手](https://github.com/moesnow/March7thAssistant) 无人值守跑日常。

> **状态：试验版。** 只在作者自己的一台 Android 容器里端到端跑通过一次（日常，2026-12-02），
> 其他容器 / 机型 / 上游版本都没验证过，行为与接口都可能变。

不是产品，也不是框架，只是跑通之后记下来的做法：不复制上游代码、不分发游戏客户端，
只做环境声明和启动编排。容器是别人做的，自动化是别人写的，这里把两头接上。

---

## 先读这段

**这个项目会碰你的游戏账号。**

| 风险 | 说明 |
|---|---|
| **可能封号** | 云游戏 + 自动点击很可能违反用户协议。可能被警告、限制登录、临时或**永久封禁**；免费时长被清零、点卡失效；活动/签到异常。本项目没有任何官方授权或豁免，跑不跑、跑多勤，你自己判断 |
| **损失自负** | 账号、游戏内资产、时长/点卡、设备、时间的任何损失，作者不承担责任、不补偿。MIT 发布，不提供任何担保 |
| **与官方无关** | 个人自用的自动化实验，与米哈游及其关联方没有任何关系 |

还有三条边界：

- **不代你同意。** 协议 / 隐私政策 / 实名 / 付费授权这类按钮，程序默认**不点**：
  `跑任务.py` 检测到就停下（退出码 `5`）并保留浏览器，等你看过、明确说「我同意」才点那一下，
  原话记进日志。普通 UI 的「确定 / 继续」不受限。
- **不破解。** 没有验证码识别、批量多账号、刷时长的功能；验证一律人工处理（扫码或
  [人工点图](人工验证.md)）。浏览器参数里那条 `--disable-blink-features=AutomationControlled`
  是**上游默认值**，上游注释写的是「去除自动化痕迹，防止被人机验证」——照搬只为与上游行为一致，
  **不保证有效、也不依赖它**通过验证，介意就删（`运行时/预热.py` 那一行，其余逻辑不依赖）。
- **上游是 GPL-3.0。** 三月七小助手按其许可发布，本项目不包含它的代码或二进制，只通过命令行调用。

**凭证等于账号**：`.session-backup/` 和 profile 里的 Cookies / Local Storage，拿到基本等于拿到你的号。
不提交、不外发、不放共享设备；泄露了怎么处理见 [SECURITY.md](SECURITY.md)。

**如果你打算让 AI 来操作**：只用你信任的 agent；密钥用官方直连、自己账号申请的 Key；
**不要用中转站 / 共享 Key**——它们能看到你发出去的全部内容（画面、日志、误贴的凭证）；
Key 不进仓库，能本地跑就本地跑。

---

## 它解决的问题

云游戏客户端每次重建实例都会把界面语言重置成**英文**，而小助手是按中文界面写死的。
所以必须在页面加载**之前**把 `gameLang=zh-CN` 写进 localStorage——这一层就是本项目的全部核心。

```
预热（本项目）                接管（上游小助手）
┌──────────────────┐        ┌────────────────────┐
│ 文档创建前注入中文  │ ─────> │ 三月七小助手        │
│ 注入画质档位       │        │ 截图识别 → 模拟点击  │
│ 恢复云游戏登录态    │        │ 跑日常 / 清体力 / …  │
└──────────────────┘        └────────────────────┘
```

注入方式用 CDP 的 `Page.addScriptToEvaluateOnNewDocument`，在文档创建、客户端脚本执行之前写入。
注入的键是 `clgm_web_app_settings_hkrpg_cn`（`gameLang`、`videoMode`）和
`clgm_web_app_client_store_config_hkrpg_cn`（`speedLimitGearId` 画质档位）。

## 前提

| 项 | 要求 |
|---|---|
| 系统 | Android 上的 Linux 容器（各 DSH 安卓启动器 / Termux 系），aarch64 或 x86_64 |
| Python | ≥ 3.12 |
| 内存 | 建议 2GB 可用；按无 GPU 环境调过 |
| 账号 | 能登录《云·星穹铁道》网页版；首次要扫码，之后登录态会持久化 |

容器怎么弄（Termux / proot-distro / Andronix / UserLAnd / Linux Deploy…）见 [容器适配.md](容器适配.md)。

---

## 从零跑起来

**最省事：一条命令。**

```bash
git clone https://github.com/Yves11923331/dsh-march7th.git && cd dsh-march7th
bash 安装.sh
```

它会装基础工具、建 venv、装依赖、下浏览器、clone 上游、写配置、体检，全跑完才说「装好了」。
参数（`--dry-run` / `--mirror` / `--系统`）和失败处理见 [INSTALL.md](INSTALL.md)。

下面的 0~6 步是**它背后做的事**——脚本出问题、或者你想手动来，照着做即可。

### 0. 基础工具

```bash
apt-get update && apt-get install -y git python3 python3-pip python3-venv
```

Debian 12 / Ubuntu 23.04 起是「外部管理环境」，直接 `pip install` 会报
`externally-managed-environment`。**用 venv（第 2 步），不要 `--break-system-packages`。**

### 1. 系统库

```bash
apt-get install -y --no-install-recommends \
  libgl1 libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libgbm1 libasound2 \
  libxkbcommon0 libxcomposite1 libxdamage1 libxrandr2 libdrm2 libcups2 \
  libpango-1.0-0 libcairo2 fonts-liberation unzip curl
```

### 2. 本仓库 + Python 依赖

```bash
# 地址以 GitHub 页面右上角「Code」为准
git clone https://github.com/Yves11923331/dsh-march7th.git && cd dsh-march7th

python3 -m venv ~/.venv-dsh-march7th
source ~/.venv-dsh-march7th/bin/activate     # 新开终端也要再来一次

pip install ruamel.yaml       # 体检脚本自己要用它读清单
python3 运行时/体检.py          # 列出还缺什么，照着 hint 装
```

> 之后所有 `python3 运行时/…` 都要在**同一个 venv** 里跑（提示符前有 `(.venv-dsh-march7th)`）。

体检里 `chromium binary` / `chromedriver binary` / `March7thAssistant` / `m7a 后端` 此时还是「缺失」，
按下面几步补。完整清单见 [依赖清单.yaml](依赖清单.yaml)。

### 3. chromium + chromedriver

用 Chrome for Testing 的独立构建，**不要发行版自带的 chromium**（拖一堆 X11 依赖，无桌面容器里很痛）。
版本与地址以 [依赖清单.yaml](依赖清单.yaml) 为准，示意 arm64：

```bash
mkdir -p ~/tools && cd ~/tools
curl -LO https://storage.googleapis.com/chrome-for-testing-public/159.0.8154.6/linux-arm64/chrome-linux-arm64.zip
unzip -q chrome-linux-arm64.zip
curl -LO https://storage.googleapis.com/chrome-for-testing-public/159.0.8154.0/linux-arm64/chromedriver-linux-arm64.zip
unzip -q chromedriver-linux-arm64.zip
chmod +x chrome-linux-arm64/chrome chromedriver-linux-arm64/chromedriver
```

x86_64 把地址里的 `linux-arm64` 换成 `linux64`。**chromedriver 与 chromium 主版本必须一致**（159.x）。

### 4. 三月七小助手（放在本目录**之外**）

```bash
git clone --depth 1 https://github.com/moesnow/March7thAssistant ~/March7thAssistant
mkdir -p ~/March7thAssistant/userdata
cp ~/March7thAssistant/assets/config/config.example.yaml \
   ~/March7thAssistant/userdata/config.yaml
```

改 `userdata/config.yaml` 两行：

```yaml
control_backend: cloud      # 走云游戏，不是 local / adb
cloud_game_enable: true
```

### 5. 本机路径

```bash
cp 运行时/本机路径.example.yaml 运行时/本机路径.yaml
```

把 5 条路径改成你机器上的实际位置（chromium、chromedriver、浏览器 profile、登录态备份、三月七目录）。
这份已被 `.gitignore` 挡住。

### 6. 体检

```bash
python3 运行时/体检.py
```

全部 `OK` 再往下走。

---

## 跑第一个任务

```bash
python3 运行时/跑任务.py --列表      # 有哪些任务、序号是什么
python3 运行时/跑任务.py 日常        # 按名字
python3 运行时/跑任务.py 3           # 按序号
```

**第一次会停在登录页，而且故意不关浏览器**（退出码 `4`）。照终端提示扫码：

```bash
python3 运行时/控制台.py             # 另开终端
# 手机浏览器开 http://127.0.0.1:8099/ →「画面」→ 用游戏/米游社 App 扫码
kill -TERM <chrome pid>             # 扫完正常关（别 kill -9），再重跑任务
```

登录一次后凭证落在 profile 里，并快照到 `.session-backup/`：

```bash
python3 运行时/登录态.py status     # 有没有凭证
python3 运行时/登录态.py snapshot   # 手动备份（预热会自动做）
python3 运行时/登录态.py restore    # 掉了就恢复
```

## 网页控制台（可选）

```bash
python3 运行时/控制台.py            # http://127.0.0.1:8099/
```

三个页签：**任务**（点按钮跑）/ **日志**（终端式流式，报错红、警告黄）/ **画面**（实时看游戏，约 2 帧/秒）。
默认只听 `127.0.0.1`；加 `--host 0.0.0.0` 后**局域网内无鉴权**，只在自己可信的网络里用，用完就关。

## 存储与清理

云游戏**不把视频写文件**，会涨的是截图、日志、浏览器缓存（实测跑几次后缓存约 48MB）。

```bash
python3 运行时/清理.py --看            # 现在占多少
python3 运行时/清理.py                 # 日常：截图+日志，每目录 50MB（跑任务前自动跑）
python3 运行时/清理.py --预设 图片      # 只清图片
python3 运行时/清理.py --预设 彻底      # 再加浏览器缓存，省 40~50MB
```

只删 Chrome 会重建的缓存目录，**登录态（Cookies / Local Storage / `.session-backup/`）永不在删除范围**。
细节见 [清理.md](清理.md)。

## 文档

| 文件 | 内容 |
|---|---|
| [INSTALL.md](INSTALL.md) | 一页安装：一条命令、参数、装不上怎么办 |
| [人工验证.md](人工验证.md) | 点图取坐标脚本的用途与声明（只做人工作业，不做识别） |
| [SECURITY.md](SECURITY.md) | 哪些文件等于账号、泄露了怎么办、用 AI 操作的红线 |
| [清理.md](清理.md) | 会占多少存储、三档清理预设、绝对不能删什么 |
| [说明.md](说明.md) | 设计说明、成本纪律、开源边界 |
| [菜单.md](菜单.md) | 小助手能干什么 + 任务序号表 + 已知限制 |
| [AGENTS.md](AGENTS.md) | 给 AI（或人）执行本项目的规则：成本纪律、安全红线 |
| [容器适配.md](容器适配.md) | 换容器/换设备改哪里、Xvfb、常见坑 |
| [依赖清单.yaml](依赖清单.yaml) | 要什么、从哪装、怎么验证 |
| [自查.py](自查.py) | 提交前扫凭证/手机号/UID/Key（`python3 自查.py`） |

## 已知限制

- **模拟宇宙 / 锄大地跑不了**：上游写死 `sys.platform != 'win32'` 直接返回，装 Xvfb 也只能把浏览器拉起来。
- **差分宇宙 / 不可知域**：游戏里没解锁，跑起来会一直重试，别浪费时长。
- **一次只能一个云游戏会话**，并发会 `-1034 连接中断`。
- **语言/画质每次重建实例都会重置**，必须经 `预热.py` 打开页面，不要直接开浏览器。
- **容器缺 `/dev/shm` 时 Chrome 起不来**（0.5 秒 SIGTRAP、无 FATAL）。装之前先跑
  `python3 运行时/环境预检.py`，判定与原因见 [容器适配.md](容器适配.md)。
