# 传感器实时监控看板设计文档

- 日期：2026-12-16
- 状态：已确认（待实施）
- 适用项目：flaskProject（Flask + MySQL，3 人小组协作）

## 1. 背景与现状

当前项目是一个单文件 Flask 后端：

- `app.py` 用 PyMySQL 连接本机 MySQL（`my_db` 库，表 `mqtt_data`）：
  - `GET /api/sensor/latest`：返回全表最新一条（`LIMIT 1`）
  - `GET /api/sensor/history`：返回全表最近 20 条
  - `GET /`：返回 `'Hello World!'`
- `mqtt_data` 表结构（MySQL 8.0.23）：

  | 字段 | 类型 | 说明 |
  |---|---|---|
  | `id` | bigint, PK, auto_increment | 主键 |
  | `device_id` | varchar(64), NOT NULL | 设备编号 |
  | `temperature` | decimal(6,2) | 温度 |
  | `humidity` | decimal(6,2) | 湿度 |
  | `created_at` | datetime, DEFAULT CURRENT_TIMESTAMP | 采集时间 |

- `templates/`、`static/` 为空，尚无前端页面。
- 项目尚未初始化 git 仓库。

## 2. 目标与范围

**目标**：为 3 人小组做一个实时监控看板：在同一页面展示多个设备的最新温湿度（卡片）和每设备各一条折线（ECharts 折线图），约每 2 秒自动刷新；同时建立可直接用于 3 人 Git 协作的仓库基础。

**技术约束**：不用前端框架、不需要 Node/npm、不新增 Python 依赖；页面由 Flask 模板渲染，原生 JS + ECharts（CDN 引入）。

**不在本期范围**：登录/权限、设备增删改查、数据导出、WebSocket/SSE 推送、历史时间范围选择、部署上线、测试框架引入。

## 3. 文件结构

| 文件 | 变更 | 职责 |
|---|---|---|
| `app.py` | 修改 | 保持单文件；`query_db(sql, params)` 统一开关连接并做数据格式转换；`/` 渲染 `dashboard.html`；改造两个接口为多设备语义 |
| `config.py` | 新增（本地，被 git 忽略） | 数据库连接配置（host/port/user/password/database） |
| `config.example.py` | 新增 | 配置模板，组员复制为 `config.py` 填写自己的密码 |
| `requirements.txt` | 新增 | `Flask==3.1.3`、`PyMySQL==1.2.4` |
| `schema.sql` | 新增 | 建库建表脚本 + 示例数据（含 `dev1`、`dev2`），便于组员初始化本地库 |
| `templates/dashboard.html` | 新增 | 页面骨架，CDN 引入 ECharts |
| `static/css/dashboard.css` | 新增 | 布局与卡片样式（简洁风格） |
| `static/js/dashboard.js` | 新增 | 轮询、卡片渲染、ECharts 折线图 |
| `.gitignore` | 新增 | 忽略 `.venv/`、`__pycache__/`、`.idea/`、`*.pyc`、`config.py` |
| `README.md` | 新增 | 启动步骤、组员环境配置、分支/PR 协作约定、接口说明 |
| `docs/superpowers/specs/2026-12-16-sensor-dashboard-design.md` | 新增 | 本设计文档（协作契约） |

`app.py` 通过 `from config import DB_CONFIG` 读取连接参数；`config.py` 不入库，`config.example.py` 入库。配置结构：

```python
# config.example.py（复制为 config.py 后填入自己的密码）
DB_CONFIG = {
    "host": "127.0.0.1",
    "port": 3306,
    "user": "root",
    "password": "your_password",
    "database": "my_db",
    "charset": "utf8mb4",
}
```

## 4. 接口契约

两个接口直接改造（当前无其他调用方）。返回体统一为 JSON 数组；数值字段为 JSON 数字，时间为 `"YYYY-MM-DD HH:MM:SS"` 字符串。

### 4.1 `GET /api/sensor/latest`

返回**每个设备最新一条**，按 `device_id` 升序。

```json
[
  {
    "id": 7,
    "device_id": "dev1",
    "temperature": 25.5,
    "humidity": 59.0,
    "created_at": "2026-12-16 15:15:06"
  }
]
```

SQL：

```sql
SELECT t.id, t.device_id, t.temperature, t.humidity, t.created_at
FROM mqtt_data t
JOIN (
  SELECT device_id, MAX(id) AS max_id
  FROM mqtt_data
  GROUP BY device_id
) m ON t.id = m.max_id
ORDER BY t.device_id ASC
```

### 4.2 `GET /api/sensor/history?limit=30`

返回**每个设备最近 `limit` 条**，按 `device_id` 升序、时间升序（前端可直接画图）。

- `limit` 默认 30；无法转为整数或 `< 1` 时回退为 30；`> 200` 时截断为 200。
- SQL（MySQL 8 窗口函数）：

```sql
SELECT id, device_id, temperature, humidity, created_at
FROM (
  SELECT id, device_id, temperature, humidity, created_at,
         ROW_NUMBER() OVER (PARTITION BY device_id ORDER BY id DESC) AS rn
  FROM mqtt_data
) t
WHERE rn <= %s
ORDER BY device_id ASC, created_at ASC, id ASC
```

### 4.3 数据格式转换

`query_db(sql, params=None)` 返回 dict 列表，并统一转换：

- `Decimal` → `float`（Flask 默认会把 Decimal 序列化成字符串）
- `datetime` → `"YYYY-MM-DD HH:MM:SS"` 字符串（Flask 默认输出 RFC 822 格式）

## 5. 页面设计

**布局**

