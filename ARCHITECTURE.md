# 工程结构总览 (ARCHITECTURE)

> 本文件给「快速读懂整个项目」用。每次大改后请同步更新对应小节。
> 配套文件：迭代记录见 [CHANGELOG.md](CHANGELOG.md)，使用说明见 [README.md](README.md)。

---

## 1. 一句话定位

个人资产管理平台：按**平台**（富途/盈透等）+ **币种**（CNY/USD/HKD）管理多类资产（股票/基金/债券/加密/现金），
展示总资产、今日涨跌、未实现/已实现盈亏；**买入/卖出流水自动驱动持仓数量与移动加权成本**。

**技术栈**：FastAPI + SQLite(SQLModel) + akshare（后端） / React + Vite + Ant Design（前端），前后端分离。

---

## 2. 目录结构（忽略 .venv / node_modules / dist / __pycache__）

```
FinancialSystem/
├─ start.bat / start.sh / stop.bat / stop.sh   一键启停（后端:8000 + 前端:5173）
├─ dev.py                 跨平台 dev 脚手架（start / stop / setup / reset-password / list-users）
├─ README.md              使用与部署说明
├─ README.zh-CN.md        中文使用与部署说明
├─ TECHNICAL_ROADMAP.md   后续工程路线
├─ CHANGELOG.md           迭代日志
├─ ARCHITECTURE.md        本文件
├─ Dockerfile             多阶段构建（Node → Python）；前端产物由 FastAPI 同源托管
├─ fly.toml               Fly.io 部署配置 + 持久卷挂载
│
├─ backend/                       FastAPI 后端
│  ├─ main.py                     入口：初始化 DB + 挂载路由 + CORS + 托管前端静态文件（路径校验后回退 SPA）
│  ├─ config.py                   从 .env 读取配置；生产环境启动检查（SECRET_KEY / 加密密钥 / 调试开关）
│  ├─ database.py                 SQLite/PostgreSQL 引擎 / init_db（补列、重建卖出现金、解除旧提醒持仓引用）/ get_session
│  ├─ models.py                   ★核心：表模型 + API schema + 市值/涨亏/盈亏计算口径
│  ├─ decimal_utils.py            Decimal 计算辅助（to_d / d_mul / d_sub / to_float）
│  ├─ position.py                 ★交易驱动核心：replay_transactions / recompute_holding / resolve_derived_holding
│  ├─ cash_service.py             ★现金账本核心：replay_cash / recalc_cash / check_cash（按平台+币种重放现金）
│  ├─ price_provider.py           行情抓取（akshare / CoinGecko）
│  ├─ index_provider.py           指数历史日线（收益对比用，腾讯 fqkline / usfqkline，进程内缓存 1 小时）
│  ├─ fx_provider.py              汇率抓取（open.er-api.com，回退中行）
│  ├─ auth.py                     JWT token 签发/校验，get_current_user 依赖项
│  ├─ ai_client.py                统一模型调用（GPT / DeepSeek），含 BYOK 地址校验与轻量文本调用
│  ├─ portfolio_chat.py           首页全账户问答编排（会话、轮询、取消）
│  ├─ portfolio_chat_context.py   问答实时上下文：持仓聚合、行情、情景测算、交易流水事实块
│  ├─ portfolio_chat_prompt.py    问答提示词与数字硬性规则
│  ├─ research_service.py         AI 投研任务执行、结构化摘要、版本链
│  ├─ research_chat.py            报告内追问
│  ├─ import_service.py           券商 CSV / 通用导入预览、去重、提交与对账
│  ├─ automation_service.py       定时刷新、行情/汇率/快照/每日盈亏
│  ├─ manage.py                   CLI 工具（python manage.py reset-password / list-users）
│  ├─ requirements.txt            依赖（FastAPI / SQLModel / akshare / python-jose / bcrypt …）
│  ├─ data.db                     SQLite 数据库文件（运行时生成）
│  └─ routers/
│     ├─ auth.py                  /api/auth   注册 · 登录 · 当前用户 · 改密码/邮箱 · 验证 · 找回密码/安全问题
│     ├─ ai_keys.py               /api/ai-keys   用户 AI Key CRUD 与连通性测试
│     ├─ platforms.py             /api/platforms   平台 CRUD
│     ├─ holdings.py              /api/holdings    持仓 CRUD + 刷新行情 + 持仓研究摘要；derived 持仓只读保护
│     ├─ transactions.py          /api/transactions  流水 CRUD；买卖/分红自动绑定并重算 derived 持仓；含导入预览/提交
│     ├─ imports.py               /api/imports   导入会话、预览、提交、对账
│     ├─ cash.py                  /api/cash  现金账户汇总（按平台+币种）+ 现金流水
│     ├─ summary.py               /api/summary     总资产/涨跌/未实现盈亏/已实现盈亏/总收益 + 数据状态；每日快照 upsert
│     ├─ fx.py                    /api/fx          汇率查询/刷新
│     ├─ snapshots.py             /api/snapshots   净值曲线、指数收益对比、每日盈亏及逐仓位明细
│     ├─ portfolio_chat.py        /api/portfolio-chat  全账户问答会话、消息、取消、清空
│     ├─ research.py              /api/research   模板、预览、任务、报告、追问、版本、跟踪、取消
│     ├─ automation.py            /api/automation  自动刷新状态、立即执行、运行历史
│     ├─ notes.py                 /api/notes       投资心得 CRUD
│     └─ backup.py                /api/backup      整账 JSON 导出/导入（往返保真）
│
├─ backend/tests/                 Pytest 测试（32 个测试文件）
│  ├─ conftest.py                 内存 DB + 覆盖 get_session/get_current_user 夹具
│  ├─ test_position.py            replay_transactions 纯逻辑单测
│  ├─ test_cash.py                现金账本：初始化/买卖/手填金额/账户币种隔离/编辑删除重算/负余额时间线拒绝/保证金账户
│  ├─ test_research_v2.py         投研预览、追问、版本、跟踪、Worker 子进程
│  ├─ test_portfolio_chat.py      全账户问答：聚合、情景测算、交易流水回顾、检索门控
│  ├─ test_security_hardening.py  路径穿越、生产文档关闭、BYOK 地址、异常回显
│  └─ test_transactions_drive_holdings.py  通过 API 端到端验证交易驱动持仓
│
└─ frontend/                      React 前端
   ├─ vite.config.js              /api 代理到 :8000；开发服务器默认只监听 127.0.0.1
   ├─ index.html
   └─ src/
      ├─ main.jsx                 入口（挂载 Router）
      ├─ App.jsx                  布局 + 路由 + 用户菜单（隐私/深色/涨跌色/展示币种/资料/备份）
      ├─ responsive.css           手机卡片、工具栏、筛选与弹窗适配
      ├─ api/index.js             ★前端唯一 API 层（axios + JWT 拦截器，全部接口在此）
      ├─ constants.js             枚举/常量/隐私打码 fmt
      ├─ holdings.js              derived/manual 持仓展示辅助函数（复用于多个页面）
      ├─ cash.js                  ★现金账本纯函数（与 backend/cash_service.py 同语义，避免重复计费）
      ├─ dashboard.js             首页聚合纯函数（数据提醒、持仓重点、组合概况）
      ├─ research.js              投研结构化解析与来源合并
      ├─ colorScheme.jsx          红涨绿跌 / 绿涨红跌
      ├─ displaySettings.jsx      展示币种偏好（按用户持久化）
      ├─ components/
      │  ├─ PortfolioChat.jsx     首页全账户问答
      │  ├─ BenchmarkChart.jsx    收益对比（资产 vs 指数）
      │  └─ DailyPnlDrawer.jsx    每日盈亏抽屉 / 月历 / 逐仓位明细
      └─ pages/
         ├─ Login.jsx             登录 / 注册 / 找回
         ├─ Dashboard.jsx         总览：总资产、数据提醒、组合概况、持仓重点、走势、收益对比、问答、归因与配置图
         ├─ Platforms.jsx         平台列表 + 展开行（持仓、市值、占比）
         ├─ PlatformDetail.jsx    某平台下的持仓管理（新建/编辑/删除，derived 只读；含现金账户区）
         ├─ Transactions.jsx      交易流水账本（买/卖/分红/入金/出金/现金校准/导入；保存后自动同步持仓与现金）
         ├─ Research.jsx          AI 投研工作台、报告、追问、版本、跟踪
         └─ Notes.jsx             投资心得备忘
```

