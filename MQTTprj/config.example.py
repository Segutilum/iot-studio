"""MQTT 与 MySQL 配置模板

复制本文件为 config.py，并填入本机实际配置。
config.py 已被 .gitignore 忽略，不要提交到 GitHub。
"""
from pymysql.cursors import DictCursor

# ========= MQTT 配置 =========
MQTT_HOST = "127.0.0.1"       # EMQX 地址，改成你的
MQTT_PORT = 1883
MQTT_TOPIC = "testtopic/1"         # 订阅主题，改成你的，例如 "sensor/#"
MQTT_CLIENT_ID = "pycharm_mqtt_consumer_001"
MQTT_USERNAME: str | None = None   # 如果 EMQX 开了认证，填用户名
MQTT_PASSWORD: str | None = None


# ========= MySQL 配置 =========
MYSQL_CONFIG = {
    "host": "127.0.0.1",
    "port": 3306,
    "user": "root",
    "password": "your_password",   # 改成你的密码
    "database": "my_db",
    "charset": "utf8mb4",
    "autocommit": True,
    "cursorclass": DictCursor,
}

# 你的数据表名，改成实际的表名
MYSQL_TABLE = "mqtt_data"
