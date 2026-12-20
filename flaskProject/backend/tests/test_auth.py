"""真实 MySQL 集成测试：只使用自动创建并清理的 iot_auth_test_* 数据库。"""
import importlib
import os
import re
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import pymysql
from werkzeug.security import check_password_hash

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


@unittest.skipUnless(os.environ.get('IOT_TEST_MYSQL') == '1', '设置 IOT_TEST_MYSQL=1 才运行独立数据库测试')
class AuthIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import config
        cls.database = 'iot_auth_test_' + uuid.uuid4().hex
        cls.settings = dict(config.DB_CONFIG)
        cls.settings.pop('database', None)
        cls.admin = pymysql.connect(**cls.settings)
        cls.addClassCleanup(cls.cleanup_database)
        with cls.admin.cursor() as cur:
            cur.execute(f'CREATE DATABASE `{cls.database}` CHARACTER SET utf8mb4')
        cls.settings['database'] = cls.database
        with cls.connect() as conn:
            with conn.cursor() as cur:
                for statement in (BACKEND / 'schema.sql').read_text(encoding='utf-8').split(';'):
                    statement = re.sub(r'--[^\n]*', '', statement).strip()
                    if statement and not statement.startswith(('CREATE DATABASE', 'USE ')):
                        cur.execute(statement)
            conn.commit()
        cls.module = importlib.import_module('app')
        cls.database_patch = patch.object(cls.module, 'DB_CONFIG', cls.settings)
        cls.database_patch.start()
        cls.addClassCleanup(cls.database_patch.stop)
        cls.module.app.config['TESTING'] = True

    @classmethod
    def connect(cls):
        return pymysql.connect(**cls.settings)

    @classmethod
    def cleanup_database(cls):
        try:
            with cls.admin.cursor() as cur:
                cur.execute(f'DROP DATABASE IF EXISTS `{cls.database}`')
        finally:
            cls.admin.close()

    def setUp(self):
        self.client = self.module.app.test_client()
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute('DELETE FROM users')
                cur.execute('SELECT * FROM mqtt_data ORDER BY id')
                self.sensor_snapshot = cur.fetchall()
            conn.commit()
        self.csrf = self.client.get('/api/session').json['csrf_token']

    def tearDown(self):
        with self.connect() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT * FROM mqtt_data ORDER BY id')
                self.assertEqual(cur.fetchall(), self.sensor_snapshot)

    def post(self, path, data=None, token=None):
        return self.client.post(path, json=data, headers={'X-CSRF-Token': self.csrf if token is None else token})

    def register(self):
        return self.post('/api/register', dict(username='TestUser', password='Password123'))

    def login(self):
        response = self.post('/api/login', dict(username='TestUser', password='Password123'))
        if response.status_code == 200:
            self.csrf = response.json['csrf_token']
        return response

    def test_public_pages_and_protected_dashboard(self):
        for page in ('/login.html', '/register.html', '/static/js/api.js', '/static/css/auth.css'):
            response = self.client.get(page)
            self.assertEqual(response.status_code, 200)
            response.close()
        for page in ('/', '/index.html'):
            response = self.client.get(page)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.location, '/login.html')
        for path in ('/api/sensor/latest', '/api/sensor/history'):
            self.assertEqual(self.client.get(path).status_code, 401)

    def test_register_persists_password_hash(self):
        self.assertEqual(self.register().status_code, 201)
        with self.connect() as conn:
            with conn.cursor(pymysql.cursors.DictCursor) as cur:
                cur.execute('SELECT * FROM users WHERE username=%s', ('TestUser',))
                user = cur.fetchone()
        self.assertIsNotNone(user['created_at'])
        self.assertNotEqual(user['password_hash'], 'Password123')
        self.assertTrue(check_password_hash(user['password_hash'], 'Password123'))
        self.assertIsNone(self.client.get('/api/session').json['user'])
        # 新浏览器会话仍能从 MySQL 登录该账号。
        self.client = self.module.app.test_client()
        self.csrf = self.client.get('/api/session').json['csrf_token']
        self.assertEqual(self.login().status_code, 200)

    def test_duplicate_username(self):
        self.assertEqual(self.register().status_code, 201)
        response = self.register()
        self.assertEqual(response.status_code, 409)
        self.assertIn('已存在', response.json['error'])

    def test_invalid_registration(self):
        for username, password in [('ab', 'Password123'), ('1abc', 'Password123'),
                                   ('abc', '12345678'), ('abc', 'abcdefgh'),
                                   ('abc', 'short1'), ('abc', None), ([], 'Password123')]:
            with self.subTest(username=username, password_type=type(password).__name__):
                self.assertEqual(self.post('/api/register', dict(username=username, password=password)).status_code, 400)

    def test_invalid_json_and_login_types(self):
        self.assertEqual(self.post('/api/register', []).status_code, 400)
        for data in [None, [], dict(username=[], password='Password123'), dict(username='abc', password=None)]:
            self.assertEqual(self.post('/api/login', data).status_code, 400)

    def test_wrong_password_and_sql_injection(self):
        self.register()
        for username, password in [('TestUser', 'WrongPassword1'), ("x' OR 1=1 --", 'Password123'), ('Nobody', 'Password123')]:
            self.assertEqual(self.post('/api/login', dict(username=username, password=password)).status_code, 401)
            self.assertIsNone(self.client.get('/api/session').json['user'])

    def test_csrf_required_and_rotated(self):
        for path in ('/api/register', '/api/login', '/api/logout'):
            self.assertEqual(self.post(path, {}, token='invalid').status_code, 403)
            self.assertEqual(self.client.post(path, json={}).status_code, 403)
        self.register()
        previous = self.csrf
        self.assertEqual(self.login().status_code, 200)
        self.assertNotEqual(previous, self.csrf)
        self.assertEqual(self.post('/api/logout', token=previous).status_code, 403)

    def test_login_sensor_contract_and_logout(self):
        self.register()
        self.assertEqual(self.login().status_code, 200)
        state = self.client.get('/api/session')
        self.assertEqual(state.json['user']['username'], 'TestUser')
        self.assertNotIn('password_hash', state.json['user'])
        page = self.client.get('/')
        self.assertEqual(page.status_code, 200)
        page.close()
        expected = {'id', 'device_id', 'temperature', 'humidity', 'co2', 'smoke', 'alarm', 'created_at'}
        for path in ('/api/sensor/latest', '/api/sensor/history?limit=2'):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIsInstance(response.json, list)
            self.assertTrue(response.json)
            self.assertEqual(set(response.json[0]), expected)
        self.assertEqual(self.post('/api/logout').status_code, 200)
        self.assertEqual(self.client.get('/api/sensor/latest').status_code, 401)
        self.assertIsNone(self.client.get('/api/session').json['user'])

    def test_database_unavailable(self):
        with patch.object(pymysql, 'connect', side_effect=pymysql.OperationalError(2003, 'unavailable')):
            response = self.login()
        self.assertEqual(response.status_code, 503)
        self.assertIn('暂不可用', response.json['error'])

    def test_private_responses_not_cached(self):
        response = self.client.get('/api/session')
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        # setUp 已设置会话，使用全新客户端检查 Cookie 属性。
        cookies = self.module.app.test_client().get('/api/session').headers.getlist('Set-Cookie')
        self.assertTrue(any('HttpOnly' in cookie and 'SameSite=Lax' in cookie for cookie in cookies))


if __name__ == '__main__':
    unittest.main()