---

## 3. 数据模型（backend/models.py，最该先读的文件）

核心业务表：

| 表 | 作用 | 关键字段 |
|---|---|---|
| `User` | 登录账号 | id, username, email, password_hash, created_at |
| `Platform` | 资产所在平台 | id, user_id(FK), name, note, `allow_negative_cash`(保证金账户) |
| `Holding` | 一条持仓 | platform_id(FK), user_id(FK), currency, asset_type, market, symbol, name, quantity, manual_value, cost_price, cost_value, current_price, prev_close, price_updated_at; `source`(manual/derived), `status`(open/closed), `realized_pnl`, `realized_income` |
| `Transaction` | 交易流水 | user_id(FK), platform_id(FK), `holding_id`(FK→Holding，系统自动绑定), date, action(buy/sell/adjust/dividend/deposit/withdraw/cash_adjust/other), name, symbol, currency, cash_currency, fx_rate, quantity, price, fee, amount(实际净额，优先于量×价±费), note |
| `FxRate` | 汇率（pair=USDCNY）| rate, updated_at |
| `Snapshot` | 每人每天一条净值快照 | user_id(FK), day(YYYY-MM-DD), total_cny, total_usd, ts |
| `DailyPnl` | 每日累计收益检查点 | user_id+day 唯一, returns_json, basis_json, details_json, pnl_cny/pnl_usd, status, coverage_complete |
| `Note` | 投资心得 / 跟踪事项 | user_id(FK), title, content, 指标/复查日期/事件条件/研究版本 |
| `ResearchReport` | AI 研究报告 | 模板、状态、结构化摘要、`input_snapshot_json`、版本链、用量/预算 |
| `ResearchMessage` | 报告内追问 | report_id, role, content, 状态 |
| `ResearchRunEvent` | 投研真实任务事件 | report_id, 阶段、消息 |
| `PortfolioChatMessage` | 全账户问答消息 | user_id, question/answer, 状态、来源 |
| `ResearchPreference` | 研究偏好 | user_id, 语言/期限/风险等 |
| `UserAIKey` | 用户自带模型 Key（加密） | user_id, provider, encrypted_key, base_url |
| `AutomationRun` | 定时/登录刷新运行记录 | user_id(可空), status, 计数、时间 |
| `ImportSession` / `ReconSnapshot` | 导入会话与对账快照 | 平台、状态、对账明细 JSON |

