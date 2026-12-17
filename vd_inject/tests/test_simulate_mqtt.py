"""simulate_mqtt.py 的单元测试与本地 MQTT 端到端测试。

运行方式（在 vd_inject 目录）：
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import copy
import json
import logging
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
SCRIPT_PATH = SCRIPTS_DIR / "simulate_mqtt.py"
sys.path.insert(0, str(SCRIPTS_DIR))

import simulate_mqtt as sm  # noqa: E402


def _infer_alarm_type(sample: dict) -> str | None:
    """从 6 字段报文中反推报警类型（用于测试断言）。"""

    thresholds = sm.DEFAULT_THRESHOLDS
    if sample["smoke"] == 1:
        return "smoke"
    if sample["temperature"] >= thresholds.temp_high:
        return "high_temperature"
    if sample["co2"] >= thresholds.co2_high:
        return "high_co2"
    if sample["humidity"] >= thresholds.humidity_high:
        return "high_humidity"
    return None


def _alarm_runs(samples: list[dict]) -> list[tuple[int, int, str | None]]:
    """把连续报警样本合并成 (起始序号, 结束序号, 报警类型) 区段，序号从 1 开始。"""

    runs: list[tuple[int, int, str | None]] = []
    start: int | None = None
    last: int | None = None
    for index, sample in enumerate(samples, start=1):
        if sample["alarm"]:
            if start is None:
                start = index
            last = index
        elif start is not None and last is not None:
            runs.append((start, last, _infer_alarm_type(samples[start - 1])))
            start = None
            last = None
    if start is not None and last is not None:
        runs.append((start, last, _infer_alarm_type(samples[start - 1])))
    return runs


class SimulatorTests(unittest.TestCase):
    def test_normal_samples_are_valid_quiet_and_smooth(self) -> None:
        config = sm.SimulationConfig(seed=123, smoke_chance=0.0, alarm_chance=0.0)
        simulator = sm.SensorSimulator(config)
        samples = [simulator.next_sample() for _ in range(500)]

        for sample in samples:
            sm.validate_payload(sample)
            self.assertEqual(list(sample.keys()), list(sm.REQUIRED_FIELDS))
            self.assertEqual(sample["device_id"], "demo-sensor-001")
            self.assertEqual(sample["smoke"], 0)
            self.assertEqual(sample["alarm"], 0)
            self.assertIs(type(sample["smoke"]), int)
            self.assertIs(type(sample["alarm"]), int)

        self.assertGreater(len({s["temperature"] for s in samples}), 5)
        self.assertGreater(len({s["humidity"] for s in samples}), 5)
        self.assertGreater(len({s["co2"] for s in samples}), 20)

        # 正常状态下数值平滑，不应出现跳变
        for before, after in zip(samples, samples[1:]):
            self.assertLessEqual(abs(after["temperature"] - before["temperature"]), 0.8)
            self.assertLessEqual(abs(after["humidity"] - before["humidity"]), 2.0)
            self.assertLessEqual(abs(after["co2"] - before["co2"]), 80)

        self.assertTrue(all(20 <= s["temperature"] <= 30 for s in samples))
        self.assertTrue(all(40 <= s["humidity"] <= 70 for s in samples))
        self.assertTrue(all(450 <= s["co2"] <= 900 for s in samples))

    def test_forced_smoke_episode_triggers_alarm_and_recovers(self) -> None:
        config = sm.SimulationConfig(
            seed=7,
            smoke_chance=1.0,
            alarm_chance=0.0,
            episode_min_ticks=6,
            episode_max_ticks=6,
            cooldown_ticks=2,
        )
        simulator = sm.SensorSimulator(config)
        samples = [simulator.next_sample() for _ in range(30)]

        smoke_samples = [s for s in samples if s["smoke"] == 1]
        self.assertTrue(smoke_samples)
        for sample in samples:
            sm.validate_payload(sample)
            if sample["smoke"] == 1:
                self.assertEqual(sample["alarm"], 1)

        # 烟雾消散后 smoke/alarm 会自动回到 0
        self.assertTrue(any(s["alarm"] == 0 for s in samples[:2]))
        self.assertTrue(any(s["alarm"] == 0 and s["smoke"] == 0 for s in samples[10:]))

        # 开头的静默期、烟雾爆发、恢复期都符合状态机预期
        runs = _alarm_runs(samples)
        self.assertEqual(runs[0][2], "smoke")
        self.assertGreaterEqual(runs[0][0], config.cooldown_ticks + 1)
        self.assertGreaterEqual(len(samples) - 1, runs[0][1] + 1)

        # 两次报警区段之间至少有 cooldown_ticks 个正常采样点
        for (_, end_seq, _), (next_start_seq, _, _) in zip(runs, runs[1:]):
            self.assertGreaterEqual(next_start_seq - end_seq - 1, config.cooldown_ticks)

    def test_forced_alarm_events_cover_all_three_non_smoke_types(self) -> None:
        config = sm.SimulationConfig(
            seed=7,
            smoke_chance=0.0,
            alarm_chance=1.0,
            episode_min_ticks=5,
            episode_max_ticks=5,
            cooldown_ticks=8,
        )
        simulator = sm.SensorSimulator(config)
        samples = [simulator.next_sample() for _ in range(700)]

        for sample in samples:
            sm.validate_payload(sample)
            self.assertEqual(sample["smoke"], 0)
            if sample["alarm"] == 1:
                self.assertIn(_infer_alarm_type(sample), ("high_temperature", "high_co2", "high_humidity"))

        inferred_types = {_infer_alarm_type(s) for s in samples if s["alarm"] == 1}
        self.assertEqual(inferred_types, {"high_temperature", "high_co2", "high_humidity"})
        runs = _alarm_runs(samples)
        self.assertGreaterEqual(len(runs), 3)

    def test_custom_thresholds_drive_alarm_derivation(self) -> None:
        thresholds = sm.Thresholds(
            temp_high=35.0,
            humidity_high=85.0,
            co2_high=1500,
            smoke_high=200.0,
        )
        config = sm.SimulationConfig(
            seed=3,
            smoke_chance=1.0,
            alarm_chance=0.0,
            episode_min_ticks=6,
            episode_max_ticks=6,
            cooldown_ticks=1,
            thresholds=thresholds,
        )
        simulator = sm.SensorSimulator(config)
        samples = [simulator.next_sample() for _ in range(50)]
        for sample in samples:
            sm.validate_payload(sample, thresholds)
        smoke_samples = [s for s in samples if s["smoke"] == 1]
        self.assertTrue(smoke_samples)
        self.assertTrue(all(s["alarm"] == 1 for s in smoke_samples))

    def test_seed_is_reproducible_and_different_seeds_differ(self) -> None:
        def collect(seed: int) -> list[dict]:
            simulator = sm.SensorSimulator(sm.SimulationConfig(seed=seed))
            return [simulator.next_sample() for _ in range(80)]

        first = collect(2026)
        second = collect(2026)
        other = collect(2027)
        self.assertEqual(first, second)
        self.assertNotEqual(first, other)


class PayloadValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        simulator = sm.SensorSimulator(sm.SimulationConfig(seed=1, smoke_chance=0.0, alarm_chance=0.0))
        cls.base = simulator.next_sample()

    def _mutated(self, **changes: object) -> dict:
        payload = copy.deepcopy(self.base)
        payload.update(changes)
        return payload

    def test_valid_normal_payload(self) -> None:
        sm.validate_payload(self.base)
        self.assertEqual(list(self.base.keys()), list(sm.REQUIRED_FIELDS))
        self.assertEqual(self.base["smoke"], 0)
        self.assertEqual(self.base["alarm"], 0)

    def test_boundary_values_are_consistent_and_accepted(self) -> None:
        at_temp_threshold = self._mutated(temperature=30.0, alarm=1)
        sm.validate_payload(at_temp_threshold)

        at_humidity_threshold = self._mutated(humidity=80.0, alarm=1)
        sm.validate_payload(at_humidity_threshold)

        at_co2_threshold = self._mutated(co2=1000, alarm=1)
        sm.validate_payload(at_co2_threshold)

        at_smoke = self._mutated(smoke=1, alarm=1)
        sm.validate_payload(at_smoke)

    def test_structurally_invalid_payloads_are_rejected(self) -> None:
        missing = copy.deepcopy(self.base)
        del missing["temperature"]

        cases = {
            "missing_field": missing,
            "extra_field": self._mutated(extra_field=1),
            "device_id_slash": self._mutated(device_id="bad/device"),
            "device_id_empty": self._mutated(device_id=""),
            "temperature_high": self._mutated(temperature=50.0),
            "temperature_nan": self._mutated(temperature=float("nan")),
            "temperature_bool": self._mutated(temperature=True),
            "humidity_low": self._mutated(humidity=10.0),
            "co2_low": self._mutated(co2=300),
            "co2_float": self._mutated(co2=650.0),
            "smoke_bool_false": self._mutated(smoke=False),
            "smoke_bool_true": self._mutated(smoke=True, alarm=1),
            "alarm_bool": self._mutated(alarm=False),
            "smoke_out_of_range": self._mutated(smoke=2, alarm=1),
            "alarm_out_of_range": self._mutated(alarm=-1),
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    sm.validate_payload(payload)

    def test_inconsistent_flags_are_rejected(self) -> None:
        cases = {
            "smoke_without_alarm": self._mutated(smoke=1, alarm=0),
            "high_temperature_without_alarm": self._mutated(temperature=35.0, alarm=0),
            "high_humidity_without_alarm": self._mutated(humidity=90.0, alarm=0),
            "high_co2_without_alarm": self._mutated(co2=1200, alarm=0),
            "alarm_without_cause": self._mutated(alarm=1),
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    sm.validate_payload(payload)

    def test_derive_alarms(self) -> None:
        self.assertEqual(sm.derive_alarms(23.5, 52.0, 650, 1.0), (False, False))
        self.assertEqual(sm.derive_alarms(30.0, 52.0, 650, 1.0), (True, False))
        self.assertEqual(sm.derive_alarms(23.5, 80.0, 650, 1.0), (True, False))
        self.assertEqual(sm.derive_alarms(23.5, 52.0, 1000, 1.0), (True, False))
        self.assertEqual(sm.derive_alarms(23.5, 52.0, 650, 100.0), (True, True))

        thresholds = sm.Thresholds(temp_high=35.0, humidity_high=85.0, co2_high=1500, smoke_high=200.0)
        self.assertEqual(sm.derive_alarms(23.5, 52.0, 650, 150.0, thresholds), (False, False))
        self.assertEqual(sm.derive_alarms(23.5, 52.0, 650, 200.0, thresholds), (True, True))

    def test_invalid_config_and_thresholds_are_rejected(self) -> None:
        invalid_thresholds = [
            {"temp_high": 50.0},
            {"humidity_high": 10.0},
            {"co2_high": 1000.0},
            {"co2_high": 5000},
            {"smoke_high": 0.0},
        ]
        for kwargs in invalid_thresholds:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    sm.Thresholds(**kwargs)

        invalid_configs = [
            {"device_id": "bad id"},
            {"smoke_chance": 1.1},
            {"alarm_chance": -0.1},
            {"smoke_chance": float("nan")},
            {"episode_min_ticks": 0},
            {"episode_min_ticks": 5, "episode_max_ticks": 4},
            {"cooldown_ticks": -1},
        ]
        for kwargs in invalid_configs:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    sm.SimulationConfig(**kwargs)


def _clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """构造隔离的测试环境变量，避免本机 MQTT_* / SIM_* / config.py 污染测试。"""

    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("MQTT_", "SIM_")) and name != "VD_INJECT_CONFIG"
    }
    env["VD_INJECT_CONFIG"] = str(ROOT / "tests" / "__missing_config__.py")
    if extra:
        env.update(extra)
    return env


def _run_cli(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        cwd=str(ROOT),
        env=_clean_env(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )


class ConfigTests(unittest.TestCase):
    def test_load_config_reads_uppercase_values_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.py"
            path.write_text('MQTT_HOST = "10.0.0.1"\nMQTT_PORT = 1884\n_lower = 1\n', encoding="utf-8")
            self.assertEqual(sm.load_config(path), {"MQTT_HOST": "10.0.0.1", "MQTT_PORT": 1884})

    def test_missing_config_file_returns_empty_dict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(sm.load_config(Path(tmp) / "missing.py"), {})

    def test_config_values_are_defaults_and_cli_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.py"
            path.write_text(
                'MQTT_HOST = "10.0.0.1"\n'
                "MQTT_PORT = 1884\n"
                'MQTT_TOPIC = "from/config"\n'
                'SIM_DEVICE_ID = "cfg-sensor"\n'
                "SIM_INTERVAL = 0.5\n"
                "SIM_COUNT = 1\n"
                "SIM_SEED = 7\n"
                "SIM_SMOKE_CHANCE = 0\n"
                "SIM_ALARM_CHANCE = 0\n",
                encoding="utf-8",
            )
            env = {"VD_INJECT_CONFIG": str(path)}

            result = _run_cli("--dry-run", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            samples = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
            self.assertEqual(len(samples), 1)
            self.assertEqual(samples[0]["device_id"], "cfg-sensor")
            self.assertEqual(samples[0]["alarm"], 0)

            overridden = _run_cli("--dry-run", "--device-id", "cli-sensor", env=env)
            self.assertEqual(overridden.returncode, 0, overridden.stderr)
            samples = [json.loads(line) for line in overridden.stdout.splitlines() if line.strip()]
            self.assertEqual(len(samples), 1)
            self.assertEqual(samples[0]["device_id"], "cli-sensor")

    def test_example_config_is_aligned_with_backend(self) -> None:
        example = sm.load_config(ROOT / "config.example.py")
        self.assertEqual(example["MQTT_HOST"], "127.0.0.1")
        self.assertEqual(example["MQTT_PORT"], 1883)
        self.assertEqual(example["MQTT_TOPIC"], "testtopic/1")
        self.assertEqual(example["SIM_INTERVAL"], 2.0)
        self.assertEqual(example["SIM_COUNT"], 0)


class CliDryRunTests(unittest.TestCase):
    def test_dry_run_outputs_valid_json_lines_without_broker(self) -> None:
        result = _run_cli("--dry-run", "--count", "6", "--interval", "0.01", "--seed", "42")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 6)
        samples = [json.loads(line) for line in lines]
        for sample in samples:
            sm.validate_payload(sample)
            self.assertEqual(list(sample.keys()), list(sm.REQUIRED_FIELDS))
            self.assertIs(type(sample["smoke"]), int)
            self.assertIs(type(sample["alarm"]), int)
        self.assertIn("干跑结束", result.stderr)
        self.assertIn("共生成 6 条报文", result.stderr)

    def test_environment_variables_supply_defaults(self) -> None:
        env = {
            "SIM_DEVICE_ID": "env-sensor-01",
            "SIM_SEED": "9",
            "SIM_SMOKE_CHANCE": "0",
            "SIM_ALARM_CHANCE": "0",
            "SIM_COUNT": "3",
            "SIM_INTERVAL": "0.01",
        }
        result = _run_cli("--dry-run", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        samples = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(samples), 3)
        self.assertTrue(all(s["device_id"] == "env-sensor-01" for s in samples))
        self.assertTrue(all(s["alarm"] == 0 for s in samples))

    def test_explicit_cli_overrides_environment(self) -> None:
        env = {"SIM_DEVICE_ID": "env-sensor-01", "SIM_COUNT": "2", "SIM_INTERVAL": "0.01"}
        result = _run_cli("--dry-run", "--device-id", "cli-sensor-01", "--count", "1", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        samples = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        self.assertEqual(len(samples), 1)
        self.assertEqual(samples[0]["device_id"], "cli-sensor-01")

    def test_invalid_arguments_fail_cleanly_and_password_is_not_echoed(self) -> None:
        bad_interval = _run_cli("--dry-run", "--count", "1", "--interval", "0", "--seed", "1")
        self.assertEqual(bad_interval.returncode, 2)
        self.assertIn("--interval", bad_interval.stderr)

        password_only = _run_cli("--dry-run", "--count", "1", "--password", "top-secret-value")
        self.assertEqual(password_only.returncode, 2)
        self.assertIn("--username", password_only.stderr)
        self.assertNotIn("top-secret-value", password_only.stderr + password_only.stdout)

        bad_topic = _run_cli("--dry-run", "--count", "1", "--topic", "sensors/+/telemetry")
        self.assertEqual(bad_topic.returncode, 2)
        self.assertIn("通配符", bad_topic.stderr)

    def test_version_and_help_work_with_unicode_text(self) -> None:
        version = _run_cli("--version")
        self.assertEqual(version.returncode, 0)
        self.assertIn("simulate_mqtt.py", version.stdout)

        help_result = _run_cli("--help")
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn("--smoke-chance", help_result.stdout)
        self.assertIn("CO₂", help_result.stdout)


class SampleDataTests(unittest.TestCase):
    def test_committed_sample_file_is_valid_and_covers_all_alarm_types(self) -> None:
        sample_path = ROOT / "data" / "sample_telemetry.jsonl"
        with sample_path.open(encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle if line.strip()]

        self.assertEqual(len(rows), 160)
        for row in rows:
            sm.validate_payload(row)
        inferred = {_infer_alarm_type(row) for row in rows if row["alarm"] == 1}
        self.assertEqual(inferred, {"smoke", "high_temperature", "high_co2", "high_humidity"})


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            raise EOFError("连接提前关闭")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _read_packet(sock: socket.socket) -> tuple[int, bytes]:
    first = _recv_exact(sock, 1)[0]
    multiplier = 1
    remaining = 0
    while True:
        digit = _recv_exact(sock, 1)[0]
        remaining += (digit & 0x7F) * multiplier
        if not digit & 0x80:
            break
        multiplier *= 128
        if multiplier > 128**3:
            raise ValueError("MQTT remaining length 非法")
    body = _recv_exact(sock, remaining) if remaining else b""
    return first, body


def _read_binary(data: bytes, pos: int) -> tuple[bytes, int]:
    length = int.from_bytes(data[pos : pos + 2], "big")
    pos += 2
    return data[pos : pos + length], pos + length


def _read_utf8(data: bytes, pos: int) -> tuple[str, int]:
    raw, pos = _read_binary(data, pos)
    return raw.decode("utf-8"), pos


class MiniMqttBroker:
    """只实现测试需要的 MQTT 3.1.1 子集：CONNECT/CONNACK、PUBLISH/PUBACK、PING、DISCONNECT。"""

    def __init__(self) -> None:
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(1)
        self._listener.settimeout(5.0)
        self.port = self._listener.getsockname()[1]
        self.messages: list[dict] = []
        self.username: str | None = None
        self.password: str | None = None
        self.client_id: str | None = None
        self.protocol_level: int | None = None
        self.error: BaseException | None = None
        self._finished = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)

    def start(self) -> "MiniMqttBroker":
        self.thread.start()
        return self

    def join(self, timeout: float = 5.0) -> None:
        self._finished.wait(timeout)

    def _serve(self) -> None:
        connection: socket.socket | None = None
        try:
            connection, _ = self._listener.accept()
            connection.settimeout(5.0)
            first, body = _read_packet(connection)
            if first >> 4 != 1:
                raise AssertionError("客户端的第一条报文应为 CONNECT")
            self._parse_connect(body)
            connection.sendall(b"\x20\x02\x00\x00")  # CONNACK: 接受连接
            while True:
                try:
                    first, body = _read_packet(connection)
                except (socket.timeout, EOFError):
                    break
                packet_type = first >> 4
                if packet_type == 3:  # PUBLISH
                    qos = (first >> 1) & 0x03
                    pos = 0
                    topic, pos = _read_utf8(body, pos)
                    packet_id: int | None = None
                    if qos > 0:
                        packet_id = int.from_bytes(body[pos : pos + 2], "big")
                        pos += 2
                    payload = json.loads(body[pos:].decode("utf-8"))
                    self.messages.append(
                        {
                            "topic": topic,
                            "payload": payload,
                            "qos": qos,
                            "retain": bool(first & 0x01),
                        }
                    )
                    if qos == 1 and packet_id is not None:
                        connection.sendall(b"\x40\x02" + packet_id.to_bytes(2, "big"))
                elif packet_type == 12:  # PINGREQ
                    connection.sendall(b"\xd0\x00")
                elif packet_type == 14:  # DISCONNECT
                    break
        except BaseException as exc:  # 测试线程内记录，由主线程断言
            self.error = exc
        finally:
            if connection is not None:
                try:
                    connection.close()
                except OSError:
                    pass
            try:
                self._listener.close()
            except OSError:
                pass
            self._finished.set()

    def _parse_connect(self, body: bytes) -> None:
        pos = 0
        protocol_name, pos = _read_utf8(body, pos)
        if protocol_name != "MQTT":
            raise AssertionError(f"协议名错误: {protocol_name!r}")
        self.protocol_level = body[pos]
        pos += 1
        flags = body[pos]
        pos += 1
        pos += 2  # keepalive
        self.client_id, pos = _read_utf8(body, pos)
        if flags & 0x04:  # will flag
            _, pos = _read_utf8(body, pos)
            _, pos = _read_binary(body, pos)
        if flags & 0x80:
            self.username, pos = _read_utf8(body, pos)
        if flags & 0x40:
            raw_password, pos = _read_binary(body, pos)
            self.password = raw_password.decode("utf-8")


class MqttIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        # 隔离开发机环境变量与本地 config.py，保证默认 topic / 参数不被外部配置改变
        self._env_backup = {
            name: os.environ.pop(name)
            for name in list(os.environ)
            if name.startswith(("MQTT_", "SIM_"))
        }
        self._config_backup = sm.CONFIG
        sm.CONFIG = {}

    def tearDown(self) -> None:
        os.environ.update(self._env_backup)
        sm.CONFIG = self._config_backup

    def test_publishes_with_default_qos_zero(self) -> None:
        logging.getLogger("simulate_mqtt").setLevel(logging.ERROR)
        broker = MiniMqttBroker().start()
        try:
            exit_code = sm.main(
                [
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(broker.port),
                    "--count",
                    "2",
                    "--interval",
                    "0.01",
                    "--seed",
                    "1",
                    "--smoke-chance",
                    "0",
                    "--alarm-chance",
                    "0",
                ]
            )
            broker.join(timeout=5.0)
        finally:
            broker.join(timeout=5.0)

        self.assertEqual(exit_code, 0)
        self.assertIsNone(broker.error)
        self.assertEqual(len(broker.messages), 2)
        for message in broker.messages:
            self.assertEqual(message["topic"], "testtopic/1")
            self.assertEqual(message["qos"], 0)
            self.assertFalse(message["retain"])
            payload = message["payload"]
            sm.validate_payload(payload)
            self.assertEqual(list(payload.keys()), list(sm.REQUIRED_FIELDS))
            self.assertEqual(payload["smoke"], 0)
            self.assertEqual(payload["alarm"], 0)

    def test_publishes_valid_messages_over_mqtt_with_auth_and_qos1(self) -> None:
        logging.getLogger("simulate_mqtt").setLevel(logging.ERROR)
        broker = MiniMqttBroker().start()
        try:
            exit_code = sm.main(
                [
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(broker.port),
                    "--count",
                    "3",
                    "--interval",
                    "0.01",
                    "--seed",
                    "2026",
                    "--qos",
                    "1",
                    "--topic",
                    "test/sensor/telemetry",
                    "--username",
                    "tester",
                    "--password",
                    "s3cret",
                    "--smoke-chance",
                    "0",
                    "--alarm-chance",
                    "0",
                ]
            )
            broker.join(timeout=5.0)
        finally:
            # 即使断言失败也要尽量让后台线程退出
            broker.join(timeout=5.0)

        self.assertEqual(exit_code, 0)
        self.assertIsNone(broker.error)
        self.assertEqual(broker.protocol_level, 4)  # MQTT 3.1.1
        self.assertEqual(broker.username, "tester")
        self.assertEqual(broker.password, "s3cret")
        self.assertIsNotNone(broker.client_id)
        self.assertTrue(broker.client_id.startswith("sim-"))
        self.assertEqual(len(broker.messages), 3)

        for message in broker.messages:
            self.assertEqual(message["topic"], "test/sensor/telemetry")
            self.assertEqual(message["qos"], 1)
            self.assertFalse(message["retain"])
            payload = message["payload"]
            sm.validate_payload(payload)
            self.assertEqual(payload["alarm"], 0)


if __name__ == "__main__":
    unittest.main()
