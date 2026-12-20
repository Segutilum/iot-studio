# MQTT 环境传感器注入脚本

用 `paho-mqtt` 持续发布与后端 `MQTTprj` 契约对齐的 JSON 遥测报文：温湿度、CO₂ 数值平滑变化，默认约九成采样正常，偶发高温 / 高湿 / 高 CO₂ 报警和更醒目的烟雾报警。

## 目录结构

```text
config.example.py           # 配置模板（提交到仓库）
config.py                   # 本机配置（复制模板后修改，已被 .gitignore 忽略）
scripts/
  simulate_mqtt.py          # 注入脚本
  requirements.txt          # paho-mqtt 依赖
tests/
  test_simulate_mqtt.py     # 单元测试 + 本地 MQTT 端到端测试
docs/
  simulate_mqtt.md          # 本文档
data/
  sample_telemetry.jsonl    # 用固定种子生成的一组报文示例
```

## 快速开始

也可在登录后的 Web 看板点击“开启仿真”或各传感器异常按钮，无需单独运行本脚本。网页复用 `SensorSimulator.next_demo_sample()` 与 MQTT 客户端：正常模式随机变化，温度、湿度、CO₂、烟雾异常可独立开关或组合，温湿度有简化联动，撤除异常后逐步恢复；原命令行 `next_sample()` 的自然异常状态机不变。网页任务使用独立设备 `web-sim-001`，在 Flask 服务进程内运行，操作和配置见 `flaskProject/backend/README.md`。EMQX 和 MQTTprj 接收入库程序仍需先启动。

要求 Python 3.10+（已在 Python 3.12 验证），安装依赖：

```powershell
python -m pip install -r scripts/requirements.txt
```

### 1. 配置（可选）

不配置也能运行，使用与 `config.example.py` 一致的内置默认值。需要修改 broker 地址、topic、认证或模拟参数时：

```powershell
copy config.example.py config.py
```

编辑 `config.py`，确保 `MQTT_TOPIC` 与 `MQTTprj/config.py` 中订阅的 `MQTT_TOPIC` 一致（默认都是 `testtopic/1`）。

### 2. 持续注入

```powershell
python scripts/simulate_mqtt.py
```

默认每 2 秒向 `testtopic/1` 发布一条报文，`SIM_COUNT = 0` 表示一直运行；按 `Ctrl+C` 停止并正常断开。

### 3. 不连 broker，先看报文

```powershell
python scripts/simulate_mqtt.py --dry-run --count 5 --seed 42 --interval 0.01
```

`--dry-run` 只把 JSON Lines 打到标准输出（日志在标准错误），不会连接 MQTT。想直接看到烟雾和报警，可用固定种子 5 生成 160 条：

```powershell
python scripts/simulate_mqtt.py --dry-run --count 160 --interval 0.01 --seed 5
```

`data/sample_telemetry.jsonl` 就是这样生成的一组示例。

用 `mosquitto_sub` 验证发布：

```powershell
mosquitto_sub -h 127.0.0.1 -p 1883 -t 'testtopic/1' -v
```

## 报文契约（与 MQTTprj 对齐）

- **Topic**：默认 `testtopic/1`，在 `config.py` 中用 `MQTT_TOPIC` 修改，需与 `MQTTprj` 的订阅 topic 一致。
- **编码**：UTF-8、紧凑 JSON、单行；每条报文一个 JSON 对象。
- **字段集合固定为 6 个**：脚本内置校验器会拒绝多字段或少字段；后端 `MQTTprj` 也会拒绝缺少必需字段的报文。
- **`smoke` / `alarm` 必须是整数 `0` 或 `1`**（不能用 `true`/`false` 布尔值，`MQTTprj` 会拒绝布尔值）。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `device_id` | string | 设备 ID，1–48 位字母/数字/`.`/`_`/`-`，以字母或数字开头 |
| `temperature` | number | 温度，°C；范围 15–45，保留 1 位小数 |
| `humidity` | number | 相对湿度，%RH；范围 20–100，保留 1 位小数 |
| `co2` | integer | CO₂ 浓度，ppm；范围 350–5000 |
| `smoke` | integer | 烟雾标志：`1` 表示 `smoke_ppm >= 烟雾阈值`，否则 `0` |
| `alarm` | integer | 报警标志：任一报警条件成立为 `1`，否则 `0` |

