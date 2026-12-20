# 前端说明（frontend/）

看板前端为纯静态页面（原生 HTML/CSS/JS + ECharts CDN），不引入 npm 或构建步骤。

- `index.html`：页面骨架
- `static/css/dashboard.css`：样式
- `static/js/dashboard.js`：轮询、卡片渲染、设备筛选、ECharts 折线图
- `login.html`、`register.html`：登录和注册页面
- `static/js/api.js`、`static/js/auth.js`：同源会话、CSRF、注册登录与退出
- `static/css/auth.css`：独立的账号页面样式，复用看板配色

## 页面功能

- “开启仿真”持续发送正常随机数据，再次点击停止；温度、湿度、CO₂、烟雾四个异常按钮可单独开关或叠加，“恢复全部”撤除所有异常并逐步恢复。升温会联动相对湿度，单独烟雾不会强制升温；报警由实际读数决定。图表自动选中 `web-sim-001`。状态显示连接、发布条数或错误。使用前需启动 EMQX、MySQL、MQTTprj 入库程序并重启更新后的 Flask，见后端说明。
- 异常按钮选中后使用深红底、白字，各按钮状态相互独立，可同时选中；再次点击只取消该项，其他项保持开启。

- 未登录访问看板时进入 `/login.html`；注册账号后登录，顶部显示当前账号，可点击“退出登录”。登录状态失效时回到登录页。账号保存在后端配置对应的 MySQL `users` 表中，部署步骤见后端说明。

- 顶部根据全部设备最新记录显示“监测正常”或红色“环境告警（N台）”，与设备筛选无关；未收到数据或状态缺失时分别显示“暂无数据”“状态未知”，接口失败显示“连接异常”，鼠标悬停可查看说明。每2秒刷新，显示最后更新时间；
- 数据概览展示接入设备数、平均温度、平均湿度和当前历史数据点数量；
- 每台设备一张最新数据卡片，展示温度、湿度、CO₂、烟感、报警状态，并可点击卡片切换图表设备；
- 温度、湿度、CO₂、烟感合并为一张 ECharts 折线图，报警事件用红色三角标记；图表只显示当前筛选设备，概览和卡片仍汇总全部设备；
- 图表支持鼠标滚轮、底部滑块缩放和重置缩放；自动刷新时保留当前缩放范围；
- CO₂ 纵轴最低为0–1000 ppm，读数越限时自动扩大量程，避免异常数据超出图表；
- 横轴使用分类轴，按数据点等距排列，长时间无数据不会拉长空白时间段；实际时间显示在刻度与 tooltip 中；
- ECharts CDN 加载失败时图表区显示提示，卡片和图表设备筛选仍可正常使用。

## 运行与访问

- 前端由 Flask 托管：在 `flaskProject` 目录下运行 `python backend/app.py`，浏览器访问 <http://127.0.0.1:5000/>。
- 修改静态文件后刷新浏览器即可（无需重启 Flask）；缓存未生效时按 Ctrl+F5。
- 不要用 `file://` 双击打开 `index.html`，也不要用 Live Server 等其它端口访问：后端已移除 CORS，跨源请求 `/api/*` 会失败。

## 修改注意

1. **纯静态，无模板渲染**：`index.html` 不经过 Jinja，不能使用 `{{ }}`、`{% %}`、`url_for()`。
2. **路径**：资源引用使用 `static/css/...`、`static/js/...`（对应 `/static/...`）。新增 CSS/JS/图片放进 `frontend/static/` 对应子目录；独立 HTML 页面由后端提供路由，目前包含 `/`、`/login.html`、`/register.html` 和兼容入口 `/index.html`。
3. **API 地址**：使用同源相对路径 `/api/...`，保持 `dashboard.js` 中 `API_BASE = ''`，不要硬编码 `http://127.0.0.1:5000`。
4. **接口契约**：见 `backend/README.md`。字段、时间格式、错误处理不要单方面修改；需要新字段或新接口时先和后端沟通并同步文档。
5. **DOM 契约**：`dashboard.js` 依赖以下 id/class，改名需与 JS 负责人同步：
   - id：`#status`、`#last-update`、`#device-cards`、`#history-chart`、`#chart-device-label`、`#device-filter`、`#refresh-button`、`#reset-zoom`、`#stat-device-count`、`#stat-avg-temp`、`#stat-avg-humidity`、`#stat-history-count`
   - class/结构：`.device-card[data-device-id]`、`.metric`、`.time`、`.empty`、`.device-card.active`、`.device-card.alert`
6. **安全**：把后端数据拼进 `innerHTML` 前先用 `escapeHtml()` 转义。
7. **ECharts**：`<script>` 必须放在 `dashboard.js` 之前；ECharts CDN 加载失败时页面会在图表区提示，卡片和筛选仍正常渲染。
8. **技术约束**：保持原生 HTML/CSS/JS + ECharts，不引入前端框架、npm 或构建步骤。
9. **数据字段**：当前页面使用 `device_id`、`temperature`、`humidity`、`co2`、`smoke`、`alarm`、`created_at`；接口路径仍为 `/api/sensor/latest` 和 `/api/sensor/history`。再增加指标时，必须先与后端、MQTT 负责人对齐表结构、消息格式和接口，并同步更新文档。

## 协作

按仓库根目录 `CONTRIBUTING.md`：从最新 `main` 切 `feature/page-style` 或 `feature/js-chart` 分支，通过 PR 合并，至少 1 人 Review。
