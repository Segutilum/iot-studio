"""注入脚本配置模板。

复制为 config.py 后按需修改；config.py 已被 .gitignore 忽略，不要提交。
不复制也能运行，此时使用内置默认值（与本文件一致）。
命令行参数 / 环境变量优先于本文件。
"""

# ========= MQTT 连接 =========
MQTT_HOST = "127.0.0.1"          # EMQX 地址，需与 MQTTprj/config.py 一致
MQTT_PORT = 1883
MQTT_TOPIC = "testtopic/1"       # 需与 MQTTprj 订阅的 MQTT_TOPIC 一致
MQTT_USERNAME = None             # broker 开启认证时填写
MQTT_PASSWORD = None
MQTT_CLIENT_ID = None            # 不填则每次随机生成 sim-xxxxxxxxxxxx
MQTT_QOS = 0
MQTT_KEEPALIVE = 30
MQTT_TLS = False
MQTT_CA_CERTS = None             # TLS 自签/私有 CA 证书路径

# ========= 模拟设备 =========
SIM_DEVICE_ID = "demo-sensor-001"
SIM_INTERVAL = 2.0               # 发布间隔（秒）
SIM_COUNT = 0                    # 0 表示持续运行，Ctrl+C 停止
SIM_SEED = None                  # 随机种子，便于复现

# 空闲采样点触发异常事件的概率
SIM_SMOKE_CHANCE = 0.012
SIM_ALARM_CHANCE = 0.015
SIM_EPISODE_MIN_TICKS = 4
SIM_EPISODE_MAX_TICKS = 8
SIM_COOLDOWN_TICKS = 10

# 报警阈值（达到或超过即报警）
SIM_TEMP_THRESHOLD = 30.0
SIM_HUMIDITY_THRESHOLD = 80.0
SIM_CO2_THRESHOLD = 1000
SIM_SMOKE_THRESHOLD = 100.0
