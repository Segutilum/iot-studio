import json
import math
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


REQUIRED_FIELDS = ("device_id", "temperature", "humidity", "co2", "smoke", "alarm")
TEMPERATURE_RANGE = (-100.0, 200.0)
HUMIDITY_RANGE = (0.0, 100.0)
CO2_RANGE = (0, 100000)


def _require_float(value, field):
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} 必须是数字")
    try:
        result = float(value)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{field} 必须是数字，收到 {value!r}") from e
    if not math.isfinite(result):
        raise ValueError(f"{field} 必须是有限数字")
    return result


def _require_int(value, field):
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} 必须是整数")
    try:
        number = float(value)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{field} 必须是整数，收到 {value!r}") from e
    if not math.isfinite(number) or not number.is_integer():
        raise ValueError(f"{field} 必须是整数，收到 {value!r}")
    return int(number)


def _check_range(value, field, low, high):
    if not low <= value <= high:
        raise ValueError(f"{field} 超出合理范围 [{low}, {high}]，收到 {value}")
    return value


def parse_message(raw):
    """解析并校验一条传感器消息，返回要入库的字段。"""
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("payload 不是 JSON 对象")

    missing = [key for key in REQUIRED_FIELDS if key not in data]
    if missing:
        raise ValueError("缺少字段：" + ", ".join(missing))

    device_id = data["device_id"]
    if not isinstance(device_id, str) or not device_id.strip():
        raise ValueError("device_id 必须是非空字符串")
    device_id = device_id.strip()
    if len(device_id) > 64:
        raise ValueError("device_id 超过 64 个字符")

    temperature = _check_range(
        _require_float(data["temperature"], "temperature"),
        "temperature",
        *TEMPERATURE_RANGE,
    )
    humidity = _check_range(
        _require_float(data["humidity"], "humidity"),
        "humidity",
        *HUMIDITY_RANGE,
    )
    co2 = _check_range(_require_int(data["co2"], "co2"), "co2", *CO2_RANGE)

    smoke = _require_int(data["smoke"], "smoke")
    if smoke not in (0, 1):
        raise ValueError("smoke 只能是 0（正常）或 1（烟雾）")
    alarm = _require_int(data["alarm"], "alarm")
    if alarm not in (0, 1):
        raise ValueError("alarm 只能是 0（正常）或 1（告警）")

    return {
        "device_id": device_id,
        "temperature": temperature,
        "humidity": humidity,
        "co2": co2,
        "smoke": smoke,
        "alarm": alarm,
    }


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
        payload = parse_message(raw)
    except (json.JSONDecodeError, ValueError) as e:
        print(f"报文校验失败，跳过入库: {e}")
        return

    try:
        conn = get_db_conn()
        try:
            with conn.cursor() as cur:
                # id 为自增主键不用传；created_at 由数据库 NOW() 生成
                # noinspection SqlNoDataSourceInspection
                sql = f"""
                    INSERT INTO {MYSQL_TABLE} (device_id, temperature, humidity, co2, smoke, alarm, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, NOW())
                """
                cur.execute(sql, (
                    payload["device_id"],
                    payload["temperature"],
                    payload["humidity"],
                    payload["co2"],
                    payload["smoke"],
                    payload["alarm"],
                ))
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