**枚举**：`Currency`(CNY/USD/HKD) · `AssetType`(stock/etf/fund/bond/crypto/cash) · `Market`(A/HK/US/FUND/CRYPTO/NONE) · `HoldingSource`(manual/derived) · `HoldingStatus`(open/closed) · `TxnAction`(buy/sell/adjust/dividend/deposit/withdraw/cash_adjust/other)

**金额计算**：市值、成本、盈亏统一走 `decimal_utils` 的 `to_d` / `d_mul` / `d_sub` / `to_float`，避免浮点误差；数据库列仍是 `float`，Decimal 只用于计算过程。

**四个计算口径函数（改动需谨慎，前后端都依赖其语义）**：
- `market_value(h)`：`manual_value` 优先，否则 `quantity × current_price`，都没有记 0。
- `day_change(h, today_trades=None)`：今日涨跌额 = 昨收→现价的市值变动；当日买入的份额按成交价起算，当日卖出的份额算到成交价为止（`现市值 + 当日卖出净额 − 当日买入净额 − 昨日收盘持仓市值`）。手填金额记 0；无当日交易且缺昨收记 0。
- `cost_basis(h)`：`quantity × cost_price`；缺任一返回 None。
- `profit(h)`：`market_value − cost_basis`；成本未知返回 None。

