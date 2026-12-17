# 协作与改动规范（CONTRIBUTING）

本项目为工程实训小组项目，使用 GitHub + Pull Request（PR）协作。所有成员开始开发前请先阅读本规范。

## 1. 分支规范

| 分支 | 用途 |
|---|---|
| `main` | 稳定分支，始终保持可运行；**禁止直接 push**，只通过 PR 合入 |
| `feature/<功能>` | 新功能开发，例如 `feature/backend-api`、`feature/page-style`、`feature/js-chart` |
| `fix/<问题>` | 缺陷修复，例如 `fix/db-reconnect` |
| `docs/<内容>` | 文档与规范修改，例如 `docs/collab-rules` |

- 一个分支只做一件事，合并后及时删除。
- 分支尽量短生命周期，不要长期偏离 `main`。

## 2. 开发流程

### 2.1 开工前同步 `main`

```bash
git switch main
git pull
```

### 2.2 从最新 `main` 切出功能分支

```bash
git switch -c feature/xxx
```

### 2.3 小步开发、小步提交

- 完成一个可工作的小改动就提交一次，提交信息遵循第 3 节。
- 每次提交前用 `git status` / `git diff --staged` 检查改动内容。

### 2.4 推送前同步最新 `main`

```bash
git fetch origin
git rebase origin/main
```

出现冲突时手动编辑解决，然后：

```bash
git add <冲突文件>
git rebase --continue
```

### 2.5 推送并开 PR

```bash
git push -u origin feature/xxx
```

然后在 GitHub 上该分支页面点击 **Compare & pull request**，按 PR 模板填写说明，并在右侧指定至少 1 名队友为 Reviewer。

### 2.6 评审与合并

1. Reviewer 在 **Files changed** 中审阅代码，有问题逐行评论。
2. 作者在本地修改后再次 push 到同一分支，PR 会自动更新。
3. Reviewer 确认无误后点 **Review changes → Approve**。
4. 至少 1 名队友 Approve 后，由作者（或组长）点击 **Merge pull request** 合并。
5. 合并后点击 **Delete branch** 删除远程分支；所有人在本地更新：

```bash
git switch main
git pull
git branch -d feature/xxx
```

## 3. 提交信息规范

格式：

```
<type>(<scope>): <简要说明>
```

- `type` 必填：

| type | 含义 |
|---|---|
| `feat` | 新功能 |
| `fix` | 缺陷修复 |
| `docs` | 文档修改 |
| `style` | 格式调整（不影响逻辑） |
| `refactor` | 重构（不改变外部行为） |
| `test` | 测试相关 |
| `chore` | 依赖、配置、构建等杂项 |

- `scope` 可选，建议使用模块名：`api`、`mqtt`、`web`、`db`、`docs`。
- 标题使用中文，动词开头，简洁明确（建议不超过 50 字）。
- 一个提交只做一件事。

示例：

```
feat(api): 新增按设备查询历史数据的接口
fix(mqtt): 修复重连后重复订阅的问题
docs: 补充协作与提交规范
chore(mqtt): 固定 paho-mqtt 依赖版本
```

## 4. PR 规范

- 标题格式与提交信息一致，例如 `feat(api): 新增历史数据接口`。
- 描述中说明：**改了什么、为什么改、如何验证、是否影响其他模块**。
- 单个 PR 尽量小（建议改动不超过 400 行），只做一件事。
- 涉及界面改动的 PR，建议附上截图。
- 至少 1 名队友 Review 并 Approve 后才能合并；评审意见解决前不要合并。
- 作者不要未经评审直接合并自己的 PR。

## 5. 代码与项目约定

### 5.1 禁止提交的内容

- `config.py`（含 MySQL / EMQX 密码）：每人从 `config.example.py` 复制到自己本地，**不要提交**。
- `.venv/`、`.idea/`、`__pycache__/`、`*.pyc`。
- 任何真实的密码、密钥、token、个人隐私信息；配置模板一律使用占位符。

### 5.2 依赖管理

- 新增第三方依赖时，同步更新对应模块的 `requirements.txt`，并固定版本号（例如 `Flask==3.1.3`）。
- 升级依赖需在 PR 说明中注明原因。

### 5.3 跨模块接口约定

- 数据库表结构以 `flaskProject/backend/schema.sql` 为准；修改表结构时必须同步更新该文件、`flaskProject/backend/migrations/` 下的升级脚本，并在群里通知所有人。
- MQTT 消息格式为 JSON：`{"device_id": "...", "temperature": 25.6, "humidity": 60, "co2": 600, "smoke": 0, "alarm": 0}`；字段变化需同时同步 `MQTTprj`、`flaskProject` 的表结构和接口，并更新对应文档。
- 后端接口（`GET /api/sensor/latest`、`GET /api/sensor/history`）发生变化时，同步更新 `flaskProject/backend/README.md` 并通知前端负责人。
- 接口、字段、表结构的变更必须先沟通、后改代码，不允许单方面修改。

### 5.4 编码约定

- Python 使用 4 空格缩进，变量和函数用 `snake_case`，命名清晰。
- 数据库、MQTT 等配置统一从 `config.py` 读取，**禁止在业务代码中硬编码密码或连接信息**。
- SQL 使用参数化查询（`%s`），禁止拼接用户输入。
- 前端保持原生 HTML / CSS / JS + ECharts，与现有代码风格一致。
- 不做与任务无关的格式化或重构，避免扩大 PR 的改动范围。

## 6. Reviewer 检查清单

- [ ] 改动逻辑正确，能在本地运行或验证通过
- [ ] 没有提交 `config.py`、`.venv/`、`.idea/`、`__pycache__/` 或任何敏感信息
- [ ] 提交信息与 PR 标题符合规范
- [ ] 新增依赖已写入 `requirements.txt` 并固定版本
- [ ] 对数据库表、MQTT 消息格式、接口的影响已同步给相关成员和文档
- [ ] 数据库表结构变更已同步 `schema.sql` 和 `migrations/` 下的升级脚本

## 7. 管理员设置建议

- 在仓库 **Settings → Rules / Branches** 为 `main` 开启分支保护：禁止直接 push、要求 PR 合并、要求至少 1 人 Approve。
- 将小组成员添加为仓库 Collaborator（**Settings → Collaborators**）。
