# 支持范围与验证依据

核心来自既有 `lierda-linux` 工具。1.1.0 包 / 0.2.0 工具增加原生 Windows USB/COM 身份识别、端口路径处理、Windows 启动器和跨平台文件处理。沿用已验证的板型、烧录协议、备份先于擦写及最终回读检查；平台支持不扩大目标硬件范围。

板型 **L-CT4IT00-YP00W-01_V04**；模组 **NT26F6D0**；软件族 **F6D_A**；产品 **EC718PM_PRD**；内部 Flash 4 MiB。GPIO/供电控制固定，不是通用 EC718PM 烧录器。项目目录名包含 STM32 不代表此模组用 STM32 工具烧录。

| 镜像 | 线性地址 | 原始偏移 | 容量 |
|---|---:|---:|---:|
| BL | `0x803000` | `0x3000` | `0x16000` |
| AP | `0x882000` | `0x82000` | `0x1bc000` |
| CP | `0x81e000` | `0x1e000` | `0x64000` |
| PKGFLXAPP | `0xa56000` | `0x256000` | `0xcb000` |

CP 也在 AP Flash。full 模式下原厂 agent 自动生成偏移 `0x0`、`0x1000` 的两个启动头，各 272 字节，工具精确比对完整头。其他未计划改动的字节，包括填充、保留区和校准区，与完整备份逐字节比对。

## 平台支持与验证范围

| 平台 | 使用方式 | 硬件验证 |
|---|---|---|
| Linux | Python 3.10+、pyserial 3.5、USB 串口驱动及权限 | 有下述 Ubuntu 历史实板记录 |
| Windows 10/11 x64 | 原生 Python 3.10+、pyserial 3.5、利尔达正常模式和下载模式 USB 串口驱动 | 尚未完成 Windows 实板烧录验证 |

Windows 用系统 USB 设备树验证 COM 口、接口编号和物理位置，不按名称或 COM 号猜测设备。Linux 继续使用 sysfs。两种平台均在身份缺失、接口错误或目标不唯一时拒绝操作。Windows/Linux 自动测试使用模拟设备；Windows 本机 API 冒烟检查只枚举设备树，不打开串口，不构成开发板通信或烧录验证。

自动测试配置覆盖 GitHub Actions 的 `ubuntu-latest`、`windows-latest` 和 Python 3.10 / 3.12。具体运行状态见 [GitHub Actions](https://github.com/ZhangRyan-hq/nt26-flash-agent/actions)；当前包测试数量及结果以 [PACKAGE_VALIDATION.json](../PACKAGE_VALIDATION.json) 为准。此配置不能说明所有 Windows 版本、USB 控制器或厂商驱动均已验收。

## 历史实机验证（2026-11-21）

Ubuntu 上已完成 OpenKit TCP 项目 3 的实际烧录、四镜像最终回读、两个启动头比对、全部保留区检查、复位及 AT 查询。

- 固件：`NT26FxDx_OpenKit_NT26F6D0_01.binpkg`，2,357,276 字节。
- 当时包 SHA256：`a56d1eb7ab03fea55cd22a0a688fbed616af55da644951392952ab05be14433e`。
- 历史版本响应：`F6D_A_V0101-1.7.4.0_appV01`。
- 摘要：[../tool/VALIDATION.json](../tool/VALIDATION.json)。以上是历史证据，不是下一次操作的默认目标或授权。

重编译后必须重新 inspect，不能照抄哈希。固件、完整设备备份、IMEI 和原始设备日志不放入此包。SIM 入网及 TCP 业务未完整验收。

## 离线验证

离线测试覆盖包格式、布局、CRC/封包、原厂参考向量、USB/多板选择、备份先于擦写、失败处理、最终镜像/启动头/保留区检查。测试使用模拟串口和内存板，不连接开发板。新增 Windows 设备树解析、COM 规范化、身份缺失/冲突处理等测试；Windows API 冒烟检查不打开端口。

原厂向量来自 Windows 工具纯数据函数的离线调用；测试不运行 Windows 二进制。随包 RAM agent 为原厂原件，50,788 字节，SHA256 为 `0db9e8f3462140c7c368723aa144b976ac033ae45fc6d37db5d959b1c9238019`；来源见 [../tool/assets/SOURCE.txt](../tool/assets/SOURCE.txt)。

本次打包验证见 [../PACKAGE_VALIDATION.json](../PACKAGE_VALIDATION.json)，与历史实机验证分开记录。本次未为 Windows 移植和打包再次操作或烧录开发板；历史 Ubuntu 实机结果不能迁移为 Windows 实机结论。
