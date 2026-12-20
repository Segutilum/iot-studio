"""网页控制 vd_inject 模型，通过 MQTT 发布；不执行浏览器传入的脚本或命令。"""
import atexit
from dataclasses import replace
import importlib.util
import os
from pathlib import Path
import sys
import threading
import time
import uuid

from flask import Blueprint, jsonify, request

ROOT = Path(__file__).resolve().parents[2]


def load_simulator():
    name = '_iot_web_sensor_simulator'
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / 'vd_inject/scripts/simulate_mqtt.py')
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(name, None)
            raise
    return sys.modules[name]


def settings(module):
    args = module.build_parser().parse_args([])
    # 未单独配置注入脚本时，优先沿用本机接收端的 broker 和认证。
    receiver = module.load_config(ROOT / 'MQTTprj/config.py')
    for key, attr in [('MQTT_HOST', 'host'), ('MQTT_PORT', 'port'), ('MQTT_TOPIC', 'topic'),
                      ('MQTT_USERNAME', 'username'), ('MQTT_PASSWORD', 'password')]:
        if key not in module.CONFIG and key not in os.environ and key in receiver:
            setattr(args, attr, receiver[key])
    # 独立的模拟设备、客户端，不抢占 MQTTX 或真实设备的连接。
    args.device_id = 'web-sim-001'
    args.client_id = 'web-sim-' + uuid.uuid4().hex[:12]
    args.interval = max(1.0, float(args.interval))
    config = module._config_from_args(args)
    config = replace(config, smoke_chance=0, alarm_chance=0)
    return args, config


class SimulationController:
    def __init__(self, settings_factory=settings):
        self.settings_factory = settings_factory
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.stop_event = threading.Event()
        self.thread = None
        self.state = dict(running=False, connected=False, mode='stopped', stopping=False,
                          sent=0, device_id='web-sim-001', error='', latest=None, anomalies=[])

    def snapshot(self):
        with self.lock:
            return {**self.state, 'anomalies': list(self.state['anomalies'])}

    def command(self, mode, anomalies=None):
        if mode not in ('normal', 'abnormal', 'custom', 'stop'):
            raise ValueError('仿真操作无效')
        allowed = ('temperature', 'humidity', 'co2', 'smoke')
        if mode == 'custom':
            if (not isinstance(anomalies, list) or len(anomalies) > 4
                    or any(not isinstance(x, str) or x not in allowed for x in anomalies)
                    or len(set(anomalies)) != len(anomalies)):
                raise ValueError('请选择有效的异常传感器')
            selected = [x for x in allowed if x in anomalies]
        elif anomalies is not None:
            raise ValueError('只有 custom 模式可以指定异常传感器')
        else:
            selected = ['temperature', 'smoke'] if mode == 'abnormal' else []
        with self.lock:
            if mode == 'stop':
                self.stop_event.set()
                self.wake.set()
                self.state['stopping'] = self.state['running']
                return self.snapshot()
            if self.state['stopping']:
                raise ValueError('仿真正在停止，请稍后再开启')
            if self.thread and self.thread.is_alive():
                self.state['mode'] = mode
                self.state['anomalies'] = selected
                self.wake.set()
                return self.snapshot()
            module = load_simulator()
            try:
                args, config = self.settings_factory(module)
            except (ValueError, TypeError, OSError, SystemExit):
                raise ValueError('仿真配置无效，请检查 vd_inject/config.py 和 MQTTprj/config.py') from None
            self.stop_event.clear()
            self.wake.clear()
            self.state.update(running=True, connected=False, mode=mode, stopping=False,
                              sent=0, error='', latest=None, device_id=config.device_id, anomalies=selected)
            self.thread = threading.Thread(target=self._run, args=(module, args, config), daemon=True,
                                           name='iot-web-simulation')
            self.thread.start()
            return self.snapshot()

    def close(self):
        self.command('stop')
        thread = self.thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=7)

    def _run(self, module, args, config):
        client = None
        started = False
        connected = threading.Event()
        failed = threading.Event()

        def on_connect(_client, _userdata, _flags, reason, _properties=None):
            if module._reason_code_value(reason) == 0:
                connected.set()
            else:
                failed.set()

        def on_disconnect(*_args):
            connected.clear()
            with self.lock:
                self.state['connected'] = False

        try:
            generator = module.SensorSimulator(config)
            client = module._build_mqtt_client(args)
            client.on_connect = on_connect
            client.on_disconnect = on_disconnect
            client.connect_timeout = 5
            client.connect_async(args.host, args.port, args.keepalive)
            client.loop_start()
            started = True
            deadline = time.monotonic() + 8
            while not connected.wait(.1):
                if self.stop_event.is_set():
                    return
                if failed.is_set():
                    raise RuntimeError('MQTT连接被拒绝，请检查账号、密码和权限')
                if time.monotonic() >= deadline:
                    raise RuntimeError('MQTT连接超时，请检查 EMQX 服务及仿真配置')
            with self.lock:
                self.state['connected'] = True
            while not self.stop_event.is_set():
                with self.lock:
                    self.wake.clear()
                    mode = self.state['mode']
                    anomalies = list(self.state['anomalies'])
                if not connected.is_set():
                    raise RuntimeError('MQTT连接已断开，请检查后重新开启仿真')
                sample = generator.next_demo_sample(mode, anomalies)
                info = client.publish(args.topic, module.encode_payload(sample), qos=args.qos, retain=False)
                if info.rc != 0:
                    raise RuntimeError('MQTT发布失败，请检查连接和主题权限')
                info.wait_for_publish(timeout=5)
                if not info.is_published():
                    raise RuntimeError('MQTT发布超时，请检查连接后重试')
                with self.lock:
                    self.state['sent'] += 1
                    self.state['latest'] = sample
                self.wake.wait(args.interval)
        except RuntimeError as error:
            with self.lock:
                # 错误文本由本模块定义；第三方异常不回显连接信息。
                self.state['error'] = str(error) if str(error).startswith('MQTT') else '仿真运行失败，请检查 MQTT 配置和依赖'
        except Exception:
            with self.lock:
                self.state['error'] = '仿真运行失败，请检查 MQTT 配置和 paho-mqtt 依赖'
        finally:
            if client:
                try:
                    client.disconnect()
                    if started:
                        client.loop_stop()
                except Exception:
                    pass
            with self.lock:
                self.state.update(running=False, connected=False, stopping=False, mode='stopped', anomalies=[])


def install_simulation(app, controller=None):
    controller = controller or SimulationController()
    app.extensions['simulation'] = controller
    atexit.register(controller.close)
    api = Blueprint('simulation', __name__)

    @api.get('/api/simulation')
    def status():
        return jsonify(controller.snapshot())

    @api.post('/api/simulation')
    def control():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or 'mode' not in data or set(data)-{'mode','anomalies'}:
            return jsonify(error='请指定仿真模式'), 400
        try:
            return jsonify(controller.command(data['mode'], data.get('anomalies')))
        except ValueError as error:
            return jsonify(error=str(error)), 400
        except Exception:
            app.logger.error('无法加载网页仿真模块，请检查 vd_inject 和运行依赖')
            return jsonify(error='无法加载仿真模块，请检查 vd_inject 和运行依赖'), 503

    app.register_blueprint(api)