正常样本：

```json
{"device_id":"demo-sensor-001","temperature":23.5,"humidity":52.0,"co2":652,"smoke":0,"alarm":0}
```

高温报警样本：

```json
{"device_id":"demo-sensor-001","temperature":32.4,"humidity":52.1,"co2":673,"smoke":0,"alarm":1}
```

烟雾报警样本：

```json
{"device_id":"demo-sensor-001","temperature":23.9,"humidity":52.1,"co2":673,"smoke":1,"alarm":1}
```

### 报警判定规则

默认阈值如下，均按**大于等于**判定；可在 `config.py` 或用命令行参数修改：

| 条件 | 默认阈值 | 影响字段 |
| --- | --- | --- |
| 烟雾：`smoke_ppm >= 阈值` | 100 ppm | `smoke=1`，`alarm=1` |
| 高温：`temperature >= 阈值` | 30.0 °C | `alarm=1` |
| 高 CO₂：`co2 >= 阈值` | 1000 ppm | `alarm=1` |
| 高湿：`humidity >= 阈值` | 80.0 %RH | `alarm=1` |

- 报文只包含后端需要的 6 个字段；`smoke_ppm` 和报警类型只在脚本内部用于判定与日志输出。
- 阈值必须落在安全可配置范围内：温度 20–43 °C、湿度 30–95 %RH、CO₂ 500–4500 ppm、烟雾 10–1500 ppm；越界会直接报错，避免异常事件永远无法越过阈值。
- `validate_payload()` 会检查字段集合、类型、范围，以及 `alarm` 是否与 `smoke`、测量值和阈值一致；`SensorSimulator.next_sample()` 返回前会调用它，发出的每条报文都通过校验。

## 模拟逻辑

为了“像真实传感器”，数值不是每次独立随机，而是带状态地演化：

1. **正常基线**：以 23.5 °C、52 %RH、650 ppm CO₂、0.8 ppm 烟雾为中心，叠加缓慢周期漂移，再用均值回归随机游走（OU 过程）和小幅高斯噪声生成读数，相邻采样平滑且自然漂移。
2. **事件状态机**：`正常/等待` → `异常事件` → `恢复` → `冷却` → `正常/等待`。
   - 空闲且冷却结束时，每个采样点有 `smoke_chance`（默认 1.2%）的概率开启烟雾事件；若没有，则有 `alarm_chance`（默认 1.5%）的概率开启非烟雾报警事件（高温 40% / 高 CO₂ 35% / 高湿 25%）。
   - 事件持续 `episode_min_ticks`–`episode_max_ticks` 个采样（默认 4–8 个），期间目标传感器值快速逼近明显越限的目标值；其余传感器继续正常波动。
   - 事件结束后所有指标回归正常基线，回到基线附近后冷却 `cooldown_ticks` 个采样（默认 10 个），才会再次抽取事件。
   - 初始时先冷却 `cooldown_ticks` 个采样，所以默认前约 20 秒（2 秒间隔）不会有异常。
3. **报警由发布值决定**：先按传感器精度取整，再根据取整后的数值和阈值推导 `smoke` / `alarm`，不会出现“显示 29.9 °C 却报警”的不一致。
4. **默认节奏**：在 2 秒间隔、默认概率和冷却下，长期平均约 90% 的采样为正常，约每 2 分钟出现一次报警区段，其中烟雾约每 4–5 分钟一次。可用 `--seed` 复现，用概率 / 冷却参数调节频率。

## 配置与参数

默认值按以下优先级确定：**命令行参数 > 环境变量 > config.py > 内置默认**。

