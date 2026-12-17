import json
import traceback

import paho.mqtt.client as mqtt
import pymysql
# PyCharm 2023.3 内置的 paho-mqtt 类型存根是 1.x 版本，实际安装的是 2.x，这里忽略误报
# noinspection PyUnresolvedReferences
from paho.mqtt.enums import CallbackAPIVersion

# 本机配置见 config.py（不入库）；首次使用请复制 config.example.py 为 config.py 并填写
from config import (
    MQTT_CLIENT_ID,
    MQTT_HOST,
    MQTT_PASSWORD,
    MQTT_PORT,
    MQTT_TOPIC,
    MQTT_USERNAME,
    MYSQL_CONFIG,
    MYSQL_TABLE,
)


def get_db_conn():
    """每次入库建立短连接，避免 MQTT 回调长期占用失效连接"""
    return pymysql.connect(**MYSQL_CONFIG)


def on_connect(client, _userdata, _flags, reason_code, _properties):
    print(f"[on_connect] reason_code={reason_code}")
    if reason_code == 0:
        print(f"Connected to EMQX, subscribing: {MQTT_TOPIC}")
        client.subscribe(MQTT_TOPIC, qos=1)
    else:
        print("Connect failed")


def on_message(_client, _userdata, msg):
    topic = msg.topic
    raw = msg.payload.decode("utf-8", errors="replace")
    print(f"[on_message] topic={topic}, payload={raw}")

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"JSON 解析失败，跳过入库: {e}")
        return

    if not isinstance(data, dict):
        print("payload 不是 JSON 对象，跳过入库")
        return

    # 从 payload 中取出需要入库的字段，例如：
    # {"device_id": "dev001", "temperature": 25.6, "humidity": 60}
    device_id = data.get("device_id")
    temperature = data.get("temperature")
    humidity = data.get("humidity")

    if device_id is None or temperature is None or humidity is None:
        print(f"缺少必要字段(device_id/temperature/humidity)，跳过入库: {data}")
        return

    try:
        conn = get_db_conn()
        try:
            with conn.cursor() as cur:
                # id 为自增主键不用传；created_at 由数据库 NOW() 生成
                # noinspection SqlNoDataSourceInspection
                sql = f"""
                    INSERT INTO {MYSQL_TABLE} (device_id, temperature, humidity, created_at)
                    VALUES (%s, %s, %s, NOW())
                """
                cur.execute(sql, (device_id, temperature, humidity))
        finally:
            conn.close()
        print("入库成功")
    except Exception:
        print("入库失败：")
        traceback.print_exc()


def main():
    # PyCharm 内置存根缺少 paho-mqtt 2.x 的 callback_api_version 参数，忽略误报
    # noinspection PyArgumentList,PyUnresolvedReferences
    client = mqtt.Client(
        callback_api_version=CallbackAPIVersion.VERSION2,
        client_id=MQTT_CLIENT_ID,
        protocol=mqtt.MQTTv311,
    )

    username = MQTT_USERNAME
    if username:
        client.username_pw_set(username, MQTT_PASSWORD)

    client.on_connect = on_connect
    client.on_message = on_message

    client.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
    client.loop_forever()   # 阻塞运行，自动处理重连/心跳


if __name__ == "__main__":
    main()