> 抓不到价的资产（现金/债券）用 `manual_value` 手填市值，`market=NONE`。

---

## 4. 交易驱动持仓机制（backend/position.py）

**核心设计**：`source=derived` 的持仓由交易流水唯一决定，不允许直接修改数量/成本。

| 函数 | 职责 |
|---|---|
| `replay_transactions(txns)` | 纯函数：按 (date, id) 升序重放流水，返回 `PositionState`（quantity / avg_cost / realized_pnl / realized_income / realized_pnl_incomplete）；无副作用，便于单测 |
| `recompute_holding(session, holding_id)` | 带 DB 副作用：从 DB 读流水 → replay → 回写持仓（quantity/cost_price/realized_pnl/realized_income/status）|
| `resolve_derived_holding(session, user, platform_id, symbol, currency, ...)` | 按 (user, platform, symbol, currency) 查 derived 持仓；`create_if_missing=True` 时自动新建 |
| `resolve_position(session, user, txn)` | 按 (user, platform, symbol, currency) 匹配唯一持仓；同标的重复持仓报错，不猜测合并 |
| `prepare_position(session, user, txn)` | 交易入库前，命中手填持仓时保存期初 `adjust` 记录并转 `derived` |
| `opening_transaction(holding, date)` | 把手填数量/成本固化为一条 `adjust` 期初记录（无现金流）|

**持仓状态**：买入可自动建仓（`create_if_missing`）；卖出/分红只绑定已存在的 derived 持仓；清仓（quantity ≈ 0）自动置 `status=closed`，默认在持仓列表隐藏。

**持仓校准（`adjust` 流水，2026-09-24）**：`adjust` 的 `quantity` 表示校准后的**绝对数量**、`price` 为平均成本（可空），不产生现金流、不计已实现收益。手填持仓（`source=manual`）首次买卖时，`prepare_position` 自动先写入一条交易前的期初 `adjust` 记录并把该持仓转为 `derived`，从而支持「无买入流水也能卖出」。校准当天重放重设数量与成本基准，不把差额当作收益；成本未知（`price=None`）的卖出置 `realized_pnl_incomplete=True`，补齐原校准成本后重算。同一平台、代码、币种存在多个持仓时拒绝操作，要求先整理重复持仓。

**绑定时机**：每次创建/修改/删除交易时，`_sync_txn_holding()` 自动判断新旧 holding_id、触发受影响持仓的重算。

### 现金账本（backend/cash_service.py，与持仓重放并行）

**核心设计**：现金按 **(user, platform, currency)** 从现金流水重放余额，与持仓重放共用同一条流水、同一 DB 事务、幂等重算。

| 动作 | 现金流语义 |
|---|---|
| `cash_adjust` | 现金校准/初始化：`amount` 为该时点**绝对余额**，覆盖此前流水并建立基线 |
| `deposit` / `withdraw` | +amount / −amount（amount 缺失回退 quantity） |
| `dividend` | +amount（实际到账） |
| `buy` / `sell` | −(量×价+费) / +(量×价−费)；手填 `amount` 时按实际净额（不重复计费） |
| `adjust` / `other` | 无现金流 |

**锚定规则**：首笔卖出或显式现金记录（cash_adjust/deposit/withdraw/dividend）开始现金追踪。卖出无需先初始化，净额自动入账；开始追踪之前的历史买入不扣现金，避免推测缺失的历史入金。只有历史买入、尚无现金事件的账户 `balance=None`，已有闲置现金可按实际余额校准。

