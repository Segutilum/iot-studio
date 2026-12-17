# 传感器实时监控看板

Flask + MySQL + ECharts 的传感器数据实时监控看板。

- 每设备卡片显示最新温度、湿度、CO₂、烟感和报警状态
- 温度/湿度/CO₂/烟感合并为一张趋势图，按当前设备展示，报警事件用红色三角标记
- 每 2 秒自动刷新

## 目录结构

```
flaskProject/
├── backend/                      Flask 后端
│   ├── app.py                    页面入口 + 两个数据接口
│   ├── config.py                 本机数据库配置（不入库）
│   ├── config.example.py         配置模板
│   ├── schema.sql                建库建表 + 示例数据
│   ├── migrations/               已有数据库升级脚本
│   └── requirements.txt          依赖
├── frontend/                     前端静态页面（由 Flask 托管）
│   ├── index.html                看板页面
│   └── static/
│       ├── css/dashboard.css     样式
│       └── js/dashboard.js       轮询 + ECharts 图表
└── docs/superpowers/specs/       设计文档
```

前后端代码分别放在 `backend/` 和 `frontend/`；运行时只需启动 Flask 一个进程：`/` 返回前端页面，`/static/*` 提供前端静态资源，`/api/*` 提供数据接口。

## 数据库字段

`my_db.mqtt_data` 字段：

| 字段 | 说明 |
|---|---|
| `id` | 自增主键 |
| `device_id` | 设备编号 |
| `temperature` | 温度（°C） |
| `humidity` | 湿度（%） |
| `co2` | CO₂ 浓度（ppm） |
| `smoke` | 烟感：0 正常，1 烟雾 |
| `alarm` | 报警：0 正常，1 报警 |
| `created_at` | 数据库接收时间 |

已有旧数据库时执行一次迁移脚本，为表增加新字段：

```bash
mysql -u root -p < backend/migrations/20261217_add_co2_smoke_alarm.sql
```

## 本地运行

在 `flaskProject` 目录下执行：

1. （可选）创建并激活虚拟环境
2. 安装依赖：

   ```bash
   pip install -r backend/requirements.txt
   ```

3. 配置数据库：复制 `backend/config.example.py` 为 `backend/config.py`，填入本机 MySQL 密码

   ```bash
   copy backend\config.example.py backend\config.py
   ```

4. 初始化数据库（新环境执行一次）：

   ```bash
   mysql -u root -p < backend/schema.sql
   ```

   也可以在 Navicat / DataGrip 等工具里直接运行 `schema.sql`。如果数据库已经存在，不要重新执行 `schema.sql`（会重复插入示例数据），而是执行上面的迁移脚本。

5. 启动：

   ```bash
   python backend/app.py
   ```

   浏览器访问 <http://127.0.0.1:5000/>

## 接口

| 接口 | 说明 |
|---|---|
| `GET /` | 看板页面（`frontend/index.html`） |
| `GET /static/*` | 前端静态资源（`frontend/static/`） |
| `GET /api/sensor/latest` | 每个设备最新一条数据（数组，按 `device_id` 升序） |
| `GET /api/sensor/history?limit=30` | 每个设备最近 `limit` 条（默认 30，范围 1~200），按设备、时间升序 |

两个接口每条记录的字段均为：`id`、`device_id`、`temperature`、`humidity`、`co2`、`smoke`、`alarm`、`created_at`。

## 三人协作约定

完整规范见仓库根目录 [CONTRIBUTING.md](../../CONTRIBUTING.md)，要点：

- `main` 分支保持可运行，不直接 push
- 功能分支：`feature/backend-api`、`feature/page-style`、`feature/js-chart`
- 开工前先 pull/rebase 最新 `main`；小步提交、勤合并
- 通过 Pull Request / Merge Request 合并，至少 1 名队友审阅
- 提交信息前缀：`feat:` / `fix:` / `docs:`
- `config.py` 含数据库密码，已被 `.gitignore` 忽略，**不要提交**