- 顶部栏：标题、连接状态 `#status`（「正常」/「刷新失败，重试中…」）、最后成功刷新时间 `#last-update`
- 设备卡片区 `#device-cards`：每个设备一张 `.device-card[data-device-id]` 卡片，显示 `device_id`、温度（°C）、湿度（%）、该条数据时间；无数据时显示「暂无数据」
- 图表区：两张 ECharts 折线图，宽屏左右并排，窄屏（约 < 900px）上下排列
  - `#temp-chart`：温度趋势（Y 轴单位 °C）
  - `#humidity-chart`：湿度趋势（Y 轴单位 %）
  - 每张图内每个设备一条折线，图例显示 `device_id`，tooltip 按轴触发并显示时间与数值
  - 分两张图的原因：温湿度量纲不同，共轴会失真、双 Y 轴易误读

**DOM 契约**（前端两人并行开发的依据）：`#status`、`#last-update`、`#device-cards`、`#temp-chart`、`#humidity-chart`。

**ECharts 引入**：`https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js`（若网络受限可替换为 bootcdn 等镜像，版本不变）。

## 6. 数据流与刷新逻辑（`dashboard.js`）

- 顶部常量：`POLL_INTERVAL = 2000`、`HISTORY_LIMIT = 30`。
- 页面加载：初始化两张 ECharts（含 `window.resize` 时 `chart.resize()`）→ 立即发起一次刷新。
- 每次刷新用 `Promise.all` 同时请求 `/api/sensor/latest` 和 `/api/sensor/history?limit=30`。
- 轮询方式：每次刷新请求**完成后**再 `setTimeout(refresh, POLL_INTERVAL)` 发下一次，避免请求慢时任务堆积。
- 渲染：
  - 卡片与设备列表以 latest 的返回为准；设备增减时卡片自动增减
  - history 按 `device_id` 分组，每组生成一条 series
  - 时间轴用 ECharts `type: 'time'`：把 `"YYYY-MM-DD HH:MM:SS"` 转成毫秒时间戳（`new Date(s.replace(' ', 'T')).getTime()`）作为 `[x, y]` 的 x 值
  - 每次刷新构造完整 option，用 `chart.setOption(option, true)` 整体替换（旧设备曲线会被正确移除）
- 刷新成功：`#status` 显示「正常」，`#last-update` 更新为本次成功刷新时间（如 `HH:MM:SS`）。

## 7. 错误处理

**后端**

- `query_db` 用 try/finally 确保 cursor 先关、连接后关（修正现有 `conn.close()` 在 `cur.close()` 之前的写法）。
- 数据库异常：接口捕获 `pymysql.MySQLError`，返回 HTTP 500 + `{"error": "database error"}`。
- 空表：两个接口返回 `[]`。
- `limit` 校验规则见 4.2。

**前端**

- fetch 返回非 2xx 或网络异常：`#status` 显示「刷新失败，重试中…」，保留上一次成功渲染的卡片与图表，下一次轮询自动重试。
- 刷新恢复后状态自动回到「正常」。
- latest 返回空数组：卡片区显示「暂无数据」，图表为空白，状态仍为「正常」。

## 8. Git 协作方案

**初始化（实施第一步）**

1. `git init`（默认分支 `main`）
2. 写入 `.gitignore`：`.venv/`、`__pycache__/`、`.idea/`、`*.pyc`、`config.py`
3. 将 `app.py` 中的数据库配置迁到本地 `config.py`（填入现有真实密码，被忽略），提交 `config.example.py`
4. 新增 `schema.sql`、`requirements.txt`、`README.md`
5. 首次提交：现有代码 + 上述文件 + 设计文档

**组员上手步骤（写入 README）**：clone 仓库 → 建/激活虚拟环境 → `pip install -r requirements.txt` → 复制 `config.example.py` 为 `config.py` 并填自己的数据库密码 → 执行 `schema.sql` → `python app.py`。

**分支模型**

- `main` 始终可运行，不直接 push
- 每人一个功能分支：`feature/backend-api`、`feature/page-style`、`feature/js-chart`
- 开工前先 pull/rebase 最新 `main`；小步提交、勤合并
- 通过 Pull Request / Merge Request 合并，至少 1 名队友审阅
- 提交信息约定：`feat:` / `fix:` / `docs:` 前缀（轻量约定）

**分工（按文件拆分，减少冲突）**

| 成员 | 负责文件 | 任务 |
|---|---|---|
| A | `app.py`、`schema.sql` | 多设备 latest/history 接口、数据格式转换、limit 校验、错误处理 |
| B | `templates/dashboard.html`、`static/css/dashboard.css` | 页面骨架、卡片与图表容器（按 DOM 契约，可用假数据） |
| C | `static/js/dashboard.js` | 轮询、卡片渲染、ECharts 折线图 |

B、C 可依据第 4、5 节契约在不等待 A 的情况下并行开发（用假数据或直接读契约）。

## 9. 验证方式

不引入测试框架，采用手工 + 命令行验证：

**后端**

- 启动 `python app.py`，curl 两个接口，确认：
  - 返回 JSON 数组，字段齐全
  - `temperature`/`humidity` 为数字（非字符串），`created_at` 为 `"YYYY-MM-DD HH:MM:SS"`
  - `limit` 不传 → 默认 30；`limit=abc` → 30；`limit=999` → 截断至 200；`limit=0` → 30
- 临时插入一条 `dev2` 数据，确认 latest 返回两个设备、history 按设备分组且每人最新 N 条；验证后清理

**前端**

- 浏览器打开 `http://127.0.0.1:5000/`：卡片显示、每设备一条折线、约 2 秒刷新、新数据自动出现在曲线末尾
- 停掉 MySQL：页面显示「刷新失败，重试中…」且保留旧数据；恢复 MySQL 后自动恢复正常
- 窄窗口下图表上下排列

**协作**

- 每人 PR 前本地自测；合并到 `main` 后复验一次
