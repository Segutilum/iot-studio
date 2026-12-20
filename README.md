# 传感器实时监控系统（iot-studio）

工程实训项目：通过 MQTT 采集传感器数据写入 MySQL，再用 Flask + ECharts 做实时监控看板。

## 系统架构

```
传感器/设备 ──MQTT──▶ EMQX ──订阅──▶ MQTTprj ──写入──▶ MySQL (my_db.mqtt_data) ──查询──▶ flaskProject ──HTTP──▶ 浏览器看板
```

`mqtt_data` 字段：`device_id`、`temperature`、`humidity`、`co2`、`smoke`、`alarm`、`created_at`。MQTT 消息格式见 [MQTTprj/README.md](MQTTprj/README.md)，表结构和接口字段见 [flaskProject/backend/README.md](flaskProject/backend/README.md)。

## 目录结构

| 目录 | 说明 |
|---|---|
| `flaskProject/` | Web 后端（Flask）+ 前端看板（ECharts），详见 [flaskProject/backend/README.md](flaskProject/backend/README.md) |
| `MQTTprj/` | MQTT 订阅客户端，把传感器 JSON 数据写入 MySQL，详见 [MQTTprj/README.md](MQTTprj/README.md) |

## 快速开始

环境要求：Python 3.10+、MySQL 8+、EMQX（或任意 MQTT Broker）。

### 1. 获取代码

```bash
git clone https://github.com/Segutilum/iot-studio.git
cd iot-studio
```

### 2. 初始化数据库

```bash
mysql -u root -p < flaskProject/backend/schema.sql
```

已有数据库不要重复执行 `schema.sql`，改为执行迁移脚本，增加 CO₂、烟感、报警字段：

```bash
mysql -u root -p < flaskProject/backend/migrations/20261217_add_co2_smoke_alarm.sql
```

### 3. 运行 MQTT 入库模块

```bash
cd MQTTprj
python -m venv .venv
# Windows 激活：.venv\Scripts\activate    macOS/Linux：source .venv/bin/activate
pip install -r requirements.txt
cp config.example.py config.py    # Windows 可用 copy config.example.py config.py
# 编辑 config.py，填入本机 EMQX 和 MySQL 配置
python mqtt_sub_mysql.py
```

### 4. 运行 Web 看板

```bash
cd flaskProject
python -m venv .venv
# 激活虚拟环境同上
pip install -r backend/requirements.txt
cp backend/config.example.py backend/config.py    # 编辑并填入本机 MySQL 密码
python backend/app.py
```

浏览器访问 <http://127.0.0.1:5000/>

登录后可点击 **开启仿真** 发送正常随机数据，温度、湿度、CO₂、烟雾各有独立异常开关，可单独触发或叠加，数据连续变化并按实际值判断报警；点击“恢复全部”逐渐恢复。开启按钮运行后变为“停止仿真”；图表会自动选择 `web-sim-001` 测试设备。网页复用 `vd_inject` 模型，仍通过 EMQX 和 MQTTprj 入库，因此请先启动步骤3的 MQTT 接收程序。升级后需重新安装 `backend/requirements.txt` 并重启 Flask。仿真配置见 [网页仿真说明](flaskProject/backend/README.md#网页仿真按钮)。

首次访问会进入登录页，可点击“注册账号”创建账号后查看原有看板。已有数据库只需在原配置对应的数据库中执行 `flaskProject/backend/migrations/20261217_add_users.sql` 新增账号表，数据库连接配置和传感器表保持原样。请勿为增加账号功能重复执行含示例数据的 `schema.sql`。详见 [账号功能说明](flaskProject/backend/README.md#账号功能已有项目升级)。

## 协作约定

完整的协作与改动规范见 **[CONTRIBUTING.md](CONTRIBUTING.md)**，要点：

- `main` 分支保持可运行，禁止直接 push，只通过 Pull Request 合入
- 从最新 `main` 切出 `feature/xxx`、`fix/xxx` 分支开发，小步提交
- 提交信息格式 `<type>(<scope>): <说明>`，前缀用 `feat:` / `fix:` / `docs:` 等
- 通过 Pull Request 合并，至少 1 名队友 Review 并 Approve
- **不要提交** `config.py`、`.venv/`、`.idea/`、`__pycache__/`（均已在 `.gitignore` 忽略）
