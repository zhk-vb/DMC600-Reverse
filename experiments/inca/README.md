# DMC-600 INCA 实验桥接

用 Windows 本机的 XCP on Ethernet（TCP）把 DMC-600 接入 INCA。桥接默认监听 `127.0.0.1:15555`，INCA 中将它配置为单独的只读测量设备。ES592 的物理连接和 INCA 设备配置沿用现有设置。

日常使用可直接在仪表盘点击「启动 INCA 输出」，让 INCA 与仪表盘共用 BLE 连接。下文的命令行桥接可独立使用，适合无仪表盘的采集或回放调试。

## 启动

先安装仓库 `requirements.txt` 中的依赖。回放模式会循环播放演示数据，便于配置 INCA。

```powershell
python experiments/inca/bridge.py --replay samples/demo.csv --loop
```

实时模式下打开万用表并释放手机或仪表盘占用的 BLE 连接，再运行桥接。多台万用表同时开机时使用 `--address` 指定设备。

```powershell
python experiments/inca/bridge.py
```

启动会在当前目录生成 `DMC600.a2l`。可用 `--a2l-only` 只生成文件，或用 `--port` 更换监听端口。A2L 中的端口会随命令自动更新。用 `Ctrl+C` 停止桥接。

## INCA 配置

1. 在数据库管理器导入 `DMC600.a2l` 作为测量项目。
2. 在现有工作区的副本中添加一个独立的 Ethernet XCP 设备，将 A2L 分配给该设备。目标地址为 `127.0.0.1`，传输类型为 TCP，端口默认为 `15555`。
3. 在 Experiment 中选择 `DMC600_*` 变量，选择 `DMC600_200ms`（5 Hz）或 `DMC600_500ms`（2 Hz）。两个测量周期都可使用所有通道，A2L 给出的默认周期为 500 ms。
4. 回放时先观察 `DMC600_Voltage_V` 和 `DMC600_Status`，再将万用表信号和现有 ECU 信号加入同一个记录器。若万用表是辅助信号，可以在该 XCP 设备的 `Meas. failure behavior` 中选择 `Ignore after failure`，避免桥接未启动时中断整场测量。

## 通道和时间

沿用 ASCII 的 12 个通道和单位。每个通道均用 64 位浮点表示。

| 通道（省略 `DMC600_`） | 含义 |
| --- | --- |
| `Voltage_V`、`Current_A`、`Power_W` | 电压、电流、功率，同测档可同时出现 |
| `Resistance_Ohm`、`Capacitance_F`、`Frequency_Hz` | 电阻、电容、频率 |
| `Temperature_degC`、`Temperature_degF` | 按当前温度单位发布 |
| `Mode` | 仪表功能码 |
| `Status` | 0 有效，1 超量限，2 无效或暂时无数据 |
| `Hold` | 0 松开，1 保持，未知为 NaN |
| `UTC_s` | 电脑收到该 BLE 帧时的 Unix 秒，回放为 NaN |

当前档位没有的值为 NaN。蓝牙断开或连续约 2 秒无测量帧时，桥接继续在线并发送无效状态，直到收到新帧。

200 ms 和 500 ms 是 XCP 的取样周期。两者读取同一份最新 BLE 样本。BLE 默认每 200 ms 查询，可通过 `--ble-query-ms 500` 调整。相邻 XCP 样本可以来自同一 BLE 帧。XCP 帧时间戳是电脑端取样时间，`UTC_s` 是收到 BLE 帧的时间。
