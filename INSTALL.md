# 安装（一页）

> 这是**试验版**。只在作者的一台 Android 容器里跑通过；别的环境没验证过，
> 出问题看最后两节。

## 一条命令

```bash
git clone https://github.com/Yves11923331/dsh-go-march7th.git && cd dsh-go-march7th
bash 安装.sh
```

装完它会打印「装好了」和接下来三步。大概要下载 1GB（chromium + 三月七 + Python 包），
网络慢的话十几到几十分钟，**中途别关**。

## 脚本会做什么

| 步 | 做什么 | 失败时 |
|---|---|---|
| 0 | 检查 python ≥ 3.12 | 装 python3 |
| 1 | 补 git / pip / venv / unzip | `apt-get install` |
| 2 | 建 venv `~/.venv-dsh-go-march7th`，装 ruamel.yaml | 加 `--mirror` 换源 |
| 3 | `体检.py --修复`：pip 依赖 / chromium / chromedriver / 三月七 / 云游戏后端 | 看「[修复]」哪一行红 |
| 4 | 同上，自动下载浏览器（约 150MB） | 断网重跑，会续 |
| 5 | 同上，clone 小助手 + 生成 `本机路径.yaml` | 换目录见下 |
| 6 | 再体检一次，全 OK 才算成功 | 见「装不上怎么办」 |

幂等：已经装好的会跳过，重跑没事。

## 网络慢？先看数字再决定

全程约 1GB，来源分三块。**境外源上 0.6~1 MB/s 是正常水平，不是脚本卡住**：

| 来源 | 体积 | 典型速度 | 加速办法 |
|---|---|---|---|
| apt（ports.ubuntu.com） | ~140MB | 0.6 MB/s | 换国内源（省 1~2 分钟，不值当折腾） |
| pip（含 onnxruntime/opencv） | ~400MB | 看源 | `--cn` 自动走清华 |
| chromium + chromedriver | ~210MB | 0.6~1 MB/s | `--cn` 走 npmmirror，通常快好几倍 |
| 三月七小助手（git clone） | ~160MB | 看 GitHub | 没有可靠镜像，慢就慢慢下 |

```bash
bash 安装.sh --测速     # 先给每个源测速，自动挑最快的（十几秒）
bash 安装.sh --cn       # 不想测速就固定走国内镜像（pip 清华 + 浏览器 npmmirror）
```

`--测速` 会测这几个来源，**谁快用谁**，结果写进 `运行时/.源.json`：

| 类别 | 候选 |
|---|---|
| chromium / chromedriver | googleapis（官方）、registry.npmmirror.com、cdn.npmmirror.com |
| pip | pypi.org、清华、阿里、中科大 |
| apt | ports.ubuntu.com、清华、阿里（**只给建议，不自动改系统源**） |

实测会差很多：同一台机器上，chromium 在 googleapis 上 0.13MB/s、cdn.npmmirror 上 0.65MB/s；
pip 却反过来是 pypi.org 最快（0.77 对 0.17）。**不同网络不一样，所以要测，不能写死。**

下载时会打印进度和速率（`64/198MB 0.8MB/s`），**速率不为 0 就是在下**，别中断——
中途换源会从头再来。断了直接重跑，已下完的文件不会重下。

要单独指定地址（比如公司内网镜像），用环境变量覆盖：

```bash
CHROMIUM_URL=https://你的镜像/chrome-linux-arm64.zip bash 安装.sh
CHROMEDRIVER_URL=https://…/chromedriver-linux-arm64.zip
M7A_REPO=https://你的镜像/March7thAssistant.git
```

## 常用参数

```bash
bash 安装.sh --dry-run          # 只打印会做什么，不动系统
bash 安装.sh --cn               # 国内加速（pip 清华 + 浏览器 npmmirror）
bash 安装.sh --mirror https://pypi.tuna.tsinghua.edu.cn/simple
bash 安装.sh --系统              # 不用 venv，装到系统 Python（可能撞 PEP 668）
bash 安装.sh --venv ~/别的目录    # 换个 venv 位置
```

## 装完三步

```bash
source ~/.venv-dsh-go-march7th/bin/activate     # 每次新终端都要来一次
python3 运行时/跑任务.py --列表
python3 运行时/跑任务.py 日常                  # 第一次会停在扫码，见 README「三步跑起来」
```

> 之后所有 `python3 运行时/…` 都在**同一个 venv** 里跑，否则会找不到依赖。

## 装插件（在手机 App 里点按跑任务）

装完环境和浏览器，还能往手机 App 里装一个「三月七控制台」：输入框上方一个胶囊加一条状态条，
点开就是面板——选任务、开始/停止（同一个按钮）、AI 陪跑、介入记录、看日志、清理、
登录态都在里面，**不经过模型**，也不用敲命令。

```bash
bash 插件/装插件.sh
```

它只做两件事：在 `$DSH_HOME/dsh-go/plugins/dsh-go-march7th` 建一个指向 `插件/dsh-go-march7th` 的软链，
再 `dsh plugin --profile web add` 让 profile 收下（插件源码就在仓库里，不用另外下载）。

装完去 App 的「引擎」页重启一次引擎，输入框上方出现「三月七」。
第一次打开如果显示「还差 N 项」，点「体检」——它会把缺的依赖 / 浏览器 / 后端列出来，
按提示跑 `python3 运行时/体检.py --修复` 补完就行。

## 装不上怎么办

先看最后那行是哪个状态：

| 看到 | 意思 | 怎么办 |
|---|---|---|
| `[缺失] chromium binary` | 浏览器没下完 | 重跑 `bash 安装.sh`，下过的不再下 |
| `[缺失] 系统库` | 缺 X11/字体运行库 | 脚本会自动 `apt-get`；失败就照缺口自己装 |
| `[缺失] m7a 后端` | `control_backend` 不是 cloud | 手改 `~/March7thAssistant/userdata/config.yaml` |
| `全部源都慢` | 网络出口限制 | `bash 安装.sh --测速` 挑最快的；或自己用 `CHROMIUM_URL` / `M7A_REPO` 指定内网镜像 |
| `环境预检` 没过 | 容器没有 `/dev/shm`，Chrome 会 SIGTRAP | 让宿主挂 tmpfs 到 `/dev/shm` 或换环境；换浏览器版本没用 |
| `venv 建失败` | 缺 `python3-venv` / `python3.12-venv`（Debian 把 ensurepip 拆出去了） | `apt-get install -y python3-venv python3.12-venv` 后重跑 |
| `pip 装不上` | 网络/镜像 | 加 `--mirror` 重跑 |

路径不对（比如浏览器装在别处）：改 `运行时/本机路径.yaml` 五条路径，再跑
`python3 运行时/体检.py`。只有这个文件需要你手动维护。

## 手动装（脚本坏了的时候）

照着 [README.md](README.md) 的「0. 基础工具 ~ 6. 体检」六步做，内容一样，只是手打。
再不行就用体检当探针，它会把缺的每一项和该装的命令都打印出来：

```bash
python3 运行时/体检.py
```
