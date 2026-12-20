"""从课程项目迁入的独立账号模块；不修改传感器表或查询。"""
import os
import re
import secrets
from pathlib import Path

import pymysql
from flask import Blueprint, jsonify, redirect, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash


def install_auth(app, get_db_conn, frontend_dir):
    secret = os.environ.get('SECRET_KEY')
    if not secret:
        secret_file = Path(app.instance_path) / '.session-secret'
        secret_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            with secret_file.open('x', encoding='ascii') as file:
                file.write(secrets.token_hex(32))
        except FileExistsError:
            pass
        secret = secret_file.read_text(encoding='ascii').strip()
        if not secret:
            raise RuntimeError('登录密钥文件为空，请检查 instance/.session-secret')
    app.config.update(SECRET_KEY=secret, SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE='Lax', MAX_CONTENT_LENGTH=65536)
    auth = Blueprint('auth', __name__)

    @app.before_request
    def protect_dashboard():
        if request.path in ('/', '/index.html') and not session.get('user_id'):
            return redirect('/login.html')
        if (request.path.startswith('/api/sensor/') or request.path == '/api/simulation') and not session.get('user_id'):
            return jsonify(error='请先登录'), 401
        if request.path in ('/api/register', '/api/login', '/api/logout', '/api/simulation') and request.method == 'POST':
            token = request.headers.get('X-CSRF-Token', '')
            expected = session.get('csrf', '')
            if not expected or not secrets.compare_digest(token.encode(), expected.encode()):
                return jsonify(error='页面验证已失效，请刷新后重试'), 403

    @app.after_request
    def no_cache_private_pages(response):
        if request.path in ('/', '/index.html', '/login.html', '/register.html') or request.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @auth.get('/login.html')
    def login_page():
        return send_from_directory(str(frontend_dir), 'login.html')

    @auth.get('/register.html')
    def register_page():
        return send_from_directory(str(frontend_dir), 'register.html')

    @auth.get('/index.html')
    def index_page():
        return redirect('/')

    @auth.get('/api/session')
    def current_session():
        if 'csrf' not in session:
            session['csrf'] = secrets.token_hex(24)
        user = dict(id=session['user_id'], username=session['username']) if session.get('user_id') else None
        return jsonify(csrf_token=session['csrf'], user=user)

    def body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValueError('请提交JSON对象')
        return data

    @auth.errorhandler(ValueError)
    def invalid(error):
        return jsonify(error=str(error)), 400

    @auth.errorhandler(pymysql.MySQLError)
    def database_error(error):
        app.logger.error('账号数据库操作失败（MySQL 错误码 %s）', error.args[0] if error.args else 'unknown')
        if error.args and error.args[0] == 1146:
            return jsonify(error='账号表尚未创建，请在项目数据库中执行 migrations/20261217_add_users.sql'), 503
        return jsonify(error='账号数据库暂不可用，请检查 MySQL 服务和 backend/config.py 配置'), 503

    @auth.post('/api/register')
    def register():
        data = body()
        username, password = data.get('username', ''), data.get('password', '')
        if not isinstance(username, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{2,31}', username):
            raise ValueError('用户名须为3–32位字母、数字或下划线，以字母开头')
        if not isinstance(password, str) or not 8 <= len(password) <= 128 or not re.search('[A-Za-z]', password) or not re.search('[0-9]', password):
            raise ValueError('密码须为8–128位，并包含字母和数字')
        password_hash = generate_password_hash(password)
        conn = get_db_conn()
        try:
            with conn.cursor() as cur:
                cur.execute('INSERT INTO users (username, password_hash) VALUES (%s, %s)',
                            (username, password_hash))
            conn.commit()
        except pymysql.IntegrityError as error:
            conn.rollback()
            if error.args and error.args[0] == 1062:
                return jsonify(error='用户名已存在'), 409
            raise
        except pymysql.MySQLError:
            conn.rollback()
            raise
        finally:
            conn.close()
        return jsonify(message='注册成功，请登录'), 201

    @auth.post('/api/login')
    def login():
        data = body()
        username, password = data.get('username'), data.get('password')
        if not isinstance(username, str) or not isinstance(password, str) or not 3 <= len(username) <= 32 or not 1 <= len(password) <= 128:
            raise ValueError('账号或密码格式无效')
        conn = get_db_conn()
        try:
            with conn.cursor(pymysql.cursors.DictCursor) as cur:
                cur.execute('SELECT id, username, password_hash FROM users WHERE username=%s', (username,))
                user = cur.fetchone()
        finally:
            conn.close()
        if not user or not check_password_hash(user['password_hash'], password):
            return jsonify(error='用户名或密码错误'), 401
        session.clear()
        session.update(user_id=user['id'], username=user['username'], csrf=secrets.token_hex(24))
        return jsonify(message='登录成功', csrf_token=session['csrf'],
                       user=dict(id=user['id'], username=user['username']))

    @auth.post('/api/logout')
    def logout():
        session.clear()
        return jsonify(message='已退出')

    app.register_blueprint(auth)