`config.py` 配置项（与 `config.example.py` 一致）：

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `MQTT_HOST` / `MQTT_PORT` | `127.0.0.1` / `1883` | broker 地址和端口 |
| `MQTT_TOPIC` | `testtopic/1` | 发布 topic，需与 `MQTTprj` 一致 |
| `MQTT_USERNAME` / `MQTT_PASSWORD` | `None` | broker 认证信息，密码不会写入日志 |
| `MQTT_CLIENT_ID` | `None` | 不填则每次随机生成 `sim-xxxxxxxxxxxx` |
| `MQTT_QOS` / `MQTT_KEEPALIVE` | `0` / `30` | QoS 与心跳 |
| `MQTT_TLS` / `MQTT_CA_CERTS` | `False` / `None` | TLS 开关与 CA 证书路径 |
| `SIM_DEVICE_ID` | `demo-sensor-001` | 设备 ID |
| `SIM_INTERVAL` | `2.0` | 发布间隔秒数 |
| `SIM_COUNT` | `0` | 发送条数上限；`0` 表示持续运行 |
| `SIM_SEED` | `None` | 随机种子 |
| `SIM_SMOKE_CHANCE` / `SIM_ALARM_CHANCE` | `0.012` / `0.015` | 空闲采样点触发事件概率 |
| `SIM_EPISODE_MIN_TICKS` / `SIM_EPISODE_MAX_TICKS` | `4` / `8` | 异常事件持续采样数 |
| `SIM_COOLDOWN_TICKS` | `10` | 恢复后至少保持正常的采样数 |
| `SIM_TEMP_THRESHOLD` / `SIM_HUMIDITY_THRESHOLD` | `30.0` / `80.0` | 高温 / 高湿阈值 |
| `SIM_CO2_THRESHOLD` / `SIM_SMOKE_THRESHOLD` | `1000` / `100.0` | 高 CO₂ / 烟雾阈值 |

命令行参数与环境变量同名（`MQTT_*` / `SIM_*`），可用 `python scripts/simulate_mqtt.py --help` 查看完整列表。`VD_INJECT_CONFIG` 环境变量可指定其他配置文件路径（测试用）。

## 测试

在 `vd_inject` 目录执行：

```powershell
python -m unittest discover -s tests -v
```

测试覆盖：

- 正常随机游走的范围、平滑性、6 字段报文合法性（`smoke`/`alarm` 为整数 0/1）；
- 强制烟雾事件 → 烟雾报警 → 自动恢复 → 冷却；
- 强制非烟雾事件，覆盖高温 / 高 CO₂ / 高湿三种报警；
- 自定义阈值、随机种子复现；
- 校验器对缺字段、多字段、越界、布尔 `smoke`/`alarm`、报警不一致的拒绝；
- `config.py` 读取、配置默认值、环境变量与命令行优先级、非法参数与密码不回显；
- 内置极简本地 MQTT broker 端到端测试：默认 QoS 0 发到 `testtopic/1`，以及用户名密码、QoS 1、自定义 topic。

## 排查

- **`ConnectionRefusedError`**：确认 EMQX / broker 已启动、`MQTT_HOST` / `MQTT_PORT` 正确；脚本返回码为 2。
- **认证失败**：日志会提示 broker 拒绝连接及 reason code；核对 `MQTT_USERNAME` / `MQTT_PASSWORD`，不要把 `config.py` 提交到仓库。
- **`No module named 'paho'`**：执行 `python -m pip install -r scripts/requirements.txt`；仅 `--dry-run` 不依赖 paho 也能运行。
- **数据库没有新数据**：确认 `MQTTprj/config.py` 的 `MQTT_TOPIC` 与注入脚本的 `MQTT_TOPIC` 一致（默认 `testtopic/1`）；确认注入报文里 `smoke`/`alarm` 是整数 `0/1`（本脚本已对齐）。
- **Windows 控制台乱码**：脚本启动时把 stdout/stderr 重配为 UTF-8；仍有问题可执行 `chcp 65001` 或设置 `PYTHONUTF8=1`。
- **想调整报警频率**：改 `SIM_SMOKE_CHANCE` / `SIM_ALARM_CHANCE`；想连续报警更多可减小 `SIM_COOLDOWN_TICKS` 或缩短 episode。