**校验**：`check_cash` 把候选交易并入现有流水按时间线重放，拒绝不允许的负余额。普通账户拒绝买入和出金新增或扩大负余额；保证金账户（`platform.allow_negative_cash`）放宽买入，出金仍严格。旧数据重建后已有的缺口按 `(id,date)` 与修改前余额比较，允许保持或由正现金流缩小；修改前流水必须在 ORM 对象更新前复制。回填、编辑、移动账户和删除均校验，不截断负余额。

**回写**：`recalc_cash` 重算后回写 `asset_type=cash` 的 derived 持仓（`manual_value=余额`，未初始化置 None），供总览「现金」占比与总资产合计使用；现金变动不进入每日盈亏。

**历史兼容**：启动和备份恢复调用 `rebuild_sale_cash` 重建卖出现金投影，不新增交易，不重复入账。后续现金校准仍覆盖此前余额。提现/出金是资金实际离开账户，与卖出变现分开记录。

### 手机展示与交易行情刷新

`App.jsx` 在小于 768 像素的屏幕使用左上角导航抽屉，不再显示底部导航；`responsive.css` 处理安全区域、触屏尺寸和窄屏布局。账户详情显示持仓/现金卡片，交易页显示每页 20 条的卡片和折叠筛选，桌面保留表格。总览、账户列表和详情共享并持久化 `DisplaySettingsContext` 的 CNY/USD 展示偏好。

总览首屏顺序为「总资产 → 数据提醒 → 组合概况 → 持仓重点」；手机端额外显示 44px 快捷操作，并把「今日归因 / 数据状态」和「自动刷新」折叠。聚合逻辑在 `frontend/src/dashboard.js`，复用 `/api/summary` 与 `/api/holdings`，不新增后端接口。

前端 API 的 `withTransactionRefresh` 先完成交易新增、修改、删除或导入，再调用行情刷新，完成后页面重新读取数据。行情请求失败或部分标的未找到时广播 `quotes:refresh-failed`，提示保留上次价格，返回已保存的交易结果，避免重复录入。

### 提醒功能移除

提醒页面、接口、模型、配置和自动评估服务已移除。定时刷新仍更新行情、汇率、资产快照与每日盈亏。旧数据库的提醒表不删除历史文本，启动仅把旧记录的 `holding_id` 置空，避免旧外键阻止删除持仓或恢复备份；新数据库不再创建提醒表。

---

