# MQTTprj — MQTT 数据入库模块

订阅 EMQX 上的 MQTT 主题，把传感器上报的 JSON 数据写入 MySQL 的 `my_db.mqtt_data` 表。

## 消息格式

主题由 `config.py` 中的 `MQTT_TOPIC` 配置，payload 为 JSON 对象：

```json
{"device_id": "dev001", "temperature": 25.6, "humidity": 60}
```

`device_id`、`temperature`、`humidity` 三个字段缺一不可，否则会跳过入库。

## 本地运行

1. 安装依赖：

   ```bash
   pip install -r requirements.txt
   ```

2. 配置：复制 `config.example.py` 为 `config.py`，填入本机 EMQX 和 MySQL 配置

   ```bash
   cp config.example.py config.py
   ```

3. 初始化数据库（只需执行一次，脚本在 flaskProject 里）：

   ```bash
   mysql -u root -p < ../flaskProject/schema.sql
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
