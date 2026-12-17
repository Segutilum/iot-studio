# 前端说明（frontend/）

看板前端为纯静态页面（原生 HTML/CSS/JS + ECharts CDN），不引入 npm 或构建步骤。

- `index.html`：页面骨架
- `static/css/dashboard.css`：样式
- `static/js/dashboard.js`：轮询、卡片渲染、ECharts 折线图

## 运行与访问

- 前端由 Flask 托管：在 `flaskProject` 目录下运行 `python backend/app.py`，浏览器访问 <http://127.0.0.1:5000/>。
- 修改静态文件后刷新浏览器即可（无需重启 Flask）；缓存未生效时按 Ctrl+F5。
- 不要用 `file://` 双击打开 `index.html`，也不要用 Live Server 等其它端口访问：后端已移除 CORS，跨源请求 `/api/*` 会失败。

## 修改注意

1. **纯静态，无模板渲染**：`index.html` 不经过 Jinja，不能使用 `{{ }}`、`{% %}`、`url_for()`。
2. **路径**：资源引用使用相对路径 `static/css/...`、`static/js/...`（对应 `/static/...`）。新增 CSS/JS/图片放进 `frontend/static/` 对应子目录；新增独立 HTML 页面需要后端加路由（目前只提供 `/` 和 `/static/*`）。
3. **API 地址**：使用同源相对路径 `/api/...`，保持 `dashboard.js` 中 `API_BASE = ''`，不要硬编码 `http://127.0.0.1:5000`。
4. **接口契约**：见 `backend/README.md`。字段、时间格式、错误处理不要单方面修改；需要新字段或新接口时先和后端沟通并同步文档。
5. **DOM 契约**：`dashboard.js` 依赖以下 id/class，改名需与 JS 负责人同步：
   - id：`#status`、`#last-update`、`#device-cards`、`#temp-chart`、`#humidity-chart`
   - class/结构：`.device-card[data-device-id]`、`.metric`、`.time`、`.empty`
6. **安全**：把后端数据拼进 `innerHTML` 前先用 `escapeHtml()` 转义。
7. **ECharts**：`<script>` 必须放在 `dashboard.js` 之前；CDN 加载失败会导致整个脚本中断（卡片也不渲染）。
8. **技术约束**：保持原生 HTML/CSS/JS + ECharts，不引入前端框架、npm 或构建步骤。

## 协作

按仓库根目录 `CONTRIBUTING.md`：从最新 `main` 切 `feature/page-style` 或 `feature/js-chart` 分支，通过 PR 合并，至少 1 人 Review。