## 5. API 一览（前缀均为 /api；开发环境文档 http://localhost:8000/docs，生产环境关闭）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | /api/health | 健康检查 |
| POST | /api/auth/register | 注册 |
| POST | /api/auth/login | 登录，返回 JWT token |
| GET | /api/auth/me | 当前登录用户信息 |
| POST | /api/auth/change-password | 改密码（校验原密码）|
| POST | /api/auth/change-email | 改邮箱（需重新验证）|
| POST | /api/auth/set-security-question | 设置安全问题 |
| POST | /api/auth/resend-verification | 重发验证邮件 |
| POST | /api/auth/verify-email | 邮箱验证 |
| GET | /api/auth/security-questions | 可选安全问题列表 |
| POST | /api/auth/recovery-question | 找回密码时取安全问题 |
| POST | /api/auth/reset-password-by-security-question | 安全问题重置密码 |
| POST | /api/auth/forgot-password | 发送重置邮件 |
| POST | /api/auth/reset-password | 用 token 重置密码 |
| GET/POST | /api/ai-keys | 列出 / 新建用户 AI Key |
| PUT/DELETE | /api/ai-keys/{id} | 改 / 删用户 AI Key |
| POST | /api/ai-keys/test | 测试 Key 连通性 |
| GET/POST | /api/platforms | 列出 / 新建平台 |
| PUT/DELETE | /api/platforms/{id} | 改 / 删平台 |
| GET | /api/holdings | 列出（`platform_id` / `currency` / `include_closed` 过滤）|
| POST | /api/holdings | 新建持仓（manual 专用；derived 持仓由交易自动建）|
| PUT | /api/holdings/{id} | 改持仓（derived 持仓禁止改 quantity/cost_price/symbol/currency/platform_id）|
| DELETE | /api/holdings/{id} | 删持仓（derived 持仓需先删流水）|
| GET | /api/holdings/{id}/research-brief | 持仓关联的研究摘要 |
| POST | /api/holdings/refresh-prices | ★刷新全部行情，写回价格并存 Snapshot |
| GET | /api/transactions | 列出（`platform_id` 过滤，按日期倒序）|
| POST | /api/transactions | 新建流水/校准；buy 自动建/绑 derived 持仓，adjust 重设绝对数量与平均成本，均触发重算 |
| PUT | /api/transactions/{id} | 改流水；旧/新 derived 持仓均重算 |
| DELETE | /api/transactions/{id} | 删流水；相关 derived 持仓重算 |
| POST | /api/transactions/import/preview | 旧版 CSV 导入预览 |
| POST | /api/transactions/import/commit | 旧版 CSV 导入提交 |
| POST | /api/imports/preview | 券商/通用导入预览（valid/warning/error/duplicate）|
| POST | /api/imports/{id}/commit | 提交导入会话 |
| GET | /api/imports/{id}/reconciliation | 导入后对账 |
| GET | /api/imports | 导入会话列表 |
| GET | /api/imports/{id} | 导入详情 |
| GET | /api/cash | 现金账户汇总（按平台+币种，含 initialized / balance / 基准日） |
| GET | /api/cash/ledger?platform_id=&currency= | 某平台+币种现金流水（逐笔 flow 与运行余额） |
| GET | /api/fx/rate | 当前汇率 |
| POST | /api/fx/refresh | 刷新汇率 |
| GET | /api/summary?currency= | 总资产/今日涨跌/未实现盈亏/已实现盈亏/总收益；触发每日快照 upsert |
| GET | /api/summary/data-status | 行情/汇率等数据新鲜度汇总 |
| GET | /api/snapshots | 历史净值快照（绘曲线用，支持 `range`）|
| GET | /api/snapshots/benchmarks | 资产 vs 指数区间收益对比 |
| GET | /api/snapshots/daily-pnl | 每日盈亏记录 |
| GET | /api/snapshots/daily-pnl/{day} | 某日逐仓位明细 |
| GET/POST | /api/portfolio-chat/messages | 问答历史 / 发起提问 |
| GET | /api/portfolio-chat/status | 问答状态 |
| POST | /api/portfolio-chat/messages/{id}/cancel | 停止回答 |
| DELETE | /api/portfolio-chat/messages | 清空问答历史 |
| GET | /api/research/templates | 研究模板 |
| POST | /api/research/preview | 输入预览，不调用模型 |
| GET/PUT | /api/research/preferences | 研究偏好 |
| POST | /api/research/runs | 新建研究任务 |
| POST | /api/research/runs/{id}/refresh | 刷新任务状态 |
| POST/PUT/GET/DELETE | /api/research/reports… | 报告 CRUD、更新、版本、追问、跟踪、取消 |
| GET | /api/research/portfolio-summary | 最新成功组合报告摘要 |
| GET | /api/automation/status | 自动刷新状态 |
| POST | /api/automation/run-now | 立即执行刷新 |
| GET | /api/automation/runs | 刷新运行历史 |
| GET/POST | /api/notes | 列出 / 新建心得 |
| PUT/DELETE | /api/notes/{id} | 改 / 删心得 |
| GET | /api/backup | 导出整账 JSON |
| POST | /api/backup/import | 导入（覆盖式，清空再重建）|

### 接口变更（全账户 AI 分析 / 走势时间范围）

- `GET /api/snapshots` 新增可选 `range`（max/1y/6m/3m/1m/1w），旧 `days` 保留；两者同传时 `range` 优先。
- `GET /api/research/portfolio-summary` 返回最新成功组合报告的派生摘要（结论/风险/行动）。
- `POST /api/research/runs` 新增可选 `display_currency`，用于 portfolio-review 的展示币种。

