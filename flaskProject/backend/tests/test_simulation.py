"""网页仿真控制与六字段报文测试；不使用真实数据库。"""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import json
import sys
import time
import unittest

from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auth import install_auth
from simulation import SimulationController, install_simulation, load_simulator, settings


def wait_for(predicate, timeout=3):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError('等待仿真状态超时')


class FakeClient:
    def __init__(self):
        self.messages = []
        self.disconnected = False

    def connect_async(self, *args): pass
    def loop_start(self): self.on_connect(self, None, None, 0)
    def disconnect(self): self.disconnected = True
    def loop_stop(self): pass

    def publish(self, topic, payload, **kwargs):
        self.messages.append((topic, json.loads(payload)))
        return SimpleNamespace(rc=0, wait_for_publish=lambda **kw: None, is_published=lambda: True)


class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.module = load_simulator()
        self.client = FakeClient()
        self.config = self.module.SimulationConfig(device_id='web-sim-001', seed=42,
                                                   smoke_chance=0, alarm_chance=0)
        self.args = SimpleNamespace(host='127.0.0.1', port=1883, keepalive=30, topic='web-test',
                                    qos=0, interval=.05)
        self.controller = SimulationController(lambda module: (self.args, self.config))
        self.patch = patch.object(self.module, '_build_mqtt_client', return_value=self.client)
        self.patch.start()

    def tearDown(self):
        self.controller.close()
        self.patch.stop()

    def test_normal_abnormal_restore_and_stop(self):
        self.controller.command('normal')
        wait_for(lambda: len(self.client.messages) >= 2)
        self.assertTrue(all(row['alarm'] == 0 for _, row in self.client.messages))
        first_thread = self.controller.thread
        self.controller.command('abnormal')
        wait_for(lambda: self.controller.snapshot()['latest']['smoke'] == 1)
        wait_for(lambda: self.controller.snapshot()['latest']['temperature'] >= self.config.thresholds.temp_high)
        row = self.controller.snapshot()['latest']
        self.assertEqual(row['alarm'], 1)
        self.assertGreaterEqual(row['temperature'], self.config.thresholds.temp_high)
        self.module.validate_payload(row)
        self.controller.command('normal')
        wait_for(lambda: self.controller.snapshot()['latest']['alarm'] == 0)
        self.assertIs(self.controller.thread, first_thread)
        self.controller.close()
        self.assertFalse(self.controller.snapshot()['running'])
        self.assertTrue(self.client.disconnected)
        sent = len(self.client.messages)
        time.sleep(.1)
        self.assertEqual(len(self.client.messages), sent)

    def test_direct_abnormal_and_repeated_clicks(self):
        self.controller.command('abnormal')
        wait_for(lambda: self.controller.snapshot()['sent'] > 0)
        thread = self.controller.thread
        for _ in range(10): self.controller.command('abnormal')
        self.assertIs(self.controller.thread, thread)
        wait_for(lambda: self.controller.snapshot()['latest']['smoke'] == 1)
        self.assertEqual(self.controller.snapshot()['latest']['alarm'], 1)

    def test_connection_failure_and_retry(self):
        self.client.loop_start = lambda: self.client.on_connect(self.client, None, None, 5)
        self.controller.command('normal')
        wait_for(lambda: not self.controller.snapshot()['running'])
        self.assertIn('连接被拒绝', self.controller.snapshot()['error'])
        self.assertFalse(self.client.messages)
        self.controller.thread.join(1)
        self.client.loop_start = lambda: self.client.on_connect(self.client, None, None, 0)
        self.controller.command('normal')
        wait_for(lambda: self.controller.snapshot()['sent'] > 0)
        self.assertEqual(self.controller.snapshot()['error'], '')

    def test_publish_failure_is_not_reported_as_sent(self):
        self.client.publish = lambda *a, **kw: SimpleNamespace(rc=4)
        self.controller.command('normal')
        wait_for(lambda: not self.controller.snapshot()['running'])
        self.assertEqual(self.controller.snapshot()['sent'], 0)
        self.assertIn('发布失败', self.controller.snapshot()['error'])

    def test_six_fields_and_custom_thresholds(self):
        config = replace(self.config, thresholds=self.module.Thresholds(20, 30, 500, 10))
        generator = self.module.SensorSimulator(config)
        for mode in ['normal', 'abnormal', 'normal']:
            for _ in range(30):
                row = generator.next_demo_sample(mode)
                self.assertEqual(set(row), set(self.module.REQUIRED_FIELDS))
                self.module.validate_payload(row, config.thresholds)
            self.assertEqual(row['alarm'], int(mode == 'abnormal'))

    def test_api_requires_login_csrf_and_fixed_modes(self):
        app = Flask(__name__)
        with patch.dict('os.environ', {'SECRET_KEY': 'web-simulation-test-only'}):
            install_auth(app, MagicMock(), Path(__file__).resolve().parents[2] / 'frontend')
        install_simulation(app, self.controller)
        client = app.test_client()
        self.assertEqual(client.get('/api/simulation').status_code, 401)
        self.assertEqual(client.post('/api/simulation', json={'mode': 'abnormal'}).status_code, 401)
        with client.session_transaction() as session:
            session.update(user_id=1, username='test', csrf='token')
        self.assertEqual(client.post('/api/simulation', json={'mode': 'normal'}).status_code, 403)
        headers = {'X-CSRF-Token': 'token'}
        for data in [[], {}, {'mode': 'shell'}, {'mode': []}, {'mode': 'normal', 'script': 'other.py'}]:
            self.assertEqual(client.post('/api/simulation', json=data, headers=headers).status_code, 400)
        self.assertEqual(client.post('/api/simulation', json={'mode': 'abnormal'}, headers=headers).status_code, 200)
        wait_for(lambda: self.controller.snapshot()['sent'] > 0)
        wait_for(lambda: self.controller.snapshot()['latest']['smoke'] == 1)
        self.assertEqual(client.get('/api/simulation').json['latest']['smoke'], 1)

    def test_independent_controls_and_combination(self):
        t = self.config.thresholds
        for sensor in ('temperature', 'humidity', 'co2', 'smoke'):
            generator = self.module.SensorSimulator(self.config)
            control = self.module.SensorSimulator(self.config)
            samples = [generator.next_demo_sample('custom', [sensor]) for _ in range(100)]
            normal = [control.next_demo_sample('normal') for _ in range(100)]
            for row in samples: self.module.validate_payload(row)
            last = samples[-1]
            self.assertEqual(last['alarm'], 1, sensor)
            self.assertEqual(last['smoke'], int(sensor == 'smoke'))
            if sensor == 'temperature':
                self.assertGreater(last['temperature'], t.temp_high)
                self.assertLess(last['humidity'], normal[-1]['humidity'] - 8)
                self.assertLess(last['co2'], t.co2_high)
            elif sensor == 'humidity':
                self.assertGreater(last['humidity'], t.humidity_high)
                self.assertLess(last['temperature'], t.temp_high)
                self.assertLess(last['co2'], t.co2_high)
            elif sensor == 'co2':
                self.assertGreater(last['co2'], t.co2_high)
                self.assertLess(last['temperature'], t.temp_high)
                self.assertLess(last['humidity'], t.humidity_high)
            else:
                self.assertEqual(last['temperature'], normal[-1]['temperature'])
                self.assertEqual(last['co2'], normal[-1]['co2'])
            recovered = [generator.next_demo_sample('normal') for _ in range(100)]
            self.assertEqual(recovered[-1]['alarm'], 0)
            self.assertTrue(any(r['alarm'] for r in recovered[:3]), '不应在撤除异常时伪造立即恢复')
            all_rows = samples + recovered
            for before, after in zip(all_rows, all_rows[1:]):
                self.assertLessEqual(abs(after['temperature']-before['temperature']), 1.31)
        generator = self.module.SensorSimulator(self.config)
        for _ in range(100): row = generator.next_demo_sample('custom', ['temperature', 'humidity', 'co2', 'smoke'])
        self.assertGreater(row['temperature'], t.temp_high)
        self.assertGreater(row['humidity'], t.humidity_high)
        self.assertGreater(row['co2'], t.co2_high)
        self.assertEqual(row['smoke'], 1)
        self.controller.command('custom', ['humidity'])
        wait_for(lambda: self.controller.snapshot()['sent'] > 0)
        thread = self.controller.thread
        self.controller.command('custom', ['co2','smoke'])
        self.assertEqual(self.controller.snapshot()['anomalies'], ['co2','smoke'])
        self.assertIs(self.controller.thread, thread)

    def test_custom_api_input(self):
        app = Flask(__name__)
        with patch.dict('os.environ', {'SECRET_KEY': 'web-simulation-test-only'}):
            install_auth(app, MagicMock(), Path('.'))
        install_simulation(app, self.controller)
        client = app.test_client()
        with client.session_transaction() as s:s.update(user_id=1,username='test',csrf='token')
        headers = {'X-CSRF-Token':'token'}
        for values in ['humidity', [1], [['smoke']], ['temperature','temperature'], ['unknown'], None]:
            self.assertEqual(client.post('/api/simulation',json=dict(mode='custom',anomalies=values),headers=headers).status_code,400)
        self.assertEqual(client.post('/api/simulation',json=dict(mode='normal',anomalies=['smoke']),headers=headers).status_code,400)
        response=client.post('/api/simulation',json=dict(mode='custom',anomalies=['humidity']),headers=headers)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json['anomalies'],['humidity'])
        snapshot=self.controller.snapshot()
        snapshot['anomalies'].append('smoke')
        self.assertEqual(self.controller.snapshot()['anomalies'],['humidity'])

    def test_receiver_connection_fallback(self):
        parser = self.module.build_parser()
        defaults = parser.parse_args([])
        defaults.username = defaults.password = None
        source = dict(MQTT_HOST='localhost', MQTT_PORT=1884, MQTT_TOPIC='same-topic',
                      MQTT_USERNAME='demo', MQTT_PASSWORD='not-a-real-password')
        with patch.dict('os.environ', {}, clear=True), patch.object(self.module, 'CONFIG', {}), \
             patch.object(self.module, 'build_parser', return_value=SimpleNamespace(parse_args=lambda _: defaults)), \
             patch.object(self.module, 'load_config', return_value=source):
            args, config = settings(self.module)
        self.assertEqual(args.topic, 'same-topic')
        self.assertEqual(args.username, 'demo')
        self.assertEqual(args.port, 1884)
        self.assertEqual(config.device_id, 'web-sim-001')
        self.assertTrue(args.client_id.startswith('web-sim-'))


if __name__ == '__main__': unittest.main()
