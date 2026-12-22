# CAN Host Tool 软件架构说明

> 本文依据公开仓库当前 `main` 分支源码整理。图中展示的是代码职责和主要数据流，不代表安全认证架构或经过第三方审计的设计。

![CAN Host Tool software architecture](architecture.svg)

## 1. 模块职责

| 模块 | 文件 | 职责 |
|---|---|---|
| UI / 应用编排 | `can_host/app.py` | Tkinter 主窗口、页面构建、用户事件、设备连接、队列消费、实时数据和日志视图 |
| 设备驱动 | `can_host/drivers.py` | 通过 `ctypes` 封装 ZLG `ZCAN_*` 与 VCI `VCI_*` 接口；提供后台接收线程、演示帧及日志回放 |
| 协议模型 | `can_host/protocol.py` | 加载 JSON / DBC 解析结果，统一管理 Message、Signal、节点和报文索引 |
| DBC 解析 | `can_host/dbc.py` | 解析项目实现覆盖的 DBC 定义并转换为统一协议数据结构 |
| 接收解码 | `can_host/decoder.py` | 表示 CAN Frame；拆解 29 位扩展帧 ID；按 Intel / Motorola 位序提取信号并换算物理值、枚举和无效值 |
| 发送组帧 | `can_host/write.py` | 将信号值写入数据位段，构造 29 位 CAN ID、读帧和写帧 |
| 日志处理 | `can_host/logs.py` | 导入 XLSX / CSV / TXT 日志为 Frame，并将解码结果导出 CSV |

## 2. 主要数据流

### RX：接收与展示

1. `ZlgZcanBackend` 或 `ZlgVciBackend` 调用厂商 DLL 读取 CAN 帧。
2. `Receiver` 后台线程轮询后端，将 Frame 放入 `queue.Queue`。
3. `App.pump()` 由 Tkinter `after(60, ...)` 定时调度，消费队列（单轮最多处理 400 帧）。
4. `decoder.decode()` 根据统一协议模型解析帧 ID、信号位段、物理值和枚举。
5. 解析结果刷新实时数据视图，并进入按 CAN ID 聚合的日志视图。

### TX：用户操作与发送

1. 用户在功能开关、参数编辑或手动发送页面发起操作。
2. `write.py` 根据协议模型构造信号负载与 29 位扩展帧 ID。
3. 应用层调用当前硬件后端的发送接口。
4. 发送帧也进入应用内的记录与状态处理流程。

### 日志导入与回放

1. `logs.py` 从 XLSX / CSV / TXT 表格中识别 CAN ID、数据字节、时间戳和方向。
2. 解析后的 Frame 交由 `ReplayPlayer` 按时间戳放入同一 `queue.Queue`。
3. 后续复用 RX 解码和界面展示链路，便于离线复现与分析。

## 3. 协议配置与 DBC

- 默认演示配置位于 `protocol/protocol.json`。
- 连接页面可载入外部 `.dbc` 文件；`dbc.py` 将解析结果转换为 `Protocol` 使用的统一对象。
- 当前解析器实现覆盖 BO_、SG_、VAL_、VAL_TABLE_、CM_ BO_、CM_ SG_ 和 GenMsgCycleTime 等常用定义。它不是对全部 DBC 扩展语法的完整实现。
- 信号定义包含位起点、长度、字节序、符号、系数、偏移、单位和枚举等字段，供解码与组帧共用。

## 4. 并发模型

真实硬件接收由 daemon 线程执行；UI 主线程通过线程安全队列取帧并更新 Tkinter 控件，避免在 UI 线程中直接阻塞等待硬件读取。演示帧和导入日志回放也复用该队列，使真实接收与离线演示尽量使用一致的数据处理路径。

## 5. 当前实现边界

请在技术交流、简历和作品集展示中准确描述以下范围：

- **经典 CAN：** 当前收发数据路径按最多 8 字节负载实现；尚未实现 CAN FD 64 字节数据帧收发。部分 CAN FD 适配器型号出现在设备型号列表中，不等同于 CAN FD 帧能力已实现。
- **OTA：** 当前 OTA 页面是界面预览，不执行真实固件刷写，也没有实现 Bootloader 刷写时序。
- **DBC：** 当前为项目所需常用语法的解析实现，不应表述为完整兼容全部 DBC 标准扩展。
- **测试：** 仓库中的自检脚本主要验证离线协议解码、组帧、GUI 交互与模拟数据流程；它们不等同于真实车辆环境下的硬件压力测试。

## 6. 离线验证

在 Windows 环境、Python 3.9+ 下，可按 README 的测试命令执行离线验证。无硬件演示模式使用仓库内虚构协议与合成数据，不需要连接真实车辆或导入企业数据。