---

## 6. 关键数据流

1. **手填资产**：`PlatformDetail.jsx` → `POST /api/holdings` → 落 `Holding`(source=manual)。
2. **买入驱动建仓**：`Transactions.jsx` → `POST /api/transactions`(action=buy) → `_sync_txn_holding` → `resolve_derived_holding(create_if_missing=True)` 建/找 derived 持仓 → `recompute_holding` 重算数量与成本。
3. **卖出结转盈亏**：同上，sell → replay 计算已实现盈亏，回写 `realized_pnl`，数量归零时置 `status=closed`。
4. **持仓校准 / 无买入卖出**：手填持仓直接记卖出或「持仓校准」→ `prepare_position` 写期初 `adjust` 记录并转 `derived` → `replay_transactions` 按 (date,id) 重放，扣减数量、重设成本基准；成本未知卖出标 `realized_pnl_incomplete`。
5. **刷新行情**：交易写入完成后自动刷新，或 Dashboard 点更新按钮 → `POST /api/holdings/refresh-prices` → `price_provider` 抓价 → 写回 `current_price`/`prev_close`；行情失败不撤销已保存交易。
6. **看总览**：`GET /api/summary?currency=CNY|USD` → 后端用 `market_value`/`day_change`/`cost_basis` 累加 + 已实现盈亏 + `FxRate` 换算 → 顺带 upsert 每日快照。
7. **币种切换**：总览用 `currency` 参数重拉 summary；账户页按保存的汇率用 `convertAmount` 折算，共享并记住展示偏好。
8. **现金记账**：入金/出金/分红/现金校准/买卖 → `check_cash` 时间线校验 → `recalc_cash` 按 (平台+币种) 重放并回写 cash holding；首笔卖出自动计入现金，提现单独扣减。
9. **导入**：`Transactions.jsx` → `POST /api/imports/preview` 解析券商文件并按现有流水判重 → 用户确认 → `POST /api/imports/{id}/commit` 写入交易并触发持仓/现金重算 → `GET /api/imports/{id}/reconciliation` 对比券商持仓与系统回放结果。

---

## 7. 改动指南（给后续迭代的「最小修改路径」提示）

- **加一种资产类型/市场** → 改 `models.py` 枚举 + `price_provider.py` 抓价分支 + 前端 `constants.js` 文案。
- **改市值/涨亏算法** → 只动 `models.py` 的 `market_value`/`day_change`，前后端都复用，勿在别处重算。
- **改持仓派生逻辑** → 只动 `position.py` 的 `replay_transactions`（注意 `adjust` 校准流水的回放顺序、绝对数量语义与成本缺失标志 `realized_pnl_incomplete`），测试在 `tests/test_position.py` 与 `tests/test_holding_calibration.py`。
- **改现金口径** → 只动 `cash_service.py` 的 `cash_flow` / `replay_cash` / 锚定规则，前端镜像在 `frontend/src/cash.js`，测试在 `tests/test_cash.py`。
- **改金额精度** → 统一用 `decimal_utils.py` 的 `to_d` / `d_mul` / `d_sub` / `to_float`，不要在计算里直接做浮点乘除。
- **改问答事实块** → `portfolio_chat_context.py` 负责聚合与格式化，`portfolio_chat_prompt.py` 只放提示词和规则；数字必须由后端算好，测试在 `tests/test_portfolio_chat.py`。
- **加接口** → 在对应 `routers/*.py` 加路由，并在前端 `api/index.js` 同步加函数。
- **改数据库结构** → 改 `models.py` 后在 `database.py` 的 `init_db` 里加 `addColumn`（SQLite 不支持自动迁移）；开发期也可删 `backend/data.db` 重建。
- **上云**：SQLite→PostgreSQL 改 `DATABASE_URL` 环境变量；APScheduler 定时刷新；券商 API 直连（见 README Roadmap）。

