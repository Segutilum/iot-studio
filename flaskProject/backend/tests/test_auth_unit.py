"""账号功能测试，不连接或修改任何真实数据库。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import pymysql
from flask import Flask
from werkzeug.security import check_password_hash, generate_password_hash

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from auth import install_auth


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cursor = self.conn.cursor.return_value.__enter__.return_value
        self.get_conn = MagicMock(return_value=self.conn)
        self.app = Flask(__name__)
        with patch.dict('os.environ', {'SECRET_KEY': 'unit-test-only-secret'}):
            install_auth(self.app, self.get_conn, Path(__file__).resolve().parents[2] / 'frontend')
        self.app.config['TESTING'] = True
        self.client = self.app.test_client()
        self.csrf = self.client.get('/api/session').json['csrf_token']

    def post(self, path, data=None, token=None):
        return self.client.post(path, json=data, headers={'X-CSRF-Token': self.csrf if token is None else token})

    def test_registration_hash_and_transaction(self):
        response = self.post('/api/register', dict(username='TestUser', password='Password123'))
        self.assertEqual(response.status_code, 201)
        sql, params = self.cursor.execute.call_args.args
        self.assertEqual(sql, 'INSERT INTO users (username, password_hash) VALUES (%s, %s)')
        self.assertEqual(params[0], 'TestUser')
        self.assertNotEqual(params[1], 'Password123')
        self.assertTrue(check_password_hash(params[1], 'Password123'))
        self.conn.commit.assert_called_once()
        self.conn.close.assert_called_once()

    def test_duplicate_rolls_back(self):
        self.cursor.execute.side_effect = pymysql.IntegrityError(1062, 'duplicate')
        response = self.post('/api/register', dict(username='TestUser', password='Password123'))
        self.assertEqual(response.status_code, 409)
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()
        self.conn.close.assert_called_once()

    def test_invalid_inputs_do_not_connect(self):
        for data in [[], {}, dict(username=[], password='Password123'),
                     dict(username='a', password='Password123'), dict(username='abc', password='12345678')]:
            self.assertEqual(self.post('/api/register', data).status_code, 400)
        self.get_conn.assert_not_called()

    def test_csrf_and_anonymous_access(self):
        for path in ('/api/register', '/api/login', '/api/logout'):
            self.assertEqual(self.post(path, {}, token='bad').status_code, 403)
            self.assertEqual(self.client.post(path, json={}).status_code, 403)
        self.assertEqual(self.client.get('/').location, '/login.html')
        self.assertEqual(self.client.get('/api/sensor/latest').status_code, 401)
        self.get_conn.assert_not_called()

    def test_login_and_logout(self):
        self.cursor.fetchone.return_value = dict(id=12, username='TestUser', password_hash=generate_password_hash('Password123'))
        response = self.post('/api/login', dict(username='TestUser', password='Password123'))
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.json['csrf_token'], self.csrf)
        self.assertEqual(response.json['user'], dict(id=12, username='TestUser'))
        self.assertEqual(self.client.get('/api/session').json['user'], dict(id=12, username='TestUser'))
        self.csrf = response.json['csrf_token']
        self.assertEqual(self.post('/api/logout').status_code, 200)
        self.assertIsNone(self.client.get('/api/session').json['user'])
        self.assertEqual(self.client.get('/api/sensor/latest').status_code, 401)

    def test_wrong_password(self):
        self.cursor.fetchone.return_value = dict(id=12, username='TestUser', password_hash=generate_password_hash('Password123'))
        response = self.post('/api/login', dict(username='TestUser', password='wrong'))
        self.assertEqual(response.status_code, 401)
        self.assertIsNone(self.client.get('/api/session').json['user'])

    def test_missing_table_does_not_create_or_alter_tables(self):
        self.cursor.execute.side_effect = pymysql.ProgrammingError(1146, 'missing users')
        response = self.post('/api/login', dict(username='TestUser', password='Password123'))
        self.assertEqual(response.status_code, 503)
        self.assertIn('20261217_add_users.sql', response.json['error'])
        self.assertEqual(self.cursor.execute.call_count, 1)
        self.assertTrue(self.cursor.execute.call_args.args[0].startswith('SELECT '))
        self.conn.close.assert_called_once()

    def test_database_unavailable(self):
        self.get_conn.side_effect = pymysql.OperationalError(2003, 'unavailable')
        response = self.post('/api/login', dict(username='TestUser', password='Password123'))
        self.assertEqual(response.status_code, 503)
        self.assertIn('暂不可用', response.json['error'])

    def test_public_pages_and_cache_control(self):
        for path in ('/login.html', '/register.html'):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            response.close()
        self.get_conn.assert_not_called()


if __name__ == '__main__':
    unittest.main()
