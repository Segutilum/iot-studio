# MQTTprj — MQTT 数据入库模块

订阅 EMQX 上的 MQTT 主题，把传感器上报的 JSON 数据写入 MySQL 的 `my_db.mqtt_data` 表。

## 消息格式

主题由 `config.py` 中的 `MQTT_TOPIC` 配置，payload 为 JSON 对象：

```json
{"device_id": "dev1", "temperature": 27.2, "humidity": 56.4, "co2": 640, "smoke": 0, "alarm": 0}
```

`device_id`、`temperature`、`humidity`、`co2`、`smoke`、`alarm` 六个字段缺一不可，否则会打印原因并跳过入库。

字段校验规则：

- `device_id` 为非空字符串，最长 64 个字符；
- `temperature` 为有限数字，范围 `[-100, 200]`；
- `humidity` 为有限数字，范围 `[0, 100]`；
- `co2` 为整数，范围 `[0, 100000]`；
- `smoke` 和 `alarm` 只能是 0（正常）或 1（烟雾/报警）。

`alarm` 由消息发送端按自己的规则计算（例如温度超过阈值或 `smoke = 1` 时置 1），订阅端只校验 0/1 并入库。

## 本地运行

1. 安装依赖：

   ```bash
   pip install -r requirements.txt
   ```

2. 配置：复制 `config.example.py` 为 `config.py`，填入本机 EMQX 和 MySQL 配置

   ```bash
   cp config.example.py config.py
   ```

3. 初始化数据库（新环境执行一次；脚本在 flaskProject/backend 里）：

   ```bash
   mysql -u root -p < ../flaskProject/backend/schema.sql
   ```

   已有 `my_db.mqtt_data` 表时，改为执行迁移脚本，为表增加 CO₂、烟感、报警字段：

   ```bash
   mysql -u root -p < ../flaskProject/backend/migrations/20261217_add_co2_smoke_alarm.sql
   ```

4. 启动：

   ```bash
   python mqtt_sub_mysql.py
   ```

## 配置说明

| 变量 | 说明 |
|---|---|
| `MQTT_HOST` / `MQTT_PORT` | EMQX 地址和端口 |
| `MQTT_TOPIC` | 订阅主题，例如 `sensor/#` |
| `MQTT_CLIENT_ID` | 客户端 ID，同一 Broker 下不要与其他客户端重复 |
| `MQTT_USERNAME` / `MQTT_PASSWORD` | EMQX 开启认证时填写，否则保持 `None` |
| `MYSQL_CONFIG` | MySQL 连接参数 |
| `MYSQL_TABLE` | 入库表名，默认 `mqtt_data` |

> `config.py` 含数据库密码，已被 `.gitignore` 忽略，**不要提交**。