---

## 8. 启动备忘

- 一键：`python dev.py start`（或双击 `start.bat`/`start.sh`）。停止：`dev.py stop`。
- 后端单独：`backend/` 下 `.\.venv\Scripts\python.exe -m uvicorn main:app --reload`
- 前端单独：`frontend/` 下 `npm run dev`
- 前端验证：`frontend/` 下 `npm test`、`npm run build`；接口测试在 `frontend/tests/transaction-refresh.test.js`。
- 测试：`backend/` 下 `.\.venv\Scripts\pytest tests/ -v`
- Windows 注意：用 PowerShell 直接调 `.\.venv\Scripts\python.exe`，勿在 Git Bash 跑 Store 版 Python。


## 每日盈亏与登录刷新（2026-09-12）

`dailypnl` 独立保存每日累计收益基准和原币种日差额，不从资产总额差推断盈亏。
`GET /api/snapshots/daily-pnl` 返回当前用户的日盈亏；`POST /api/automation/run-now?reason=login` 记录登录自动刷新。
全量定时任务同时保存资产快照和日盈亏，Fly 配置保留一个常驻实例。启动自动创建新表并给旧 `automationrun` 补充 `user_id`。
备份 v2 增加日盈亏与资产快照，兼容旧格式；恢复后重建日收益基准。

组合摘要的 `as_of` 来自保存的输入数据时点，`latest_task` 独立于旧成功报告。新报告采用固定八节排版契约。
使用方法、计算限制、发布配置及验收说明见 [每日盈亏与组合分析](docs/daily-pnl-and-portfolio-analysis.md)。

---

## 9. AI 投研 v2（2026-10）

投研页从“模板列表”升级为任务入口，并保留全部 AI Berkshire 模板：

- 四个默认任务：研究公司、分析财报、检查持仓、复查投资逻辑。
- 提交前输入预览：`POST /api/research/preview`，不调用模型、不写数据库。
- 报告结构化摘要与正文同一次生成；解析失败保留 Markdown 并降级。
- 报告内追问：`researchmessage` 独立存储，不覆盖原报告。
- 研究更新：`parent_report_id` + `version` 保留版本链。
- 跟踪事项：复用 `Note`，新增指标、复查日期、事件条件、研究版本，先预览再选择保存。
- 多 Agent：只在 `investment-team` 模板中，固定 TradingAgents 提交
  `e8f5503e9b86d5c2710b0c76b1f686703968c9df`，独立 Worker 子进程执行，
  默认关闭 social，多空/风险各 1 轮，无资产写接口。
- 进度来自 `researchrunevent` 真实事件；用量按 Provider 原始 usage 汇总；
  费用未知时不估算；支持调用/输出/时间/费用预算与取消。
- 数据库启动迁移新增报告版本/结构化/用量/预算字段，以及追问、事件、偏好表。

详细配置、迁移、API、回滚和验证边界见
[docs/ai-research-and-tradingagents.md](docs/ai-research-and-tradingagents.md)。

---

## 10. 安全默认值（2026-12）

- **路径校验**：SPA 兜底路由只返回 `frontend/dist` 内的真实文件，越界路径一律 404。
- **生产开关**：`ENV=production` 时关闭 `/docs`、`/redoc`、`/openapi.json`；`EXPOSE_DEV_EMAIL_LINKS` 必须为 `false`，否则启动失败。
- **BYOK 限制**：用户自定义 `base_url` 只允许公网 https 主机，阻断 SSRF。
- **错误回显**：接口不返回内部异常详情。
- **配置检查**：生产环境缺少 `SECRET_KEY`、`APP_ENCRYPTION_KEY` 等关键项时启动即失败，不再静默使用开发默认值。
- **开发服务器**：Vite 默认只监听 `127.0.0.1`；局域网/手机调试需显式设置 `VITE_DEV_HOST=0.0.0.0`。
