# NT26 烧录工具 · Windows / Linux · Agents 调用包

原生 Python 命令行烧录工具，支持 **Windows 10/11 x64 和 Linux**，也可供 Agents 调用。目标为 **L-CT4IT00-YP00W-01_V04 开发板上的 NT26F6D0 / F6D_A / EC718PM_PRD**，固件为已验证四镜像布局的 v111 `.binpkg`。不需要 Wine；当前提供源码和命令行入口，不含独立 `.exe` 或图形界面。

工具版本 **0.2.0**，Agent 分发包版本 **1.1.0**。Windows 版新增原生 USB/COM 身份识别、COM 端口调用及启动脚本，保留烧录前完整 4 MiB 备份、回读校验和校准区保护。

下载：[1.1.0 完整 ZIP 包](releases/nt26-flash-agent-1.1.0.zip) · [ZIP SHA256](releases/nt26-flash-agent-1.1.0.zip.sha256)。点击 ZIP 文件页中的下载按钮后解压，或通过 Git 克隆本仓库。

**验证范围：已有 Ubuntu 实板烧录记录；Windows 尚未完成连接开发板的实际烧录验证。** Windows/Linux 自动测试结果见 [GitHub Actions](https://github.com/ZhangRyan-hq/nt26-flash-agent/actions) 和 [PACKAGE_VALIDATION.json](PACKAGE_VALIDATION.json)。离线测试通过不能替代 Windows USB 驱动、设备复位及实板通信验收。

发布前已通过 [4 组自动验证](https://github.com/ZhangRyan-hq/nt26-flash-agent/actions/runs/46241515549)：Windows/Linux × Python 3.10/3.12。每组收集 115 项测试；Windows 通过 114 项、跳过 1 项 Linux 专用测试，Linux 通过 113 项、跳过 2 项 Windows 原生测试。Windows 原生设备 API、`.cmd` 启动器、中文空格路径和 ZIP 完整性均已检查，未进行实板烧录。

## Windows 安装

1. 将完整源码包解压到本地目录，例如 `C:\Tools\nt26-flash-agent`，保留 `tool`、`scripts`、`references` 等子目录。
2. 安装 **Python 3.10 或更新版本**，并确保 `py -3 --version` 可用。若没有 Python Launcher，可将下列创建环境命令中的 `py -3` 换为 `python`。
3. 安装利尔达提供的、适用于该模组的 Windows USB 串口驱动。正常模式 USB ID 是 **3505:0003**，下载模式是 **17d1:0001**，两种模式均需被驱动正确识别。本包不附带或自动安装驱动。
4. 在包根目录打开 PowerShell，运行：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/check-environment.py
.\.venv\Scripts\python.exe scripts/self-test.py
.\.venv\Scripts\python.exe scripts/nt26-flash --version
```

依赖固定为 **pyserial 3.5**。以上命令直接使用虚拟环境解释器，不需要执行 `Activate.ps1` 或修改 PowerShell 执行策略。环境自检只读取文件和检查依赖，不打开串口；退出码 0 不代表设备已连接或驱动已验收。`SHA256SUMS` 用于发现文件缺失或损坏，不是数字签名。

便捷入口 `scripts\nt26-flash.cmd` 优先使用包内 `.venv`，其次尝试 `py -3`、`python`；不会自行安装依赖。例如：

```powershell
.\scripts\nt26-flash.cmd --help
.\scripts\nt26-flash.cmd devices
```

## Windows 使用步骤

以下从包根目录执行。示例中的 `COM7`、`COM12` 和固件路径必须替换为本机实际值。

```powershell
# 只枚举串口，不打开端口
.\.venv\Scripts\python.exe scripts/nt26-flash devices

# 只检查固件文件，不接触开发板
$nt26Firmware = 'C:\Firmware\NT26FxDx_OpenKit_NT26F6D0_01.binpkg'
$nt26PlanText = & .\.venv\Scripts\python.exe scripts/nt26-flash inspect $nt26Firmware --mode full
if ($LASTEXITCODE -ne 0) { throw '固件检查失败，请检查错误信息。' }
$nt26Plan = $nt26PlanText | ConvertFrom-Json
$nt26Plan

# 仅对枚举确认的 AT 接口查询版本
.\.venv\Scripts\python.exe scripts/nt26-flash probe --at-port COM7
```

从 `devices` 输出中选择 `role="runtime"`、`interface_number=3` 且 `physical_location` 非空的接口。**不要凭 COM 编号或设备名称猜测 AT 口**；同一模组的其他串口不能发送 AT 指令。支持 `COM3`、`COM10` 等端口，Windows 身份由系统 USB 设备树核实。工具在切换下载模式后按同一 USB 物理位置重新寻找设备，COM 编号可以改变。

下面命令会覆盖选定范围内的板上程序，只在已确认固件、板卡和烧录模式后执行。保持 `$nt26Plan` 为刚才 `inspect` 的结果，并查看其中的计划：

```powershell
# 父目录可以已存在；本次备份子目录必须是全新的
New-Item -ItemType Directory -Force 'C:\NT26-Backups' | Out-Null
$nt26Backup = 'C:\NT26-Backups\run-' + [guid]::NewGuid().ToString('N')

.\.venv\Scripts\python.exe scripts/nt26-flash flash $nt26Firmware `
  --mode full --at-port COM7 --enter-rom `
  --confirm-sha256 $nt26Plan.package_sha256 --backup-dir $nt26Backup
if ($LASTEXITCODE -ne 0) { throw '烧录未成功，请保留日志和备份。' }
Get-Content -Raw (Join-Path $nt26Backup 'success.json') | ConvertFrom-Json
```

`--enter-rom` 允许 AT 复位进入下载模式，随后由工具追踪新下载端口。**如果板子已经在下载模式**，先重新运行 `devices`，用 `--port COM12` 替换上述 `--at-port COM7 --enter-rom`，不要使用已经消失的 AT 口。请保持同一 USB 插口连接，关闭占用串口的终端和原厂烧录工具。

仅更新应用时，在 `inspect` 和 `flash` 两处都使用 `--mode app`。工具会先核对板上 BL/AP/CP 与包内一致，不匹配则在擦写前停止。不能为绕过失败而擅自改成 `full`。

成功须同时满足：进程退出码为 0，输出中的 `success`、`readback_verified`、`generated_headers_verified`、`preserved_regions_verified`、`reset_acknowledged` 均为 `true`，且新备份目录内存在 `success.json`。备份和回读耗时较长，有进度时请保持运行。保留最早的完整备份；完整备份可能包含设备私有数据，Windows 下请放在当前用户的受限目录中并管理好访问权限。

## Linux 安装与使用

环境要求：Python 3.10+、pyserial 3.5、相应 USB 串口驱动和访问权限。Ubuntu 可安装系统依赖：

```bash
sudo apt install python3-serial
python3 scripts/check-environment.py
python3 scripts/self-test.py
python3 scripts/nt26-flash devices
python3 scripts/nt26-flash inspect /absolute/path/firmware.binpkg --mode full
python3 scripts/nt26-flash probe --at-port /dev/ttyUSB1
```

`/dev/ttyUSB1` 仅为示例，必须替换为枚举得到的接口 03 端口；原开发机的 `/dev/nt26-at` 别名并非标准路径。也可建立虚拟环境：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/check-environment.py
.venv/bin/python scripts/nt26-flash --version
```

Linux 和 Windows 使用相同的 CLI 参数、备份格式及成功判据。Linux 完整烧录示例见 [CLI 使用说明](references/cli.md)。Linux 用 sysfs 核实接口和物理位置；Windows 用系统设备 API。身份缺失或多板选择不明确时，工具拒绝操作。

## 交给 Agents

将完整包目录交给 Agent，让它先读 [SKILL.md](SKILL.md)；机器入口和副作用定义见 [agent-tool.json](agent-tool.json)。可复制以下任务模板并替换尖括号内容：

> 请使用 `<包的绝对路径>/SKILL.md` 中的流程，检查 `<固件的绝对路径>.binpkg`，先给出设备识别和离线烧录计划。仅在我明确要求烧录时执行 flash。

安装为 Codex Skill 时，将完整 `nt26-flash-agent` 文件夹放到当前客户端配置的 skills 目录，再通过 `$nt26-flash-agent` 调用。不能只复制 `SKILL.md`；已有同名目录时先检查版本。无需安装 Skill 也能直接调用 CLI，不需要 MCP 服务。

Agent 应使用参数数组和实际 Python 解释器路径启动脚本；Windows 优先使用 `<包根目录>\.venv\Scripts\python.exe`，Linux 可使用 `<包根目录>/.venv/bin/python`。命令成功时 stdout 为一个 JSON 值，进度和错误在 stderr；`--help` / `--version` 为普通文本。

## 包内容与验证边界

```text
nt26-flash-agent/
├── SKILL.md                  Agent 工作流程
├── agent-tool.json           命令、参数、输出及副作用契约
├── scripts/                  CLI、Windows 启动器、自检及离线测试
├── references/               CLI、恢复、验证说明
├── agents/openai.yaml        Codex Skill 展示信息
├── tool/nt26flash/           Python 实现和平台设备识别
├── tool/assets/              已固定 SHA256 的原厂 RAM agent
├── tool/tests/               离线测试与原厂参考向量
├── requirements.txt          pyserial 3.5
└── SHA256SUMS                分发文件完整性清单
```

`scripts/self-test.py` 使用模拟设备，不烧录实板。`PACKAGE_VALIDATION.json` 记录本次分发包验证；[tool/VALIDATION.json](tool/VALIDATION.json) 记录 **2026-11-21 Ubuntu 实板烧录**，不代表 Windows 硬件已经验收。验证依据见 [references/validation.md](references/validation.md)，故障处理见 [references/recovery.md](references/recovery.md)。本工具没有独立原始备份恢复、全片擦除或任意 AT 命令入口。

固件 `.binpkg` 和板上 Flash 备份由使用者独立保存，不包含在此包中。原厂 RAM agent 并非开源文件，来源和权利说明在 [tool/assets/SOURCE.txt](tool/assets/SOURCE.txt)；上游代码许可证在 [tool/THIRD_PARTY_NOTICES.txt](tool/THIRD_PARTY_NOTICES.txt)。
