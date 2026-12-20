# 传感器实时监控看板

## 网页仿真按钮

安装更新后的依赖 `pip install -r backend/requirements.txt`，重启 Flask 后，已登录的看板可直接控制 `vd_inject` 的模拟器：

- **开启仿真**：每隔约2秒发送正常随机数据；按钮变为“停止仿真”，再次点击即可停止。
- **温度异常 / 湿度异常 / CO₂异常 / 烟雾异常**：四个独立开关，可单独开启或叠加。点击后从当前读数逐渐向异常目标变化，实际值达到阈值才报警；再次点击只撤除该异常源。点击“恢复全部”撤除所有异常源，数值逐渐回落，报警不会被强行清零。
- 网页专用测试设备编号固定为 `web-sim-001`，客户端 ID 自动生成，不覆盖真实设备。开始或切换模式后图表自动选中测试设备。已发出的消息不可撤回，切换后从下一次发送开始使用新模式。
- 模拟数据仍走 **网页控制 → vd_inject 模型 → EMQX → MQTTprj → MySQL → 看板查询**，后端仿真模块不直接写入数据库。必须先启动 EMQX、MySQL 和 `MQTTprj/mqtt_sub_mysql.py`；“已发布”只表示发送到 MQTT，不代表已入库。
- 连接、主题、阈值等沿用 `vd_inject/config.py` 和环境变量。未单独设置的 MQTT 地址、端口、主题、用户名和密码回退到 `MQTTprj/config.py`。不要把包含密码的 `config.py` 提交到仓库。发送周期可通过 `SIM_INTERVAL` 配置（网页最小1秒）；网页模式一直运行到停止或后端退出，不使用脚本的 `SIM_COUNT`。
- 调用的是仓库内固定脚本的模型与 MQTT 客户端，没有开放运行任意脚本的能力。网页模式使用独立的连续环境状态：加热时在水汽未增加的假设下相对湿度下降；高湿模拟水汽注入并有小幅冷却；高CO₂模拟人员聚集/通风不足并有轻微温湿变化；单独烟雾仅代表颗粒物，不强制升温或提高CO₂。各异常可以组合。此为教学用简化模型，不是校准后的真实环境预测；原命令行的随机异常状态机保持原样。
- `GET /api/simulation` 查询状态；`POST /api/simulation` 接受 `{"mode":"normal"}`、`{"mode":"custom","anomalies":["temperature","humidity","co2","smoke"]}`（可选其中任意子集）、`{"mode":"stop"}`；旧 `abnormal` 模式仍兼容高温+烟雾组合，均需登录，POST 同时校验 CSRF。多用户共享一个网页仿真任务，重复点击不重复创建线程。重启后端自动停止任务。当前控制状态在单个 Flask 进程内维护，请使用项目默认单进程启动方式。

验证：`python -m unittest discover -s backend/tests -p test_simulation.py -v`（在 flaskProject 目录）。

Flask + MySQL + ECharts 的传感器数据实时监控看板。

- 每设备卡片显示最新温度、湿度、CO₂、烟感和报警状态
- 温度/湿度/CO₂/烟感合并为一张趋势图，按当前设备展示，报警事件用红色三角标记
- 每 2 秒自动刷新
- 支持账号注册、登录和退出；登录后才能访问看板和传感器接口，账号保存在同一项目数据库的独立 `users` 表中，密码只保存哈希。

## 账号功能（已有项目升级）

沿用原有 `backend/config.py` 的 `DB_CONFIG`，数据库名称、连接信息和 `mqtt_data` 结构均不变。在数据库工具中选中该配置对应的数据库，只执行一次 `backend/migrations/20261217_add_users.sql`，新增 `users` 表。脚本使用 `CREATE TABLE IF NOT EXISTS`，不清空数据、不插入示例记录。应用启动和登录时不会自动建库或改表。

新环境仍按下方原流程配置和初始化，`schema.sql` 已包含账号表。已有数据库不要重跑 `schema.sql`。

访问 `/` 会先进入登录页；点击“注册账号”创建账号，注册成功后回到登录页。用户名为 3–32 位字母、数字、下划线，且以字母开头；密码为 8–128 位并包含字母和数字。登录后保留原有看板，右上角显示当前账号并提供退出按钮。

会话密钥默认保存在本地 `backend/instance/.session-secret`，已忽略，不提交 Git；也可通过环境变量 `SECRET_KEY` 提供稳定密钥。前端继续由同一个 Flask 进程托管，无新增端口或第三方依赖。

新增接口：`GET /api/session` 返回登录用户和 CSRF 令牌；`POST /api/register`、`POST /api/login` 接收 JSON 的 `username` 和 `password`；`POST /api/logout` 退出。所有账号 POST 请求携带 `/api/session` 返回的 `X-CSRF-Token`，登录成功后使用新令牌。未登录访问传感器 API 返回 JSON 和 HTTP 401，已登录时原有数据格式不变。

验证（在仓库根目录执行，不访问真实数据库）：

```powershell
python -m unittest discover -s flaskProject/backend/tests -v
```

`test_auth.py` 中的真实 MySQL 集成测试默认跳过。仅在专用测试 MySQL 环境中配置好 `backend/config.py`，并明确设置 `$env:IOT_TEST_MYSQL='1'` 才会运行；它会创建随机命名的 `iot_auth_test_*` 数据库并在测试结束后清理，需要建库权限。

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

温湿联动使用水汽压与饱和水汽压之比推导相对湿度，采用 Bolton 1980 饱和水汽压近似；参考 [MetPy 饱和水汽压公式](https://unidata.github.io/MetPy/v1.0/api/generated/metpy.calc.saturation_vapor_pressure.html) 和 [相对湿度定义](https://unidata.github.io/MetPy/latest/api/generated/metpy.calc.relative_humidity_from_dewpoint.html)。湿度、CO₂、烟雾其他关联及响应速度为教学场景假设，不代表所有真实环境。CO₂图表量程会根据读数上扩，保证越限数据可见。
