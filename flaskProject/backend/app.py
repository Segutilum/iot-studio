from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pymysql
from flask import Flask, jsonify, request, send_from_directory

from config import DB_CONFIG
from auth import install_auth
from simulation import install_simulation

FRONTEND_DIR = Path(__file__).resolve().parent.parent / 'frontend'

app = Flask(
    __name__,
    static_folder=str(FRONTEND_DIR / 'static'),
    static_url_path='/static',
)


# 页面入口：返回前端首页
@app.route('/')
def dashboard():
    return send_from_directory(str(FRONTEND_DIR), 'index.html')


# 数据库连接
def get_db_conn():
    return pymysql.connect(**DB_CONFIG)


def serialize_row(row):
    """把 Decimal 转 float、datetime 转字符串，保证 JSON 输出类型正确"""
    result = {}
    for key, value in row.items():
        if isinstance(value, Decimal):
            result[key] = float(value)
        elif isinstance(value, datetime):
            result[key] = value.strftime('%Y-%m-%d %H:%M:%S')
        else:
            result[key] = value
    return result


def query_db(sql, params=None):
    conn = get_db_conn()
    try:
        cur = conn.cursor(pymysql.cursors.DictCursor)
        try:
            cur.execute(sql, params)
            rows = cur.fetchall()
        finally:
            cur.close()
    finally:
        conn.close()
    return [serialize_row(row) for row in rows]


install_auth(app, get_db_conn, FRONTEND_DIR)
install_simulation(app)



# 接口1：每个设备最新一条
@app.route('/api/sensor/latest')
def get_latest():
    sql = """
        SELECT t.id, t.device_id, t.temperature, t.humidity,
               t.co2, t.smoke, t.alarm, t.created_at
        FROM mqtt_data t
        JOIN (
            SELECT device_id, MAX(id) AS max_id
            FROM mqtt_data
            GROUP BY device_id
        ) m ON t.id = m.max_id
        ORDER BY t.device_id ASC
    """
    try:
        return jsonify(query_db(sql))
    except pymysql.MySQLError:
        return jsonify({"error": "database error"}), 500


# 接口2：每个设备最近 limit 条（按设备、时间升序）
@app.route('/api/sensor/history')
def get_history():
    try:
        limit = int(request.args.get('limit', 30))
    except (TypeError, ValueError):
        limit = 30
    if limit < 1:
        limit = 30
    elif limit > 200:
        limit = 200

    sql = """
        SELECT id, device_id, temperature, humidity, co2, smoke, alarm, created_at
        FROM (
            SELECT id, device_id, temperature, humidity, co2, smoke, alarm, created_at,
                   ROW_NUMBER() OVER (PARTITION BY device_id ORDER BY id DESC) AS rn
            FROM mqtt_data
        ) t
        WHERE rn <= %s
        ORDER BY device_id ASC, created_at ASC, id ASC
    """
    try:
        return jsonify(query_db(sql, (limit,)))
    except pymysql.MySQLError:
        return jsonify({"error": "database error"}), 500


if __name__ == '__main__':
    app.run()
