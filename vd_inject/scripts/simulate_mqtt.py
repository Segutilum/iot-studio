#!/usr/bin/env python3
"""模拟环境传感器并通过 MQTT 持续发布 JSON 遥测数据。

报文与 MQTTprj 的订阅契约对齐（6 字段，smoke/alarm 为整数 0/1）：
    {"device_id": "...", "temperature": 25.6, "humidity": 60.0, "co2": 600, "smoke": 0, "alarm": 0}

特性：
- 温湿度、CO₂、烟雾浓度使用随机游走 + 均值回归 + 缓慢周期变化，数值平滑且真实；
- 默认大多数时间正常，以较低概率偶发非烟雾报警（高温 / 高湿 / 高 CO₂）或烟雾事件；
- 默认参数从同目录的 config.py 读取（不存在则用内置默认），命令行参数优先；
- 每次发布前进行校验，保证字段、类型、取值范围和报警状态彼此一致；
- 支持 MQTT 用户名密码、TLS、QoS、断线自动重连（paho 内置）；
- `--dry-run` 可在不连接 broker 的情况下输出 JSON Lines，便于联调和测试。
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import random
import re
import signal
import sys
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import paho.mqtt.client as mqtt

    try:
        from paho.mqtt.enums import CallbackAPIVersion
    except ImportError:  # paho-mqtt 1.x 没有该枚举
        CallbackAPIVersion = None  # type: ignore[assignment,misc]
except ImportError:  # 允许在未安装 paho-mqtt 时使用 --dry-run 和单元测试
    mqtt = None  # type: ignore[assignment]
    CallbackAPIVersion = None  # type: ignore[assignment,misc]


logger = logging.getLogger("simulate_mqtt")

CONNECT_TIMEOUT_SECONDS = 10.0
PUBLISH_TIMEOUT_SECONDS = 5.0

# 物理量允许范围（校验器与模拟器共用，保证发出的数据一定合法）
TEMPERATURE_MIN, TEMPERATURE_MAX = 15.0, 45.0
HUMIDITY_MIN, HUMIDITY_MAX = 20.0, 100.0
CO2_MIN, CO2_MAX = 350, 5000
SMOKE_PPM_MIN, SMOKE_PPM_MAX = 0.0, 2000.0

# 报警阈值允许的配置范围（保证异常事件能够越过阈值，同时留出告警空间）
TEMP_THRESHOLD_RANGE = (20.0, 43.0)
HUMIDITY_THRESHOLD_RANGE = (30.0, 95.0)
CO2_THRESHOLD_RANGE = (500, 4500)
SMOKE_THRESHOLD_RANGE = (10.0, 1500.0)

# 正常状态下的中心值；缓慢周期项和 OU 随机扰动围绕它们变化
BASE_TEMPERATURE = 23.5
BASE_HUMIDITY = 52.0
BASE_CO2 = 650.0
BASE_SMOKE_PPM = 0.8

DEVICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")
CLIENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

REQUIRED_FIELDS = ("device_id", "temperature", "humidity", "co2", "smoke", "alarm")

CONFIG_PATH = Path(
    os.environ.get("VD_INJECT_CONFIG") or Path(__file__).resolve().parents[1] / "config.py"
)


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """读取本地 config.py，返回其中全大写的配置项；文件不存在时返回空字典。"""

    if not path.is_file():
        return {}
    namespace: dict[str, Any] = {}
    exec(path.read_text(encoding="utf-8"), namespace)
    return {key: value for key, value in namespace.items() if key.isupper()}


CONFIG = load_config()


def _setting(name: str, fallback: Any) -> Any:
    """默认值优先级：环境变量 > config.py > 内置默认；命令行参数会再覆盖它。"""

    return os.environ.get(name, CONFIG.get(name, fallback))


@dataclass(frozen=True)
class Thresholds:
    """各指标的报警阈值，达到或超过阈值即触发报警。"""

    temp_high: float = 30.0
    humidity_high: float = 80.0
    co2_high: int = 1000
    smoke_high: float = 100.0

    def __post_init__(self) -> None:
        for name, value in (
            ("温度报警阈值", self.temp_high),
            ("湿度报警阈值", self.humidity_high),
            ("烟雾报警阈值", self.smoke_high),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{name}必须是有限数字")
        if isinstance(self.co2_high, bool) or not isinstance(self.co2_high, int):
            raise ValueError("CO₂ 报警阈值必须是整数")
        if not TEMP_THRESHOLD_RANGE[0] <= self.temp_high <= TEMP_THRESHOLD_RANGE[1]:
            raise ValueError(f"温度报警阈值必须在 {TEMP_THRESHOLD_RANGE[0]:g}–{TEMP_THRESHOLD_RANGE[1]:g} °C 之间")
        if not HUMIDITY_THRESHOLD_RANGE[0] <= self.humidity_high <= HUMIDITY_THRESHOLD_RANGE[1]:
            raise ValueError(f"湿度报警阈值必须在 {HUMIDITY_THRESHOLD_RANGE[0]:g}–{HUMIDITY_THRESHOLD_RANGE[1]:g} %RH 之间")
        if not CO2_THRESHOLD_RANGE[0] <= self.co2_high <= CO2_THRESHOLD_RANGE[1]:
            raise ValueError(f"CO₂ 报警阈值必须在 {CO2_THRESHOLD_RANGE[0]}–{CO2_THRESHOLD_RANGE[1]} ppm 之间")
        if not SMOKE_THRESHOLD_RANGE[0] <= self.smoke_high <= SMOKE_THRESHOLD_RANGE[1]:
            raise ValueError(f"烟雾报警阈值必须在 {SMOKE_THRESHOLD_RANGE[0]:g}–{SMOKE_THRESHOLD_RANGE[1]:g} ppm 之间")


DEFAULT_THRESHOLDS = Thresholds()


@dataclass(frozen=True)
class SimulationConfig:
    """模拟器行为配置。概率为每个“空闲”采样点的触发概率。"""

    device_id: str = "demo-sensor-001"
    seed: int | None = None
    smoke_chance: float = 0.012
    alarm_chance: float = 0.015
    episode_min_ticks: int = 4
    episode_max_ticks: int = 8
    cooldown_ticks: int = 10
    thresholds: Thresholds = field(default_factory=Thresholds)

    def __post_init__(self) -> None:
        if not isinstance(self.device_id, str) or not DEVICE_ID_PATTERN.fullmatch(self.device_id):
            raise ValueError("device_id 只能包含字母、数字、点、下划线和连字符，长度 1–48，且以字母或数字开头")
        for name, value in (("smoke_chance", self.smoke_chance), ("alarm_chance", self.alarm_chance)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{name} 必须是有限数字")
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} 必须在 0–1 之间")
        for name, value in (
            ("episode_min_ticks", self.episode_min_ticks),
            ("episode_max_ticks", self.episode_max_ticks),
            ("cooldown_ticks", self.cooldown_ticks),
        ):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{name} 必须是整数")
        if self.episode_min_ticks < 1:
            raise ValueError("episode_min_ticks 必须 >= 1")
        if self.episode_max_ticks < self.episode_min_ticks:
            raise ValueError("episode_max_ticks 必须 >= episode_min_ticks")
        if self.cooldown_ticks < 0:
            raise ValueError("cooldown_ticks 必须 >= 0")


def _validate_device_id(device_id: Any) -> None:
    if not isinstance(device_id, str) or not DEVICE_ID_PATTERN.fullmatch(device_id):
        raise ValueError("device_id 只能包含字母、数字、点、下划线和连字符，长度 1–48，且以字母或数字开头")


def _validate_topic(topic: Any) -> None:
    if not isinstance(topic, str) or not topic:
        raise ValueError("MQTT topic 不能为空")
    if any(char in topic for char in ("#", "+", "\x00")):
        raise ValueError("MQTT topic 不能包含通配符 '#'、'+' 或空字符")
    if len(topic.encode("utf-8")) > 65535:
        raise ValueError("MQTT topic 的 UTF-8 长度不能超过 65535 字节")


def _validate_client_id(client_id: Any) -> None:
    if not isinstance(client_id, str) or not CLIENT_ID_PATTERN.fullmatch(client_id):
        raise ValueError("client_id 只能包含字母、数字、点、下划线和连字符，长度 1–64")


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def derive_alarms(
    temperature: float,
    humidity: float,
    co2: int,
    smoke_ppm: float,
    thresholds: Thresholds = DEFAULT_THRESHOLDS,
) -> tuple[bool, bool]:
    """根据测量值推导 ``(alarm, smoke)``；任一指标达到阈值即报警。"""

    smoke = smoke_ppm >= thresholds.smoke_high
    alarm = (
        smoke
        or temperature >= thresholds.temp_high
        or humidity >= thresholds.humidity_high
        or co2 >= thresholds.co2_high
    )
    return alarm, smoke


def validate_payload(payload: Mapping[str, Any], thresholds: Thresholds = DEFAULT_THRESHOLDS) -> None:
    """校验一条遥测报文是否符合 MQTTprj 的 6 字段契约；不合法时抛出 ``ValueError``。"""

    if not isinstance(payload, Mapping):
        raise ValueError("报文必须是 JSON 对象")
    keys = set(payload.keys())
    expected_keys = set(REQUIRED_FIELDS)
    missing = sorted(expected_keys - keys)
    extra = sorted(str(key) for key in keys - expected_keys)
    if missing or extra:
        details = []
        if missing:
            details.append(f"缺少字段: {', '.join(missing)}")
        if extra:
            details.append(f"多余字段: {', '.join(extra)}")
        raise ValueError("报文结构不合法：" + "；".join(details))

    try:
        _validate_device_id(payload["device_id"])
    except ValueError as exc:
        raise ValueError(f"报文中 {exc}") from exc

    temperature = _validate_number(payload["temperature"], "temperature", TEMPERATURE_MIN, TEMPERATURE_MAX)
    humidity = _validate_number(payload["humidity"], "humidity", HUMIDITY_MIN, HUMIDITY_MAX)

    co2 = payload["co2"]
    if isinstance(co2, bool) or not isinstance(co2, int) or not CO2_MIN <= co2 <= CO2_MAX:
        raise ValueError(f"co2 必须是 {CO2_MIN}–{CO2_MAX} 之间的整数")

    for name in ("smoke", "alarm"):
        value = payload[name]
        if isinstance(value, bool) or not isinstance(value, int) or value not in (0, 1):
            raise ValueError(f"{name} 必须是整数 0 或 1")

    expected_alarm = bool(payload["smoke"]) or (
        temperature >= thresholds.temp_high
        or humidity >= thresholds.humidity_high
        or co2 >= thresholds.co2_high
    )
    if bool(payload["alarm"]) != expected_alarm:
        raise ValueError("alarm 与 smoke、测量值、报警阈值不一致")


def _validate_number(value: Any, name: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} 必须是数字")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(f"{name} 必须是有限数字")
    if not minimum <= numeric <= maximum:
        raise ValueError(f"{name} 必须在 {minimum:g}–{maximum:g} 之间，实际为 {numeric:g}")
    return numeric


def encode_payload(payload: Mapping[str, Any]) -> str:
    """序列化为单行、UTF-8 友好的紧凑 JSON。"""

    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class SensorSimulator:
    """有状态的传感器模拟器；每次调用 ``next_sample`` 产生下一条合法报文。"""

    _NORMAL_RATES = {"temperature": 0.06, "humidity": 0.06, "co2": 0.08, "smoke_ppm": 0.15}
    _ATTACK_RATE = 0.6
    _RECOVERY_RATE = 0.55
    _NORMAL_NOISE = {"temperature": 0.10, "humidity": 0.25, "co2": 10.0, "smoke_ppm": 0.05}
    _VAR_BY_ANOMALY = {
        "high_temperature": "temperature",
        "high_co2": "co2",
        "high_humidity": "humidity",
        "smoke": "smoke_ppm",
    }

    def __init__(self, config: SimulationConfig | None = None) -> None:
        self.config = config or SimulationConfig()
        self._rng = random.Random(self.config.seed)
        self._tick = 0

        # 初始值取正常范围的中间附近；随后由随机游走自然漂移
        self._temperature = 23.5
        self._humidity = 52.0
        self._co2 = 650
        self._smoke_ppm = 0.8

        self._anomaly_type: str | None = None
        self._anomaly_ticks_left = 0
        self._anomaly_target: float | None = None
        self._recovering = False
        self._cooldown = self.config.cooldown_ticks  # 开头先保持正常，避免一上来就报警

    def next_demo_sample(self, mode: str, anomalies=None) -> dict[str, Any]:
        """独立异常源 + 有状态环境联动；CLI 的随机异常状态机保持独立。"""
        allowed = ('temperature', 'humidity', 'co2', 'smoke')
        if mode == 'abnormal':
            active = {'temperature', 'smoke'}  # 兼容旧版接口
        elif mode == 'normal':
            active = set()
        elif mode == 'custom' and isinstance(anomalies, (list, tuple)):
            if any(not isinstance(x, str) or x not in allowed for x in anomalies):
                raise ValueError('异常传感器无效')
            active = set(anomalies)
        else:
            raise ValueError('演示模式无效')
        t = self.config.thresholds
        self._tick += 1
        base_temp, base_hum, base_co2, _ = self._normal_targets()
        base_temp = min(base_temp, t.temp_high - 2)
        base_hum = min(base_hum, t.humidity_high - 5)
        base_co2 = min(base_co2, t.co2_high - 100)

        def saturation(temp):
            # Bolton 1980，摄氏度 -> hPa；RH = 实际水汽压 / 饱和水汽压。
            # https://unidata.github.io/MetPy/v1.0/api/generated/metpy.calc.saturation_vapor_pressure.html
            return 6.112 * math.exp(17.67 * temp / (temp + 243.5))

        if not hasattr(self, '_demo'):
            self._demo = dict(temp=base_temp, vapor=saturation(base_temp)*base_hum/100,
                              co2=base_co2, smoke=BASE_SMOKE_PPM)
        state = self._demo
        # 高 CO2 在此假设为人员聚集/通风不足，伴随小幅热量、水汽变化；
        # 烟雾独立模拟颗粒物来源，不强制解释为火灾，不强制升温或升 CO2。
        occupied = 'co2' in active
        temp_target = base_temp + (0.6 if occupied else 0) - (0.4 if 'humidity' in active else 0)
        if 'temperature' in active:
            temp_target = min(TEMPERATURE_MAX - .2, t.temp_high + 3)
        delta = .22*(temp_target-state['temp']) + self._rng.gauss(0, .04)
        state['temp'] = _clamp(state['temp'] + _clamp(delta, -1.2, 1.2), TEMPERATURE_MIN, TEMPERATURE_MAX)
        # 单独升温不注入额外水汽，因此相对湿度随温度升高下降。
        vapor_target = saturation(base_temp)*(base_hum + (2 if occupied else 0))/100
        if 'humidity' in active:
            vapor_target = saturation(state['temp'])*min(99, t.humidity_high + 8)/100
        state['vapor'] += .20*(vapor_target-state['vapor'])
        humidity = _clamp(100*state['vapor']/saturation(state['temp']) + self._rng.gauss(0, .12), HUMIDITY_MIN, HUMIDITY_MAX)
        co2_target = min(CO2_MAX - 50, t.co2_high + 500) if occupied else base_co2
        state['co2'] = _clamp(state['co2'] + .25*(co2_target-state['co2']) + self._rng.gauss(0, 4), CO2_MIN, CO2_MAX)
        smoke_target = min(SMOKE_PPM_MAX-50, t.smoke_high+180) if 'smoke' in active else BASE_SMOKE_PPM
        state['smoke'] = _clamp(state['smoke'] + .3*(smoke_target-state['smoke']), SMOKE_PPM_MIN, SMOKE_PPM_MAX)
        temperature = round(state['temp'], 1)
        humidity = round(humidity, 1)
        co2 = round(state['co2'])
        alarm, smoke = derive_alarms(temperature, humidity, co2, state['smoke'], t)
        sample = dict(device_id=self.config.device_id, temperature=temperature,
                      humidity=humidity, co2=co2, smoke=int(smoke), alarm=int(alarm))
        validate_payload(sample, t)
        return sample

    def next_sample(self) -> dict[str, Any]:
        """生成下一条遥测报文（已通过 ``validate_payload`` 校验）。"""

        self._tick += 1

        if (
            self._anomaly_type is None
            and not self._recovering
            and self._cooldown == 0
        ):
            self._maybe_start_anomaly()

        temp_target, humidity_target, co2_target, smoke_target = self._normal_targets()
        anomaly_type = self._anomaly_type
        if anomaly_type is not None and self._anomaly_target is not None:
            if anomaly_type == "high_temperature":
                temp_target = self._anomaly_target
            elif anomaly_type == "high_humidity":
                humidity_target = self._anomaly_target
            elif anomaly_type == "high_co2":
                co2_target = self._anomaly_target
            elif anomaly_type == "smoke":
                smoke_target = self._anomaly_target

        rates = dict(self._NORMAL_RATES)
        if anomaly_type is not None:
            rates[self._VAR_BY_ANOMALY[anomaly_type]] = self._ATTACK_RATE
        elif self._recovering:
            rates = {name: self._RECOVERY_RATE for name in self._NORMAL_RATES}

        self._temperature = _clamp(
            self._temperature
            + rates["temperature"] * (temp_target - self._temperature)
            + self._rng.gauss(0.0, self._NORMAL_NOISE["temperature"]),
            TEMPERATURE_MIN,
            TEMPERATURE_MAX,
        )
        self._humidity = _clamp(
            self._humidity
            + rates["humidity"] * (humidity_target - self._humidity)
            + self._rng.gauss(0.0, self._NORMAL_NOISE["humidity"]),
            HUMIDITY_MIN,
            HUMIDITY_MAX,
        )
        self._co2 = _clamp(
            self._co2
            + rates["co2"] * (co2_target - self._co2)
            + self._rng.gauss(0.0, self._NORMAL_NOISE["co2"]),
            CO2_MIN,
            CO2_MAX,
        )
        self._smoke_ppm = _clamp(
            self._smoke_ppm
            + rates["smoke_ppm"] * (smoke_target - self._smoke_ppm)
            + self._rng.gauss(0.0, self._NORMAL_NOISE["smoke_ppm"]),
            SMOKE_PPM_MIN,
            SMOKE_PPM_MAX,
        )

        # 先按传感器精度取整，再用取整后的值推导报警，确保“看到的值”与报警一致
        temperature = round(self._temperature, 1)
        humidity = round(self._humidity, 1)
        co2 = int(round(self._co2))
        smoke_ppm = round(self._smoke_ppm, 2)
        self._temperature = temperature
        self._humidity = humidity
        self._co2 = co2
        self._smoke_ppm = smoke_ppm

        alarm, smoke = derive_alarms(temperature, humidity, co2, smoke_ppm, self.config.thresholds)
        payload: dict[str, Any] = {
            "device_id": self.config.device_id,
            "temperature": temperature,
            "humidity": humidity,
            "co2": co2,
            "smoke": int(smoke),
            "alarm": int(alarm),
        }
        validate_payload(payload, self.config.thresholds)

        # 推进事件状态机（状态变化影响下一次采样）
        if self._anomaly_type is not None:
            self._anomaly_ticks_left -= 1
            if self._anomaly_ticks_left <= 0:
                self._anomaly_type = None
                self._anomaly_ticks_left = 0
                self._anomaly_target = None
                self._recovering = True
                self._cooldown = self.config.cooldown_ticks
        elif self._recovering:
            # 恢复以“数值回到正常基线附近”为准，而不是报警刚消失就立刻结束，
            # 这样不会在低位阈值下留下尚未回落的高值，也不会在恢复期叠加新事件。
            if self._is_back_to_baseline(temp_target, humidity_target, co2_target, smoke_target):
                self._recovering = False
        elif self._cooldown > 0:
            self._cooldown -= 1
        return payload

    def _normal_targets(self) -> tuple[float, float, float, float]:
        """正常基线：短周期缓慢波动，叠加在均值回归随机游走上。"""

        phase = 2.0 * math.pi * self._tick / 180.0
        return (
            BASE_TEMPERATURE + 0.8 * math.sin(phase),
            BASE_HUMIDITY + 2.0 * math.sin(phase + math.pi),
            BASE_CO2 + 70.0 * math.sin(phase * 0.75 + 0.6),
            BASE_SMOKE_PPM + 0.1 * math.sin(phase * 1.3 + 1.0),
        )

    def _is_back_to_baseline(
        self, temp_target: float, humidity_target: float, co2_target: float, smoke_target: float
    ) -> bool:
        return (
            abs(self._temperature - temp_target) <= 1.5
            and abs(self._humidity - humidity_target) <= 3.0
            and abs(self._co2 - co2_target) <= 120.0
            and abs(self._smoke_ppm - smoke_target) <= 3.0
        )

    def _maybe_start_anomaly(self) -> None:
        """空闲时按概率开启一次烟雾或非烟雾报警事件。"""

        if self._rng.random() < self.config.smoke_chance:
            anomaly_type = "smoke"
        elif self._rng.random() < self.config.alarm_chance:
            roll = self._rng.random()
            if roll < 0.40:
                anomaly_type = "high_temperature"
            elif roll < 0.75:
                anomaly_type = "high_co2"
            else:
                anomaly_type = "high_humidity"
        else:
            return

        self._anomaly_type = anomaly_type
        self._anomaly_target = self._pick_anomaly_target(anomaly_type)
        self._anomaly_ticks_left = self._rng.randint(
            self.config.episode_min_ticks, self.config.episode_max_ticks
        )

    def _pick_anomaly_target(self, anomaly_type: str) -> float:
        """为目标异常选取一个明显越限的终点值。"""

        thresholds = self.config.thresholds
        if anomaly_type == "high_temperature":
            low = min(TEMPERATURE_MAX - 0.2, max(thresholds.temp_high + 1.5, 25.0))
            high = min(TEMPERATURE_MAX - 0.2, max(low, thresholds.temp_high + 4.5))
            return self._rng.uniform(low, high)
        if anomaly_type == "high_humidity":
            low = min(HUMIDITY_MAX - 1.0, max(thresholds.humidity_high + 5.0, 55.0))
            high = min(HUMIDITY_MAX - 0.2, max(low, thresholds.humidity_high + 12.0))
            return self._rng.uniform(low, high)
        if anomaly_type == "high_co2":
            low = min(CO2_MAX - 50.0, max(thresholds.co2_high + 300.0, 900.0))
            high = min(CO2_MAX - 50.0, max(low, thresholds.co2_high + 700.0))
            return self._rng.uniform(low, high)
        # smoke
        low = min(SMOKE_PPM_MAX - 50.0, max(thresholds.smoke_high + 100.0, 150.0))
        high = min(SMOKE_PPM_MAX - 50.0, max(low, thresholds.smoke_high + 400.0))
        return self._rng.uniform(low, high)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="simulate_mqtt.py",
        description=(
            "模拟温湿度 / CO₂ / 烟雾传感器，持续向 MQTT 发布与 MQTTprj 契约对齐的 JSON 遥测报文，"
            "并以较低概率触发烟雾或高值报警。"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python scripts/simulate_mqtt.py\n"
            "  python scripts/simulate_mqtt.py --host 127.0.0.1 --interval 2\n"
            "  python scripts/simulate_mqtt.py --dry-run --count 5 --seed 42\n"
            "\n"
            "默认值读取顺序：命令行参数 > MQTT_* / SIM_* 环境变量 > config.py > 内置默认，详见 docs/simulate_mqtt.md。\n"
        ),
    )
    parser.add_argument("--version", action="version", version="simulate_mqtt.py 1.1.0")

    group = parser.add_argument_group("MQTT 连接")
    group.add_argument("--host", default=_setting("MQTT_HOST", "127.0.0.1"), help="broker 地址（默认 127.0.0.1；MQTT_HOST）")
    group.add_argument("--port", type=int, default=_setting("MQTT_PORT", 1883), metavar="PORT", help="broker 端口（默认 1883；MQTT_PORT）")
    group.add_argument("--username", default=_setting("MQTT_USERNAME", None), help="MQTT 用户名（MQTT_USERNAME）")
    group.add_argument("--password", default=_setting("MQTT_PASSWORD", None), help="MQTT 密码（MQTT_PASSWORD；不会写入日志）")
    group.add_argument("--client-id", default=_setting("MQTT_CLIENT_ID", None), help="MQTT client id（默认随机生成 sim-xxxxxxxxxxxx；MQTT_CLIENT_ID）")
    group.add_argument("--device-id", default=_setting("SIM_DEVICE_ID", "demo-sensor-001"), help="设备 ID（默认 demo-sensor-001；SIM_DEVICE_ID）")
    group.add_argument("--topic", default=_setting("MQTT_TOPIC", "testtopic/1"), help="发布 topic，需与 MQTTprj 订阅的 topic 一致（默认 testtopic/1；MQTT_TOPIC）")
    group.add_argument("--qos", type=int, choices=(0, 1, 2), default=_setting("MQTT_QOS", 0), help="MQTT QoS（默认 0；MQTT_QOS）")
    group.add_argument("--retain", action="store_true", help="以 retained 方式发布（默认关闭；通常不建议对连续遥测开启）")
    group.add_argument("--keepalive", type=int, default=_setting("MQTT_KEEPALIVE", 30), metavar="SECONDS", help="MQTT keepalive 秒数（默认 30；MQTT_KEEPALIVE）")

    tls_group = parser.add_argument_group("TLS")
    tls_group.add_argument("--tls", action="store_true", default=CONFIG.get("MQTT_TLS", False), help="启用 TLS（默认关闭；MQTT_TLS）")
    tls_group.add_argument("--ca-certs", default=_setting("MQTT_CA_CERTS", None), metavar="PATH", help="自签/私有 CA 证书路径（MQTT_CA_CERTS）")
    tls_group.add_argument("--insecure", action="store_true", help="TLS 下跳过证书主机名校验（仅限本地测试，不推荐）")

    sim_group = parser.add_argument_group("模拟与发布节奏")
    sim_group.add_argument("--interval", type=float, default=_setting("SIM_INTERVAL", 2.0), metavar="SECONDS", help="采样并发布的间隔秒数（默认 2.0；SIM_INTERVAL）")
    sim_group.add_argument("--count", type=int, default=_setting("SIM_COUNT", 0), metavar="N", help="最多发布 N 条后退出；0 表示持续运行（默认 0；SIM_COUNT）")
    sim_group.add_argument("--seed", type=int, default=_setting("SIM_SEED", None), metavar="SEED", help="随机种子，便于复现实验（默认随机；SIM_SEED）")
    sim_group.add_argument("--smoke-chance", type=float, default=_setting("SIM_SMOKE_CHANCE", 0.012), metavar="P", help="空闲采样点触发烟雾事件的概率（默认 0.012；SIM_SMOKE_CHANCE）")
    sim_group.add_argument("--alarm-chance", type=float, default=_setting("SIM_ALARM_CHANCE", 0.015), metavar="P", help="空闲采样点触发非烟雾报警的概率（默认 0.015；SIM_ALARM_CHANCE）")
    sim_group.add_argument("--episode-min-ticks", type=int, default=_setting("SIM_EPISODE_MIN_TICKS", 4), metavar="N", help="异常事件最短持续采样数（默认 4；SIM_EPISODE_MIN_TICKS）")
    sim_group.add_argument("--episode-max-ticks", type=int, default=_setting("SIM_EPISODE_MAX_TICKS", 8), metavar="N", help="异常事件最长持续采样数（默认 8；SIM_EPISODE_MAX_TICKS）")
    sim_group.add_argument("--cooldown-ticks", type=int, default=_setting("SIM_COOLDOWN_TICKS", 10), metavar="N", help="一次异常恢复后至少保持正常的采样数（默认 10；SIM_COOLDOWN_TICKS）")

    threshold_group = parser.add_argument_group("报警阈值")
    threshold_group.add_argument("--temp-threshold", type=float, default=_setting("SIM_TEMP_THRESHOLD", 30.0), metavar="C", help="高温报警阈值 °C（默认 30.0；SIM_TEMP_THRESHOLD）")
    threshold_group.add_argument("--humidity-threshold", type=float, default=_setting("SIM_HUMIDITY_THRESHOLD", 80.0), metavar="RH", help="高湿报警阈值 %%RH（默认 80.0；SIM_HUMIDITY_THRESHOLD）")
    threshold_group.add_argument("--co2-threshold", type=int, default=_setting("SIM_CO2_THRESHOLD", 1000), metavar="PPM", help="高 CO₂ 报警阈值 ppm（默认 1000；SIM_CO2_THRESHOLD）")
    threshold_group.add_argument("--smoke-threshold", type=float, default=_setting("SIM_SMOKE_THRESHOLD", 100.0), metavar="PPM", help="烟雾报警阈值 ppm（默认 100.0；SIM_SMOKE_THRESHOLD）")

    parser.add_argument("--dry-run", action="store_true", help="不连接 broker，只把 JSON Lines 输出到 stdout（便于联调/测试）")
    return parser


def _config_from_args(args: argparse.Namespace) -> SimulationConfig:
    """校验所有 CLI 参数并返回模拟配置；必要时补全默认 client_id。"""

    if args.username == "":
        args.username = None
    if args.password == "":
        args.password = None
    if not args.host:
        raise ValueError("--host 不能为空")
    if not 1 <= args.port <= 65535:
        raise ValueError("--port 必须在 1–65535 之间")
    if not math.isfinite(args.interval) or args.interval <= 0:
        raise ValueError("--interval 必须是大于 0 的有限数字")
    if args.count < 0:
        raise ValueError("--count 必须 >= 0")
    if not 1 <= args.keepalive <= 3600:
        raise ValueError("--keepalive 必须在 1–3600 秒之间")
    if args.password is not None and args.username is None:
        raise ValueError("指定 --password 时必须同时提供 --username")
    if args.insecure and not args.tls:
        raise ValueError("--insecure 只能与 --tls 一起使用")
    if args.ca_certs and not args.tls:
        raise ValueError("--ca-certs 只能与 --tls 一起使用")
    if args.ca_certs and not os.path.isfile(args.ca_certs):
        raise ValueError(f"--ca-certs 指定的文件不存在: {args.ca_certs}")

    thresholds = Thresholds(
        temp_high=args.temp_threshold,
        humidity_high=args.humidity_threshold,
        co2_high=args.co2_threshold,
        smoke_high=args.smoke_threshold,
    )
    config = SimulationConfig(
        device_id=args.device_id,
        seed=args.seed,
        smoke_chance=args.smoke_chance,
        alarm_chance=args.alarm_chance,
        episode_min_ticks=args.episode_min_ticks,
        episode_max_ticks=args.episode_max_ticks,
        cooldown_ticks=args.cooldown_ticks,
        thresholds=thresholds,
    )

    _validate_topic(args.topic)

    if args.client_id is None:
        args.client_id = f"sim-{uuid.uuid4().hex[:12]}"
    else:
        _validate_client_id(args.client_id)
    return config


def _install_stop_handlers(stop_event: threading.Event) -> None:
    """SIGINT / SIGTERM 只设置停止事件，让主循环完成收尾和 MQTT 断开。"""

    if threading.current_thread() is not threading.main_thread():
        return

    def _handle_stop(signum: int, frame: Any) -> None:  # noqa: ARG001
        stop_event.set()

    for name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, _handle_stop)
        except (ValueError, OSError):
            # 某些嵌入环境不允许设置信号处理器，退回到 KeyboardInterrupt 默认行为
            pass


def run_loop(
    *,
    simulator: SensorSimulator,
    publish: Callable[[dict[str, Any]], None],
    interval: float,
    count: int,
    stop_event: threading.Event,
) -> int:
    """按固定节奏采样并调用 publish，返回本轮发送/生成的条数。"""

    sent = 0
    deadline = time.monotonic()
    while not stop_event.is_set() and (count == 0 or sent < count):
        sample = simulator.next_sample()
        publish(sample)
        sent += 1
        if count > 0 and sent >= count:
            break
        deadline += interval
        delay = deadline - time.monotonic()
        if delay > 0:
            if stop_event.wait(delay):
                break
        else:
            # 发布耗时超过采样间隔：不追债式连发，从当前时刻重新计时
            deadline = time.monotonic()
    return sent


def _run_dry(args: argparse.Namespace, simulator: SensorSimulator, stop_event: threading.Event) -> int:
    sent = run_loop(
        simulator=simulator,
        publish=lambda sample: print(encode_payload(sample), flush=True),
        interval=args.interval,
        count=args.count,
        stop_event=stop_event,
    )
    logger.info("干跑结束，共生成 %d 条报文", sent)
    return 0


def _reason_code_value(reason_code: Any) -> int:
    return int(getattr(reason_code, "value", reason_code))


def _wait_for_connect(
    connect_ready: threading.Event, stop_event: threading.Event, timeout: float
) -> bool:
    deadline = time.monotonic() + timeout
    while not connect_ready.is_set():
        if stop_event.is_set():
            return False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        connect_ready.wait(min(0.1, remaining))
    return True


def _build_mqtt_client(args: argparse.Namespace) -> Any:
    if mqtt is None:
        raise RuntimeError("未安装 paho-mqtt")
    if CallbackAPIVersion is not None:
        client = mqtt.Client(
            CallbackAPIVersion.VERSION2,
            client_id=args.client_id,
            protocol=mqtt.MQTTv311,
            clean_session=True,
        )
    else:
        client = mqtt.Client(client_id=args.client_id, protocol=mqtt.MQTTv311, clean_session=True)
    if args.username is not None:
        client.username_pw_set(args.username, args.password)
    if args.tls:
        client.tls_set(ca_certs=args.ca_certs)
        if args.insecure:
            client.tls_insecure_set(True)
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    return client


def _run_live(args: argparse.Namespace, simulator: SensorSimulator, stop_event: threading.Event) -> int:
    connected = threading.Event()
    connect_ready = threading.Event()
    closing = threading.Event()
    connect_errors: list[str] = []

    def on_connect(client: Any, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        code = _reason_code_value(reason_code)
        if code == 0:
            connected.set()
            connect_ready.set()
            logger.info(
                "已连接 MQTT broker %s:%d（client_id=%s, qos=%d, tls=%s）",
                args.host,
                args.port,
                args.client_id,
                args.qos,
                "on" if args.tls else "off",
            )
        else:
            connected.clear()
            connect_errors.append(f"reason_code={reason_code}")
            logger.warning("MQTT broker 拒绝连接：reason_code=%s", reason_code)
            connect_ready.set()

    def on_disconnect(client: Any, userdata: Any, *callback_args: Any) -> None:
        connected.clear()
        if closing.is_set():
            return
        if len(callback_args) >= 2:
            reason = callback_args[1]
        elif callback_args:
            reason = callback_args[0]
        else:
            reason = "unknown"
        logger.warning("MQTT 连接断开（%s），paho 将自动重连", reason)

    client = _build_mqtt_client(args)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    loop_started = False
    published_count = 0

    def publish(sample: dict[str, Any]) -> None:
        nonlocal published_count
        # 连接断开期间不堆积发送任务；paho 会自动重连，下个采样点再继续发
        if not connected.is_set():
            logger.warning("MQTT 尚未连接，跳过本次采样（等待自动重连）")
            return
        payload = encode_payload(sample)
        try:
            info = client.publish(args.topic, payload, qos=args.qos, retain=args.retain)
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                raise RuntimeError(f"publish rc={info.rc}")
            info.wait_for_publish(timeout=PUBLISH_TIMEOUT_SECONDS)
            if not info.is_published():
                raise RuntimeError(f"等待 broker 确认超时（{PUBLISH_TIMEOUT_SECONDS:g} 秒）")
        except Exception as exc:  # 单条发布失败不退出，后续采样继续尝试
            logger.warning("发布失败: %s；后续采样将继续尝试", exc)
            return

        published_count += 1
        logger.log(
            logging.WARNING if sample["alarm"] else logging.INFO,
            "已发布 #%d | 温度=%.1f°C 湿度=%.1f%%RH CO₂=%dppm 烟雾=%d | %s",
            published_count,
            sample["temperature"],
            sample["humidity"],
            sample["co2"],
            sample["smoke"],
            "报警" if sample["alarm"] else "正常",
        )

    try:
        try:
            client.connect(args.host, args.port, args.keepalive)
        except Exception as exc:
            logger.error("无法连接 MQTT broker %s:%d：%s", args.host, args.port, exc)
            return 2
        client.loop_start()
        loop_started = True

        if not _wait_for_connect(connect_ready, stop_event, CONNECT_TIMEOUT_SECONDS):
            if stop_event.is_set():
                logger.info("连接过程中收到停止信号")
                return 0
            logger.error("等待 MQTT broker 响应超时（%g 秒）", CONNECT_TIMEOUT_SECONDS)
            return 2
        if connect_errors:
            logger.error(
                "MQTT broker 拒绝连接：%s；请检查用户名、密码、client_id 或 ACL 配置",
                connect_errors[0],
            )
            return 2
        if stop_event.is_set():
            logger.info("连接完成后收到停止信号")
            return 0

        sent = run_loop(
            simulator=simulator,
            publish=publish,
            interval=args.interval,
            count=args.count,
            stop_event=stop_event,
        )
        logger.info("运行结束，共采样 %d 条，成功发布 %d 条", sent, published_count)
        return 0
    finally:
        closing.set()
        try:
            client.disconnect()
        except Exception:
            pass
        if loop_started:
            try:
                client.loop_stop()
            except Exception:
                pass


def main(argv: list[str] | None = None) -> int:
    # Windows 下重定向到管道/文件时默认编码可能是 GBK；统一使用 UTF-8，
    # 避免帮助文本中的 °C、CO₂ 等字符触发 UnicodeEncodeError。
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = _config_from_args(args)
    except ValueError as exc:
        parser.error(str(exc))

    simulator = SensorSimulator(config)
    stop_event = threading.Event()
    _install_stop_handlers(stop_event)

    try:
        if args.dry_run:
            return _run_dry(args, simulator, stop_event)
        if mqtt is None:
            logger.error(
                "未安装 paho-mqtt。请先执行：python -m pip install -r scripts/requirements.txt"
            )
            return 2
        return _run_live(args, simulator, stop_event)
    except KeyboardInterrupt:
        logger.info("收到 Ctrl+C，已停止")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
