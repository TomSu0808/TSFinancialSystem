# 更新日志 (CHANGELOG)

> 记录每次迭代的改动。**最新的写在最上面。**
> 每条改动请按下面模板填写，方便日后回溯「为什么这么改」。

## 填写模板（复制下面这块）

```
## [版本/日期] - YYYY-MM-DD
### 类型：✨新增 / 🐛修复 / ♻️重构 / ⚡优化 / 📝文档 / 💥破坏性变更
- **改了什么**：一句话说明
- **为什么**：动机 / 解决的问题
- **影响范围**：涉及的文件或模块（如 backend/routers/holdings.py、前端 Dashboard）
- **注意事项**：是否需要重启、是否影响数据库结构、是否需要重装依赖
```

---

<!-- 在下面这条横线下方追加新记录，保持最新在最上 -->

## [发布] - 2026-12-26 组合报告摘要口径一致性上线

### 类型：🚀发布

- **改了什么**：将提交 `c0a5e14` 部署到 Fly.io `tsfinancialsystem`（机器 `683e091cd24098`，版本 44）。
- **为什么**：让线上组合报告 prompt 的摘要要求与「先结论、少废话」契约一致。
- **影响范围**：`backend/research_prompt_builder.py`、`docs/portfolio-report-prompt.md`。
- **注意事项**：
  - 无数据库迁移、无新增依赖。
  - 验证通过：`flyctl status` 版本 44 且机器 started；`/api/health` 返回 `{"status":"ok"}`；容器内 `grep` 确认 `research_prompt_builder.py` 含「一句话组合判断」。
  - 同时清理了本机忽略目录：旧 `.venv-mac-py39`（1.5GB）、`.playwright-mcp`（122MB）、`.pytest_cache`、`__pycache__`；`backend/data.db.bak-20261101-111841` 保留未删。

## [未发布] - 2026-12-26 组合报告摘要口径与文档一致

### 类型：📝文档

- **改了什么**：组合报告 prompt 的「结论摘要」从「恰好 3 条要点」改为与「先结论、少废话」契约一致的一句话判断 + 最多两条依据；`docs/portfolio-report-prompt.md` 同步更新并注明以 `backend/research_prompt_builder.py` 为准。
- **为什么**：上一版新增的「先结论」契约与组合报告原有「3 条要点」要求互相矛盾。
- **影响范围**：`backend/research_prompt_builder.py`、`docs/portfolio-report-prompt.md`。
- **注意事项**：仅影响后续新生成的组合报告，不改写历史报告；后端投研相关测试 74 项通过。

## [发布] - 2026-12-26 历史盈亏问答与投研要点优先上线

### 类型：🚀发布

- **改了什么**：将提交 `458d354` 推送到 GitHub `main`，并部署到 Fly.io `tsfinancialsystem`（机器 `683e091cd24098`，版本 43）。
- **为什么**：让聊天能回答「11 月到现在赚/亏/最高盈利」等区间收益问题并支持月份时间词；让投研报告首屏先给结论。
- **影响范围**：GitHub `TomSu0808/TSFinancialSystem`；Fly.io `tsfinancialsystem`。
- **注意事项**：
  - 无数据库迁移、无新增依赖；外部请求仅发送公开代码与日期（腾讯历史日线、frankfurter.dev 历史汇率）。
  - 验证通过：后端 `pytest` 536 项全部通过；`flyctl status` 版本 43 且机器 started；`/api/health` 返回 `{"status":"ok"}`；容器内确认 `/app/backend/portfolio_history.py` 存在、前端构建产物含新界面文案「关键证据」。
  - 本机无 node，前端 `npm test`/`npm run build` 未在本地执行；远程构建已完成。

## [未发布] - 2026-12-26 历史盈亏问答与投研要点优先

### 类型：✨新增 / 🐛修复

- **改了什么**：
  - 聊天时间词支持「11月」「11月到现在」「11月和12月」「11月1日往后」；追问给了新时间词用新时间重查。
  - 新增「历史盈亏」事实块（`backend/portfolio_history.py`）：按 UTC 日汇总区间净盈亏、盈利日/亏损日合计、区间内累计盈亏最高（含日期）；优先用已记录的每日盈亏，缺失日期按「交易流水重放到当日 + 当时收盘价 + 当日汇率」重算并标注，缺数据标「缺失」不补 0。没有交易流水的持仓不拿当前股数冒充历史。
  - `price_provider.fetch_daily_bars`（腾讯历史日线，A/港/美）与 `fx_provider.fetch_historical_usdcny`（frankfurter.dev）供重算使用。
  - 投研报告改为「要点优先」：首屏只显示一句话结论、最多两条关键证据、一条关键风险、一条下一步观察；完整正文、来源与多 Agent 角色明细默认折叠（旧报告/解析失败时仍默认展开全文）。多 Agent 摘要跳过 `Rating:` 单行，`impact` 不再与 `summary` 重复。
  - 报告 prompt 增加「先结论、少废话」契约（各节不重复、摘要约 200 字以内）；规范化保留跟踪事项的 `metric / review_date / trigger_condition`。
- **为什么**：线上问「11 月到现在买/赚了多少」只查了默认最近 30 天；问盈利类问题没有历史数据只靠当前持仓；投研报告长篇重复，重点被淹没。
- **影响范围**：`backend/portfolio_history.py`（新增）、`backend/portfolio_chat_context.py`、`backend/portfolio_chat_prompt.py`、`backend/portfolio_chat.py`、`backend/price_provider.py`、`backend/fx_provider.py`、`backend/research_prompt_builder.py`、`backend/research_structured.py`、`backend/tests/test_portfolio_history.py`（新增）、`backend/tests/test_research_brief.py`（新增）、`frontend/src/research.js`、`frontend/src/pages/Research.jsx`、`frontend/tests/research-helpers.test.js`。
- **注意事项**：
  - 后端 `pytest` 536 项全部通过。前端 `npm test`/`npm run build` 本机无 node 未运行，由部署时远程构建验证。
  - 外部查询只发送公开标的代码与日期（行情历史、历史汇率），不发送持仓数量、成本或账户信息。

## [发布] - 2026-12-23 最高点情景与追问目标价上线

### 类型：🚀发布

- **改了什么**：将提交 `04df620` 推送到 GitHub `main`，并部署到 Fly.io `tsfinancialsystem`（机器 `683e091cd24098`，版本 42）。
- **为什么**：线上「250 USD/股 呢」仍被判为没有目标价，「回到最高点」仍沿用上一轮 230 的旧价。
- **影响范围**：`backend/price_provider.py`（解析 52 周最高/最低）、`backend/portfolio_chat_context.py`（句尾语气词、逐标的 52 周高价情景）、`backend/portfolio_chat.py`（最高点问题不沿用旧价）。
- **注意事项**：
  - 52 周最高/最低只对美股/港股解析（行情源字段位置相同）；A 股同位置是其他字段，不猜。
  - 验证通过：后端 `pytest` 526 项全部通过；`flyctl status` 版本 42、机器 started；`/api/health` ok；容器内 `grep` 确认 `high_52w` 已在镜像代码中。

## [发布] - 2026-12-22 情景追问修复上线

### 类型：🚀发布

- **改了什么**：将提交 `300ba75` 推送到 GitHub `main`，并部署到 Fly.io `tsfinancialsystem`（机器 `683e091cd24098`，版本 41，镜像 `deployment-01MAEA0PM8WGP3DQR4XXW0MZVF`）。
- **为什么**：线上问答对「如果涨到 230 美元能赚多少」反复拒答，用户已给出目标价仍答"情景测算缺失"。
- **影响范围**：GitHub `TomSu0808/TSFinancialSystem`；Fly.io `tsfinancialsystem`。
- **注意事项**：
  - 无需数据库迁移；无新增依赖。
  - 验证通过：后端 `pytest` 523 项全部通过；`flyctl status` 版本 41 且机器 started；`/api/health` 返回 `{"status":"ok"}`；容器内 `grep` 确认 `/app/backend/portfolio_chat_context.py` 含新增的 `HISTORIC_HIGH_TERMS`。
  - 部署时 `flyctl` 报 DNS 校验超时，属本机 DNS(UDP 8.8.8.8) 不通，不影响已通过的健康检查。

## [未发布] - 2026-12-22 情景追问不再丢目标价

### 类型：🐛修复

- **改了什么**：
  - 用户被问到目标价后只回「230美元一股」（没有「涨到/如果」等情景词）时也能取到目标价；上一轮问过「最高点」时接受裸数字「230」。
  - 只给目标价、没提标的时，若账户里能测算的标的有且只有一个，自动用它测算。
  - 给了目标价却测算不出来时，「情景测算」块不再为空，而是写明原因（手填市值 / 数量缺失 / 缺少代码市场 / 已平仓）；prompt 要求照实转述原因。
  - 「回到最高点」类问题：系统没有历史最高价数据，块内明确说明并请用户给目标价，禁止自行估算前高。
- **为什么**：线上问答反复出现「事实块未提供历史最高价/情景测算缺失」的拒答——用户明明给了 230 美元，模型仍拒绝回答，体验上像“不会算”。
- **影响范围**：`backend/portfolio_chat_context.py`（`extract_target_price`、`build_scenario_facts`、`build_chat_context`）、`backend/portfolio_chat.py`（目标价追问）、`backend/portfolio_chat_prompt.py`（第 1 条硬性规则）、`backend/tests/test_portfolio_chat.py`。
- **注意事项**：无需迁移数据库、无需重装依赖；需重新部署才生效。后端 `pytest` 523 项全部通过。

## [发布] - 2026-12-15 保证金现金与交易 / 投研改版上线

### 类型：🚀发布

- **改了什么**：将提交 `52324fe` 推送到 GitHub `main`，并部署到 Fly.io `tsfinancialsystem`（机器 `683e091cd24098`，版本 40，镜像 `deployment-01M9X3HHH8PVXXY1MVMV934H1B`）。
- **为什么**：让线上支持账户级保证金负现金、简化的买卖录入、新的投研布局，并移除手机重复导航。
- **影响范围**：GitHub `TomSu0808/TSFinancialSystem`；Fly.io `tsfinancialsystem`。
- **注意事项**：
  - 数据库新增 `platform.allow_negative_cash`，应用启动时自动迁移；旧账户默认关闭。
  - 验证通过：后端 `pytest` 518 项全部通过；前端 `npm test` 29 项通过；`vite build` 成功；`/api/health` 返回 `{"status":"ok"}`。
  - 线上 bundle 已确认包含「记录买入」「保证金账户（允许负现金）」「负现金（保证金账户）」「选择研究任务」等新标记；镜像内 `models.py` 与 `cash_service.py` 已包含保证金逻辑。

---

## [功能] - 2026-12-14 交易录入、保证金现金与 AI 投研改版

### 类型：✨新增 / ♻️重构

- **改了什么**：
  1. 交易页提供「记录买入 / 记录卖出 / 其他记录」入口；结算币种、汇率、实际结算金额收进可选折叠区。
  2. 账户新增「保证金账户（允许负现金）」开关；开启后允许先录股票买入、再补录 BIL 卖出，出金仍不得使现金为负。
  3. 账户详情与总览区分保证金负现金；总览资产类型含负数时改用带符号金额列表。
  4. AI 投研首页改为任务入口与最近报告双栏，报告元信息合并展示，正文改用独立阅读区。
  5. 手机端移除底部重复导航，只保留左上角抽屉菜单。
- **为什么**：降低买卖录入成本，支持券商保证金账户的真实操作顺序，提升投研可读性。
- **影响范围**：`backend/models.py`、`backend/database.py`、`backend/cash_service.py`、`backend/routers/{transactions,backup}.py`、前端交易 / 账户 / 总览 / 投研 / 导航。
- **注意事项**：数据库新增 `platform.allow_negative_cash` 列，启动时自动迁移；默认关闭，旧备份按关闭还原。需重启后端。

---

## [发布] - 2026-12-06 首页改版上线

### 类型：🚀发布

- **改了什么**：把本次首页重构与文档对齐（提交 `c7e4b83`）推送到 GitHub `main`，并部署到 Fly.io `tsfinancialsystem`。
- **为什么**：让线上使用改版后的首页；同时让仓库文档与代码一致。
- **影响范围**：GitHub `TomSu0808/TSFinancialSystem` main 分支；Fly.io 机器 `683e091cd24098` 升级到 VERSION 39，镜像 `deployment-01M94YHAQZH1NGTPN316QK7TMZ`。
- **注意事项**：
  - 本次只改前端展示与文档，无数据库结构变化，无需迁移。
  - 验证通过：`/api/health` 返回 `{"status":"ok"}`；线上 bundle 已包含 `持仓重点`、`组合概况`、`资产构成`、`dashboard-attention` 等新标记。
  - Fly 部署后 DNS 校验因本机 DNS 超时告警，属本地网络问题，站点访问正常。

---

## [功能] - 2026-12-06 首页信息层级重构（桌面 / 手机）

### 类型：✨新增 / ♻️重构

- **改了什么**：
  1. 首屏按「总资产 → 数据提醒 → 组合概况 → 持仓重点」排序，把累计收益率并入总资产卡，删除与之重复的四张指标卡。
  2. 新增「数据提醒」：把过期行情、缺少成本、汇率未刷新聚合成一条提示，只列需要处理的事，不再和「值得关注」重复。
  3. 新增「组合概况」：现金、股票与 ETF、最大账户、资产构成占比；原先分散的占比饼图保留在下方。
  4. 新增「持仓重点」：按折算市值取前 5 条非现金持仓，展示市值与累计收益率；桌面用行布局，手机用卡片行。
  5. 手机端：页面级 CTA 被隐藏后补上「记一笔交易 / 更新行情」两个 44px 快捷按钮；「今日归因 / 数据状态」和「自动刷新」收进一个可折叠区，缩短首屏长度。
  6. 聚合逻辑抽到 `frontend/src/dashboard.js`，纯函数，新增 6 项单元测试。
- **为什么**：原首页信息密度高、重点分散，用户需要在多个卡片间拼出资产结论；手机端页面过长。
- **影响范围**：`frontend/src/pages/Dashboard.jsx`、`frontend/src/responsive.css`、`frontend/src/dashboard.js`（新）、`frontend/tests/dashboard-helpers.test.js`（新）。
- **注意事项**：只改前端展示，复用现有 `/api/summary` 与 `/api/holdings`，无后端和数据库变化。前端 22 项测试与生产构建通过。

---

## [文档] - 2026-12-06 全部文档对齐代码现状

### 类型：📝文档

- **改了什么**：
  1. 补记 2026-12-05 安全加固与 2026-12-03 收益对比修复两条记录（此前代码已上线、文档未记）。
  2. `ARCHITECTURE.md`：目录结构补上研究、问答、导入、自动化、BYOK、汇率指数等模块；数据表从「六张表」更正为实际的业务表清单；API 一览补齐鉴权、导入、现金、快照、问答、自动化、AI Key 等接口；新增「安全默认值」小节。
  3. `TECHNICAL_ROADMAP.md`：把已完成项（Decimal 计算、数据状态接口、导入对账、报告输入快照、生产配置检查）改为已完成后的事实，删掉已过时的近期执行顺序。
  4. `README.md` / `README.zh-CN.md`：配置项补充 `EXPOSE_DEV_EMAIL_LINKS`、`ENV` 的生产含义和开发服务器监听范围；中文 README 补上与英文版一致的配置表。
  5. `docs/daily-pnl-and-portfolio-analysis.md`：收益对比补充手机端开关形式和 0% 标签处理。
  6. `docs/superpowers/specs/2026-11-13-portfolio-chat-design.md`：状态标注更新为「已实现并含 11-27 交易回顾增补」。
- **为什么**：CHANGELOG 与代码、README 与配置项之间出现漂移，读者无法从文档判断当前真实行为。
- **影响范围**：`CHANGELOG.md`、`ARCHITECTURE.md`、`TECHNICAL_ROADMAP.md`、`README.md`、`README.zh-CN.md`、`docs/daily-pnl-and-portfolio-analysis.md`、`docs/superpowers/specs/2026-11-13-portfolio-chat-design.md`。
- **注意事项**：纯文档改动，无代码、依赖或数据库变化。

---

## [安全] - 2026-12-05 关闭未鉴权文件读取，加固生产默认配置

### 类型：🐛修复 / 💥安全加固

- **改了什么**：
  1. SPA 兜底路由不再把请求路径直接拼进 `FRONTEND_DIST`。`_safe_frontend_path` 先 `resolve()` 再 `relative_to(base)`，路径穿越（`..`、绝对路径、NUL 字节）一律 404，堵住未鉴权的任意文件读取。
  2. 生产环境（`ENV=production`）关闭 `/docs`、`/redoc`、`/openapi.json`，减少接口信息泄露。
  3. 新增 `EXPOSE_DEV_EMAIL_LINKS`（默认 `false`）。生产环境开启会让验证/重置链接直接出现在 API 响应里，等同于账号可被接管，因此生产环境启动检查直接报错。
  4. BYOK 的 `base_url` 只允许公网 https 主机，阻断指向内网/本机的 SSRF 路径。
  5. 不再把内部异常详情回显给客户端。
  6. `fly.toml` 显式声明 `ENV = "production"`，避免缺少 `SECRET_KEY` / `APP_ENCRYPTION_KEY` 时静默使用开发默认值；前端 Vite 开发服务器默认只监听 `127.0.0.1`，需要手机/局域网调试时显式设置 `VITE_DEV_HOST=0.0.0.0`。
- **为什么**：公开部署后，静态文件路由、开发期调试开关和 BYOK 地址都可能被外部利用，必须在生产默认值层面堵住。
- **影响范围**：`backend/main.py`、`backend/config.py`、`backend/ai_client.py`、`backend/routers/{auth,ai_keys,research,transactions}.py`、`backend/.env.example`、`fly.toml`、`frontend/vite.config.js`、`backend/tests/test_security_hardening.py`（新，覆盖上述回归）。
- **注意事项**：无数据库结构变化。**部署前确认 `fly secrets list` 已有 `SECRET_KEY`、`APP_ENCRYPTION_KEY`，并把 `EXPOSE_DEV_EMAIL_LINKS` 保持为 `false`。** 本地用手机调试前端需显式设置 `VITE_DEV_HOST=0.0.0.0`。

---

## [修复] - 2026-12-03 收益对比卡片首屏崩溃与手机端标签拥挤

### 类型：🐛修复

- **改了什么**：
  1. 首次渲染时数据仍为 `null`，底部摘要读取 `start_day` 抛 `Cannot read properties of null`，整张卡片崩溃。现在数据未就绪时不渲染摘要。
  2. 手机端指数开关改用原生 `<button role="switch">`（12-02 已完成），键盘和读屏能识别为可切换控件；桌面端保留 Tag 样式。
  3. 原生按钮误用 `font` 简写，覆盖了 12px 字号，导致每个 chip 宽 156–167px、390px 手机一行只放得下一个。改为分别设置字体族/字号/字重后每行两个。
  4. 去掉 0% 处重复的 markLine 标签，避免与原点附近的曲线重叠；0% 仍由 y 轴显示。
- **为什么**：新功能上线后首屏崩溃和手机端无法正常勾选，属于阻断使用的问题。
- **影响范围**：`frontend/src/components/BenchmarkChart.jsx`。
- **注意事项**：已在 Chromium 390px / 1280px、浅色/深色四种组合下渲染验证。

---

## [功能] - 2026-12-02 投资总览新增「收益对比」：我的资产 vs 标普500 / 纳指 / 恒生科技 / 上证

### 类型：✨新增

- **改了什么**：
  1. 「总资产走势」下方新增「收益对比」卡片。资产与四条指数按区间起点归零成涨跌幅同图显示，标签可逐个勾选/取消（选择存 localStorage，按用户区分）；时间范围复用上方走势的区间选择器。
  2. 新增 `GET /api/snapshots/benchmarks?range=&currency=`：取当前用户快照 + 腾讯历史日线，统一换算成「相对起点 %」。起点 = 我的首个净值日与各指数最早可用日中较晚者，保证同时可比且不随勾选变化。指数按净值日向前填充。
  3. 新增 `backend/index_provider.py`：A 股/港股走 `fqkline`、美股走 `usfqkline`（美股指数在 `fqkline` 只返回当日一根）。日线进程内缓存 1 小时，单条指数失败只降级为「暂不可用」并写 warnings。
  4. 图表跟随 antd 深色算法切换浅/深色板（两套均已跑 dataviz 调色板校验）；0% 画基准线，图例标签直接显示区间收益。
- **为什么**：原走势图只能看资产绝对值，无法回答「这段时间我的资产比指数涨得好还是差」。
- **影响范围**：`backend/index_provider.py`（新）、`backend/routers/snapshots.py`、`backend/tests/test_benchmarks.py`（新，8 项）、`frontend/src/components/BenchmarkChart.jsx`（新）、`frontend/src/pages/Dashboard.jsx`、`frontend/src/api/index.js`、`docs/daily-pnl-and-portfolio-analysis.md`。
- **注意事项**：无数据库结构变化，后端重启生效。指数按本币计价，未折算历史汇率；腾讯美股指数历史约 5 年，更早的净值不纳入对比。全量后端测试 492 项通过。

---

## [修复] - 2026-11-29 情景测算支持「210 一股」写法，并能用中文名匹配英文持仓

### 类型：🐛修复

- **改了什么**：
  1. `extract_target_price` 新增「涨到了 / 涨至 / 跌至」「每股 N」「N 一股 / N 每股」这几种写法。此前必须带「美元/美金/USD/刀/块」才能取到目标价，用户问「如果英伟达涨到了210 一股，我会总盈利多少钱」时解析结果为 `None`。
  2. `build_chat_context` 在目标价已解析、但按名称匹配不到持仓时，调用一次标的解析把中文名（英伟达）换成代码（NVDA），再用 `holdings_for_resolved_symbols` 反查持仓。此前持仓名多为导入时的英文名（如 NVIDIA Corp），中文名提问会匹配为空。
- **为什么**：任一环节为空，`build_scenario_facts` 都返回空字符串，prompt 里就没有「情景测算」事实块；而硬性规则第 1 条禁止模型自行换算，所以回答只能拒答并罗列当前持仓，无法给出该目标价下的盈利。原测试只覆盖「240美元一股」+ 持仓名同为中文的情况，因此两层都没被发现。
- **影响范围**：`backend/portfolio_chat_context.py`（`extract_target_price`、新增 `holdings_for_resolved_symbols`、`build_chat_context` 新增 `resolve_missing` 参数）、`backend/portfolio_chat.py`（传入 `resolve_missing`）、`backend/tests/test_portfolio_chat.py`（新增 3 项）。
- **注意事项**：无数据库结构变化，后端重启生效。中文名反查仅在「有目标价且名称未命中」时触发一次，不会给普通提问增加模型调用。全量后端测试 484 项通过。

---

## [功能] - 2026-11-27 全账户问答支持交易流水与操作回顾

### 类型：✨新增

- **改了什么**：
  1. 全账户问答新增「交易流水」事实块：问「过去一周/上个月买了什么」「我这阵子操作怎么样」时，按问题里的时间词取 `Transaction` 记录，按标的 + 结算币种汇总笔数/数量/金额/手续费，并逐条列出日期、成交价、账户（每组每动作最多 8 条，更早的只进汇总并注明省略数）。
  2. 时间窗以「今天」为锚点，且「今天」按 `AUTO_REFRESH_TIMEZONE`（默认 Asia/Shanghai）计算——直接用 UTC 会在北京时间 0–8 点算错一天。支持本周/上周、本月/上月、去年、今年、半年、过去 N 天/周/个月（阿拉伯数字与中文数字均可），无时间词默认近 30 天；短追问沿用上一轮的时间窗。
  3. 金额口径与现金账本一致：手填 `amount` 优先，否则量×价±费，跨币种乘 `fx_rate`；缺失显式标注、空窗口显式说明，不补 0；持仓校准只给「参考金额（非现金流）」。另给买入金额 CNY 折算合计，以及「窗口内买入均价 vs 当前最新价」的涨跌幅（带行情时间；跨币种结算跳过）。
  4. 提示词新增「交易与操作评价」段，限定评价只能基于事实块可核对的角度（买点与现价差距、加仓对均价影响、卖出后现价、权重与集中度），不得编造成本/收益率/基准对比，不承诺收益、不写买卖指令。
  5. 触发判定区分「自己的流水」与行情问题：「成交量/交易额」、点名具体标的且只问表现的，不触发流水块。
  6. 交易类问题归入量化类，自动跳过联网检索；快捷问题新增「我过去一周买了什么，整体操作怎么样？」。
- **为什么**：此前问答上下文只有当前持仓，没有交易流水，模型无法回答「过去一个月买了什么、操作怎么样」这类回顾问题，只能拒答或凭空猜测。
- **影响范围**：`backend/portfolio_chat_context.py`、`backend/portfolio_chat_prompt.py`、`backend/portfolio_chat.py`、`backend/tests/test_portfolio_chat.py`、设计文档、README（中英）。
- **注意事项**：无数据库结构变更；无新依赖；后端需重启生效。全量后端测试 481 项通过。

## [功能] - 2026-11-13 首页全账户 AI 问答（含未持仓标的现查行情）

### 类型：✨新增

- **改了什么**：
  1. 首页「全账户 AI 分析」卡片改为可对话的「全账户 AI 问答」：每用户一条持续会话，历史入库，可一键清空；右上角保留「查看完整报告」「重新分析」。
  2. 每题重建实时上下文：识别问题中的持仓标的，仅刷新过期行情（默认 300 秒内跳过），由 Python 精确汇总总股数、总成本、均价、市值、未实现盈亏和分账户明细，模型只负责措辞。
  3. 未持仓标的（如 NVDA）也能查行情：字母代码先试美股再试加密货币，6 位数字试 A 股/场外基金，3–5 位数字试港股；中文名（如英伟达）由一次轻量模型调用解析成代码后，仍由行情接口取价。取到的价格进入独立「非持仓行情」事实块，标注行情时间、昨收与非持仓状态。
  4. 纯持仓/价格查询自动跳过联网检索，新闻/事件类问题才检索；检索来源与时间如实展示。
  5. 新表 `PortfolioChatMessage` 由启动时 `create_all` 自动创建；新增 `/api/portfolio-chat/status`、`GET/POST /messages`、`POST /messages/{id}/cancel`、`DELETE /messages`。
  6. 新增 `ai_client.complete_text()`，用于标的名称解析等轻量同步调用。
  7. **情景测算**：目标价类问题（如「涨到 240 美元能赚多少」）由后端先算好目标市值、相对总成本盈亏和相对当前市值变化，写入独立「情景测算」事实块；短追问（如「不扣税」）继承上一轮的标的与目标价。
  8. **联网门控收紧**：只有明确要新闻/事件/公告等外部信息才检索；纯持仓、价格、情景和量化追问（含「不扣税」）一律跳过，避免把「不扣税」当成独立搜索词返回无关网页。
- **为什么**：用户希望直接在总览页问实时持仓问题，而不是翻报告；且问到未持有的标的（如「昨天英伟达收盘价多少钱」）时，旧逻辑只能拒答——检索抓到的是新闻而非报价。现在价格始终由行情接口给出，检索不参与报价。
- **影响范围**：`backend/portfolio_chat.py`（新增）、`backend/portfolio_chat_context.py`（新增）、`backend/portfolio_chat_prompt.py`（新增）、`backend/routers/portfolio_chat.py`（新增）、`backend/models.py`、`backend/main.py`、`backend/ai_client.py`、`backend/price_provider.py`、`frontend/src/components/PortfolioChat.jsx`（新增）、`frontend/src/pages/Dashboard.jsx`、`frontend/src/api/index.js`、`backend/tests/test_portfolio_chat.py`（新增）、设计文档。
- **注意事项**：新表由启动时自动创建，无需手动迁移；备份导出/导入暂未包含问答记录；后端需重启生效。后端全量 455 项测试通过，前端 `vite build` 通过。

## [功能] - 2026-11-01 IO 收敛为 GPT/DeepSeek、DeepSeek 联网检索、默认模型切到 flash

### 类型：✨新增 / 💥破坏性变更

- **改了什么**：
  1. **Provider 只留两个**：`gpt` 与 `deepseek`。GLM / Claude 的代码分支、前端选项、TradingAgents 映射、`.env.example` 变量全部移除；`POST /api/settings/ai-keys` 对其它 Provider 直接返回 400。
  2. **DeepSeek 模型只留 `deepseek-flash`**（即 DeepSeek-V4.1-Flash-1017，官方推荐调用名）。`deepseek-chat` / `deepseek-reasoner` / `deepseek-v4-pro` 不再出现在候选列表，后端兜底默认值、`.env`、价格示例同步更新。
  3. **新增 DeepSeek 联网检索**：`backend/web_search.py` 调用 `POST /v1/tools/search`，把带标题、日期、URL、摘要的结果注入提示词；来源落库并标注 `via=deepseek_search` / `verified=false`；报告与追问共用同一套逻辑。
  4. **启动迁移** `database._migrate_ai_providers()`：删除已停用 Provider（GLM/Claude）的 Key，把 DeepSeek Key 的 `default_model` 从已退役别名收敛到 `deepseek-flash`。历史投研报告不改写。
  5. 用量与费用新增 `search_requests` 与 `search_per_1k` 单价项，检索成本可核验。
- **为什么**：用户在投研页只能选到想要的模型；此前 DeepSeek 完全没有联网能力（Responses API 的 `web_search` 仅 v4-pro 支持，flash 上模型会直接回“无法搜索”），导致财报分析拿到的都是训练记忆里的旧信息。现在由平台自己抓取最新网页，并如实标注来源与抓取时间。
- **影响范围**：`backend/ai_client.py`、`backend/web_search.py`（新增）、`backend/research_service.py`、`backend/research_chat.py`、`backend/research_prompt_builder.py`、`backend/research_structured.py`、`backend/research_usage.py`、`backend/tradingagents_adapter.py`、`backend/database.py`、`backend/routers/ai_keys.py`、`backend/models.py`、`backend/.env`、`backend/.env.example`、`frontend/src/App.jsx`、`frontend/src/pages/Research.jsx`、`frontend/src/pages/Login.jsx`、中英文 README、`docs/ai-research-and-tradingagents.md`、`backend/tests/test_web_search.py`（新增）。
- **注意事项**：
  - **破坏性**：已保存的 GLM / Claude Key 会在下次启动时被删除；删掉的 Key 需要重新配置才能恢复（本系统已不再支持这两个 Provider）。
  - DeepSeek 检索按成功请求计费（$0.75/1000 次），2026-11-01 起正式收费。不勾选“联网检索”则不产生检索费用。
  - 本地 `.env` 的 `DEEPSEEK_MODEL` 已改为 `deepseek-flash`；Fly.io 需 `fly deploy` 后首次启动才执行迁移。
  - 无数据库结构变更。后端全量 427 项测试通过（新增 22 项检索/迁移/白名单测试，全部 mock，不产生真实检索费用）。

## [修复] - 2026-10-29 今日涨跌按成交价起算当日买入份额

### 类型：🐛修复

- **改了什么**：总览「今日涨跌」与「今日涨跌贡献」不再用 `当前数量 ×（现价 − 昨收）` 一刀切。改为把当日买入的份额从成交价起算、当日卖出的份额算到成交价为止：`现市值 + 当日卖出净额 − 当日买入净额 − 昨日收盘持仓市值`。贡献百分比也改为相对「当日开始时的持仓市值」，与金额口径一致。
- **为什么**：此前对今日新买入的持仓，会把买入之前全天的下跌算成用户亏损。例如 GOOG 昨收 321.89、今日买入 70 股 @281.10、现价 283.00，页面显示 −$2,722.30（−12.08%），实际应为 +$133.00（+0.68%）。跨币种交易按 `fx_rate`/实际结算金额折回持仓币种，并计入费用。
- **影响范围**：`backend/models.py`（`day_change` 新增 `today_trades` 参数）、`backend/routers/summary.py`、`backend/tests/test_summary_extended.py`、`frontend/src/pages/Dashboard.jsx`（口径提示）、`ARCHITECTURE.md`、`docs/daily-pnl-and-portfolio-analysis.md`。
- **注意事项**：无数据库结构变更，无新增依赖。「每日盈亏」仍沿用累计收益日变化口径，与「今日涨跌」不同；历史已记录的每日盈亏不回溯重算。已通过后端全量 405 项测试。

## [修复] - 2026-10-22 每日盈亏部分持仓容错与状态说明

### 类型：🐛修复 / 📝文档

- **改了什么**：每日盈亏改为按逐仓位昨日基准计算。当天正常买卖或新增持仓时，已有可比较持仓继续输出盈亏，新持仓仅标记「无昨日基准」并从当日合计中排除；单个持仓缺价格/成本时只排除该持仓，其他持仓不再全部显示「待确认」。现金明确不计入投资盈亏基准；缺估值持仓只计入可独立确认的分红/利息，避免把昨日未实现收益在卖出后重复计入。前端将空值区分为「口径变更，未计算」「无昨日基准」「缺价格/成本」「缺历史成本」「数据不足」「待更新」和「不计入」。
- **为什么**：此前持仓集合或可估值范围发生任何变化都会重建整日基准，导致一项新增、缺价或缺成本持仓让全部正常持仓和当日总额变成「待确认」，文案也无法说明实际原因。
- **影响范围**：`backend/daily_pnl_service.py`、`backend/tests/test_daily_pnl.py`、`backend/tests/test_daily_pnl_detail.py`、`frontend/src/components/DailyPnlDrawer.jsx`、`docs/daily-pnl-and-portfolio-analysis.md`、中英文 README。
- **注意事项**：无数据库结构变更；历史已保存的「口径变更」记录不会反推重算，部署后的新检查点使用新口径。手工修改本金、显式持仓校准、更正历史交易、删除持仓或改变持仓身份仍会重建整日基准。已验证后端全量 381 项测试、前端 8 项测试及生产构建通过。

## [功能] - 2026-10-20 港股通跨币种结算（人民币买入港币计价股票）

### 类型：✨新增 / 🐛修复

- **改了什么**：
  1. **交易新增「结算币种」**：买卖/分红可单独选择现金收付币种（`cash_currency`）与结算汇率（`fx_rate`）。典型场景是港股通——股票按港币报价和持仓（如腾讯 200 股 @410.2 HKD），现金实际从人民币账户扣款。选择结算币种 CNY 后，持仓仍是 HKD，现金账本按 CNY 记录；可手填券商实际结算金额（`amount`，优先级最高），也可留空按「数量×价格±费用×汇率」估算。
  2. **现金账本按结算币种重放**：账户现金列表、现金流水、预计交易后余额、负余额时间线校验、修改/删除交易后的重算，全部改用结算币种；同一账户可同时存在 CNY/USD/HKD 现金账户且互不串账。未初始化现金时仍不虚构现金流。
  3. **录入入口**：交易页「记一笔」与账户详情「添加资产（通过交易自动计算）」均增加结算币种/汇率，选择后自动带出当前 USD/CNY 折算汇率（HKD 按 7.8 联系汇率近似），可手动覆盖；交易列表币种列显示 `HKD→CNY` 并提示汇率。
  4. **导入与备份**：普通 CSV 新增 `cash_currency`、`fx_rate` 列；券商导入、备份导出/恢复均保留结算币种与汇率。
- **为什么**：此前一笔交易只有一个币种，同时承担「计价/持仓」和「现金收付」两种角色。港股通股票按 HKD 计价、却用 CNY 结算，导致要么持仓币种错、要么现金无法从人民币账户扣除，只能手工用港币现金伪造兑换。现在两个币种可以分开记录，现金与持仓都对得上券商账单。
- **影响范围**：`backend/models.py`、`backend/database.py`、`backend/cash_service.py`、`backend/fx_utils.py`（新增）、`backend/transaction_validation.py`、`backend/routers/transactions.py`、`backend/routers/cash.py`、`backend/routers/backup.py`、`backend/import_service.py`、`backend/tests/test_cross_currency_trade.py`（新增）、`frontend/src/cash.js`、`frontend/src/pages/Transactions.jsx`、`frontend/src/pages/PlatformDetail.jsx`、`CHANGELOG.md`。
- **注意事项**：
  - 数据库结构变更：`transaction` 表新增 `cash_currency`、`fx_rate` 两列，重启后端自动补列，无需重装依赖。
  - 不填结算币种时行为与旧版完全一致（同币种买卖不受影响）。
  - 持仓盈亏仍按计价币种（港股为 HKD）计算；总资产按当前汇率折算展示，不把历史汇率差并入持仓成本。
  - 已验证：后端全量 370 项测试（含新增 7 项跨币种结算用例）、前端 8 项测试及 `npm run build` 通过。

## [功能调整] - 2026-10-09 手机端布局优化与移除提醒

- **手机导航**：增加总览、账户、交易、投研、笔记五栏底部导航，适配安全区域；个人设置支持点按打开。
- **账户与交易**：手机端持仓、现金、现金流水和交易记录改用卡片，主要金额直接显示，详情可展开；账户管理保留编辑/删除入口，交易列表支持分页，筛选默认折叠。
- **触屏录入**：交易表单竖向排列，工具栏和弹窗适配窄屏，按钮增加触屏高度；总览大金额、笔记筛选及抽屉宽度同步适配。
- **移除提醒**：删除提醒页面、前端接口、总览摘要、后端路由/评估服务/模型/配置、定时刷新中的评估调用和演示提醒。旧数据库保留历史提醒文本，启动时解除旧记录对持仓的引用，避免影响删除持仓及备份恢复。
- **验证**：后端全量 363 项测试、前端接口 8 项测试、生产构建通过；浏览器验证五个页面在 360/390/430 像素宽度下无整页横向溢出，持仓/现金卡片、交易分页、录入弹窗正常，且不再请求提醒接口。

## [修复与功能] - 2026-10-09 卖出转现金、账户币种切换、交易自动更新行情

- **现金口径**：卖出净额自动计入同账户、同币种现金，不再要求先初始化；提现/出金单独扣减现金。首笔现金收入之前的历史买入不推测资金来源，之后的买入扣减现金；已有闲置现金可用现金校准补齐。现金校准仍是该时点的绝对余额，手续费只扣一次。
- **历史兼容**：启动与备份恢复时按流水重建卖出现金，重复执行不重复入账；已存在的现金校准继续覆盖此前流水。历史缺失入金造成的负余额会如实显示，需补录或校准，不自动编造入金。修改现金交易为其他类型时，撤销旧现金影响并校验余额。
- **账户展示**：账户详情增加人民币/美元切换，与总览共用并记住展示偏好；增加总资产、持仓市值、现金分项，现金列表同时保留原币金额与折合金额。
- **交易行情**：页面新增、修改、删除交易及提交导入后自动刷新行情，再更新页面数据；行情失败提示保留上次价格，已保存交易不回滚。交易保存期间显示加载状态。
- **注意事项**：重启后端、更新前端构建后生效，无数据库结构变更。未录入的历史闲置现金仍需按实际余额校准。

## [功能] - 2026-09-24 现金账户与流水、买卖表单持仓提示、移动端盈亏日历

### 类型：✨新增

- **改了什么**：
  1. **现金账户**：新增按「平台 + 币种」管理的现金账本。入金/出金/分红/利息/现金校准（`cash_adjust`）与买卖联动：买卖按「量×价 ± 费」计现金流，手填金额按实际净额（不重复计费）；`cash_adjust` 填写该时点现金**绝对余额**，建立起始基准。账户详情页新增现金区（初始化/校准、入金、出金、流水），交易表单显示「本次现金增减 + 预计交易后余额」。总资产 = 持仓市值 + 现金 + 其它资产，现金变动不污染每日盈亏。
  2. **买卖表单持仓提示**：新增「选择已有持仓」下拉（名称/代码/账户/币种可搜索），自动带出平台/代码/名称/币种，显示「当前持仓 X 股」与「交易后 X 股」，卖出支持「全部卖出」；按（平台+代码+币种）精确匹配，区分新标的 0 股 / 数量未知 / 信息不足。
  3. **移动端盈亏日历**：每日盈亏抽屉在手机端默认显示 7 列月历（原为列表），支持上/下月/回到本月、已记录天数合计与「数据不完整」标注；格子区分零 / 无记录 / 数据不足 / 基准 / 待更新 / 未来，高亮今天与已选日，返回保留月份与视图。
- **为什么**：现金是总资产的重要组成，此前只能作为手填持仓维护、无法随交易自动增减；买卖时看不到当前持仓数量易出错；手机端盈亏抽屉默认列表不符合月历阅读习惯。
- **影响范围**：`backend/cash_service.py`（新增）、`backend/routers/cash.py`（新增）、`backend/routers/transactions.py`、`backend/transaction_validation.py`、`backend/importers/generic.py`、`backend/models.py`、`backend/database.py`、`backend/import_service.py`、`backend/tests/test_cash.py`（新增）、`frontend/src/cash.js`（新增）、`frontend/src/pages/Transactions.jsx`、`frontend/src/pages/PlatformDetail.jsx`、`frontend/src/components/DailyPnlDrawer.jsx`、`frontend/src/api/index.js`、`frontend/src/constants.js`。
- **注意事项**：无破坏性数据库结构变更（现金为 `derived` 持仓，随流水重算）。现金须先「初始化/校准」建立基准，之后买卖才计入现金；未初始化账户的买卖不虚构现金。出金/买入导致现金为负会被按时间线拒绝（不做 `max(balance,0)` 掩盖）。已验证后端全量 368 项测试通过、前端构建通过。

## [功能] - 2026-09-24 持仓校准与无买入记录卖出

- **改了什么**：已有按数量维护的手填持仓可直接记录卖出，系统保留期初校准记录并自动扣减数量。持仓列表及交易页新增「持仓校准」，直接填写总数量、平均成本和日期，无需补录逐笔历史买入。
- **收益口径**：校准不产生现金流或已实现收益；成本未知的卖出标记「待补充成本」，补齐原校准记录后重算。校准当天重新建立每日盈亏基准，避免将校准差额记作收益。
- **一致性**：买卖、校准的修改/删除按日期及同日录入顺序校验；备份恢复及 CSV 导入支持校准，普通 CSV 导入失败整批回滚。同一平台、代码、币种有重复持仓时提示先整理。
- **注意事项**：重启后端自动补充 `holding.realized_pnl_incomplete` 列及 PostgreSQL 交易枚举；无须改动现有账本。校准数量是当时总持仓，不是新增数量；手填总市值资产仍按金额维护。

## [功能] - 2026-09-16 逐仓位每日盈亏明细 + 币种切换联动

### 类型：✨新增

- **改了什么**：
  1. 每日盈亏抽屉新增「逐仓位明细」：桌面点击日历日期、列表点「查看明细」即可查看当天每个平台/账户下各持仓的盈亏；同一股票在不同平台的仓位分别展示，默认按盈亏绝对值降序。移动端无需悬停，列表直接提供「查看明细」按钮。
  2. 后端 `DailyPnl` 新增 `details_json` 字段（旧表启动自动补列），保存逐仓位历史快照（平台/账户名、代码、名称、原币种、累计收益组成、当日原币/CNY/USD 金额、当次汇率与时间、状态及原因）；新增 `GET /api/snapshots/daily-pnl/{day}?currency=` 按日查询接口。
  3. 每日盈亏抽屉复用 `DisplaySettingsContext` 的 `displayCurrency`，并新增抽屉内人民币/美元切换入口；日历、Tooltip、列表、当月合计、详情总额、逐仓位金额全部随全局币种联动，金额由后端按记录时汇率换算、前端不再二次换算。
- **为什么**：用户需要知道「哪一天、哪个平台、哪只股票赚/亏多少」，且切换人民币/美元后所有盈亏金额与币种标识必须一致、不能只换符号。
- **影响范围**：`backend/models.py`、`backend/database.py`、`backend/daily_pnl_service.py`、`backend/routers/snapshots.py`、`backend/routers/backup.py`、`backend/tests/test_daily_pnl_detail.py`（新增）、`frontend/src/api/index.js`、`frontend/src/components/DailyPnlDrawer.jsx`、`frontend/src/pages/Dashboard.jsx`、`docs/daily-pnl-and-portfolio-analysis.md`。
- **注意事项**：
  - 数据库结构变更（`dailypnl` 新增 `details_json` 列），重启即自动迁移，无需重装依赖。
  - 历史明细自本版本开始记录：此前已有每日记录只有汇总、无逐仓位明细，查看时提示「该日期未记录持仓明细」。
  - 逐仓位金额各自四舍五入到分，与当日总额可能存在每仓位最多 0.5 分的舍入差（接口 `rounding_diff` 标注）。
  - 「今日涨跌」（当日价格变动）与「每日盈亏」（累计收益日变化）口径不同，数值通常不相等，已在界面与文档标注，请勿混用。
  - 已验证：后端全量 321 项测试通过、前端 `npm run build` 通过、旧表补列迁移通过。本次仅本地实现，未部署。

## [修复] - 2026-09-12 每日盈亏容错：无法估值持仓不再拖垮整日统计

### 类型：🐛修复 / ⚡优化

- **改了什么**：`daily_pnl_service.py` 把「算不出盈亏（缺价格或成本）的持仓」从「拦截整天、标数据不足」改为「自动排除、照常计算」——能估值的持仓正常算日差额，无法估值的跳过，并在当天结果标注「N 项持仓缺少价格或成本，未计入」；某持仓在「能估值/不能估值」之间切换（或持仓增减、本金变动）时自动重建基准，避免把这种切换误当成当日盈亏。
- **为什么**：场外基金抓不到净值时（如香港基金 `HK0000720752`，东方财富基金库只覆盖内地基金）`current_price` 一直为空，导致整天每日盈亏都显示「数据不足」。现金本已排除、不受影响，但基金及未来其它抓不到价的资产仍会拖垮整日，故改为容错排除。
- **影响范围**：`backend/daily_pnl_service.py`（排除逻辑 + 基准口径改为「非现金且可估值」）、`backend/tests/test_daily_pnl.py`（新增 1 项「无法估值持仓不拦截」测试，并更新价格缺失/清仓/行情过期场景断言）。
- **注意事项**：无数据库结构变更，重启即生效；已验证后端全量 310 项测试通过。货币基金（净值≈1）建议改「手填市值 + 投入成本」，或把利息记为「分红/利息」交易，让每日计息进入盈亏。

## [功能] - 2026-09-12 基金投入成本与富途风盈亏日历

### 类型：✨新增

- **基金投入总成本 `cost_value`**：持仓新增「投入成本（总金额，可选）」字段。基金这类不知道「单价」的资产，现在填「基金代码 + 份额 + 投入总金额」即可自动抓净值算盈亏：`盈亏 = 份额 × 净值 − 投入总成本`，日盈亏 = `份额 × (今日净值 − 昨日净值)`；投入成本变动会自动重新建立基准，不会误计为当日盈亏。
- **盈亏口径**：`cost_basis()` 优先用 `cost_value`，缺省时回退 `数量 × 成本价`；derived（交易驱动）持仓禁止直接改成本字段；备份导出/导入往返保留 `cost_value`。
- **每日盈亏日历**：抽屉从「表格/列表」重做为富途牛牛风月视图——每格显示当天盈亏金额（红涨绿跌、紧凑缩写如 `+1.2万`），支持月份翻页、当月合计、今日高亮描边、悬停看明细；隐私模式显示 `·` 且不着色；桌面端保留列表视图，手机端保留列表视图。
- **测试**：新增 6 项测试（成本优先级、基金日盈亏、成本变更重基准、备份往返），后端全量 309 项测试通过，前端 `npm run build` 通过。

### 影响范围

- **后端**：`models.py`（Holding/HoldingCreate/HoldingUpdate 加 `cost_value`、`cost_basis` 优先逻辑）、`database.py`（holding 迁移补列）、`daily_pnl_service.py`（手动基准计入 `cost_value`）、`routers/holdings.py`（derived 禁改字段）、`routers/backup.py`（导出导入保留）、`tests/test_position.py`、`tests/test_daily_pnl.py`
- **前端**：`holdings.js`（`costBasis` 优先 `cost_value`）、`pages/PlatformDetail.jsx`（新增投入成本输入项）、`components/DailyPnlDrawer.jsx`（重写为月历）

### 注意事项

- **数据库结构变更**：`holding` 表新增 `cost_value` 列，重启后端自动迁移补列（additive、幂等），无需手动操作。
- 已推送 GitHub 并部署 Fly.io（`flyctl deploy --app tsfinancialsystem`）。

## [维护] - 2026-09-12 清理重复环境与遗留依赖

### 类型：⚡优化 / 📝文档

- **改了什么**：删除旧的 `backend/.venv/`、根目录 PPT 专用 `node_modules/`、`package.json`、`package-lock.json`，以及后端 Python 字节码和 pytest 缓存；按清理前磁盘分配量合计约 2.64 GiB。
- **双平台保留**：保留 `.venv-mac-py39/` 与 `.venv-win-py311/`，继续由 `dev.py` 按系统和 Python 版本选择环境；保留 Windows、macOS 和 Shell 启停脚本。
- **忽略规则**：`.gitignore` 统一忽略各层级 `node_modules/` 和 `.pytest_cache/`；`.dockerignore` 补齐 `.venv-*`、pytest 缓存及各层级 Node 依赖，避免本地环境被上传到构建上下文或复制进镜像。
- **影响范围**：仅清理可重建的环境、遗留 PPT 依赖与缓存；账户数据库、环境配置、业务代码、前端依赖及构建产物均保留。缓存可能在运行中再次生成。
- **开发说明**：Python 环境按平台独立维护；切换系统时不要共用前端安装产物，必要时在 `frontend/` 执行 `npm ci` 重建。
- **清理验收**：Mac 后端核心依赖可导入，后端健康接口返回正常，前端返回 HTTP 200；未改动业务逻辑，本次未重复运行完整测试。

## [功能] - 2026-09-12 每日盈亏、登录刷新与全账户 AI 分析完善

### 类型：✨新增 / 🐛修复 / ⚡优化

- **每日盈亏**：总览「今日涨跌」旁新增入口，支持近 30 天、90 天、一年；桌面表格、手机列表与隐私打码。新表 `dailypnl` 按 UTC 日记录累计持仓收益差额，包含已实现收益和分红，排除入出金与汇兑变动；缺基准、缺价格或成本、行情过期、账本口径变化时显示原因，不伪造历史收益。
- **自动刷新**：登录或恢复已登录页面时共享一次行情、汇率和盈亏刷新任务，支持失败提示与重试。后台全量任务同时记录每日盈亏；Fly 配置为北京时间 07:55 每日刷新，启动时刷新，并保留一个运行实例。线上部署尚未完成，需有效 Fly.io 登录态及发布后核验，不能将配置完成等同于线上已生效。
- **盈亏与隔离修复**：缺少现价不再计算为全额亏损，清仓持仓不再计入当前市值；自动化记录补充用户归属并按用户过滤，部分刷新失败不再显示为全部成功。
- **资产走势**：支持最大、1 年、半年、3 个月、1 个月、1 周，首次默认半年，按用户记忆选择；过滤无效和未来日期，处理空区间、单点及乱序请求，优化移动端选择器布局。
- **全账户 AI**：自动使用用户默认 Provider、模型和 Key，保留手动覆盖；显示输入数据时点及币种，新任务状态与旧成功摘要分开。补充无有效资产、上下文超限、重复提交和失败重试处理，行动项去重并在可靠识别时关联持仓。
- **报告与界面**：新组合报告采用固定八节结构、三条摘要、持仓建议表及行动清单，规范币种、精度、事实与未知的表达；摘要渲染 Markdown，拓宽完整报告阅读区域，隐私模式折叠摘要。移除首页顶部重复的「AI 分析全部账户」蓝色按钮，保留投研页面和摘要卡片入口。
- **数据兼容**：启动时创建日盈亏表并给旧 `automationrun` 表补充 `user_id`；备份 v2 包含日盈亏及资产快照，兼容旧格式，恢复后重新建立计算基准。
- **验证与说明**：功能开发阶段后端全量 303 项测试通过，前端生产构建通过（仍有大包体积提示），模拟 API 的桌面及手机浏览器验收通过；后续投研变更的相关 55 项测试通过。未进行真实付费 AI 调用。详见 [每日盈亏与组合分析](docs/daily-pnl-and-portfolio-analysis.md)、[组合报告 Prompt](docs/portfolio-report-prompt.md)。


## [UI] - 2026-06-29 登录页隐私修复与移动端布局优化

### 类型：🐛修复 / ⚡优化

- **改了什么**：
  - **移除登录页模拟持仓数据**：删除 `ProductPreview` 组件（含模拟总资产金额、资产配置比例、笔记条目），替换为 `FeatureHighlights`（四格功能亮点卡片），不再展示任何持仓相关数字。
  - **移动端布局优先**：登录/注册卡片在小屏（xs）通过 Ant Design Col `order` 属性提升至首位，功能介绍区排在下方；桌面端（md+）恢复左右并列布局。
  - **清理无用 import**：移除 `FundOutlined`、`SwapOutlined`、`ReadOutlined`、`RiseOutlined`、`SafetyOutlined` 等不再使用的图标引用。
- **为什么**：登录页展示模拟持仓数字会被误解为真实数据泄露，且移动端用户需要第一眼看到登录表单而非产品介绍。
- **影响范围**：`frontend/src/pages/Login.jsx`。
- **注意事项**：无破坏性变更，仅 UI 调整；`npm run build` 通过。

## [Phase 3 / v3.1-v3.3] - 2026-06-28

### ✨新增 — v3.1 定时自动刷新

- **AutomationRun 模型**：每次自动/手动全量刷新任务的执行日志（状态、用户数、行情更新数、快照数、错误信息）。
- **automation_service.py**：纯函数服务层，支持全量刷新（所有用户）和单用户刷新，解耦 HTTP 层，可被调度器和 API 共用。
- **scheduler.py**：asyncio 轻量调度器，FastAPI lifespan 启动/关闭；支持 `AUTO_REFRESH_TIME`、`AUTO_REFRESH_INTERVAL_HOURS`、`AUTO_REFRESH_TIMEZONE`、`AUTO_REFRESH_ON_STARTUP` 配置。
- **GET /api/automation/status**：返回配置和最近一次运行结果。
- **POST /api/automation/run-now**：手动触发单用户刷新，带进程内锁防并发。
- **GET /api/automation/runs**：最近 20 次任务记录。
- **Dashboard** 新增「自动刷新状态」卡片：显示启用状态、计划时间、最近运行结果；提供「立即运行」入口。

### ✨新增 — v3.2 站内提醒系统

- **AlertRule 模型**：提醒规则（price_above/below、day_change_pct、allocation_above/below、price_stale、refresh_failed），支持关联持仓或标的代码。
- **AlertEvent 模型**：触发的提醒事件，严重度分 info/warning/critical，状态 unread/read/dismissed。
- **alert_service.py**：评估逻辑，支持 8 种提醒类型，当天同规则去重，不重复刷屏。
- **routers/alerts.py**：规则 CRUD + 事件列表/标记/忽略/全部已读/手动评估，全部用户隔离。
- **Alerts.jsx**：新提醒页面，两 Tab（事件/规则），规则支持持仓下拉关联，事件支持标记已读/忽略。
- **导航**：顶部菜单新增「提醒」入口。
- **Dashboard** 未读提醒摘要卡片：展示最近 3 条未读，链接到提醒页面。

### ✨新增 — v3.3 PostgreSQL 可选支持

- `database.py` 新增 `_table_exists()` / `_column_exists()` 工具函数，兼容 SQLite（PRAGMA）和 PostgreSQL（information_schema）。
- `_migrate_add_user_id()` 不再只对 SQLite 运行，两种数据库均可执行列补充迁移。
- `requirements.txt` 新增 `psycopg2-binary>=2.9`（可选，仅 PG 部署时需要）。
- 新模型（AutomationRun、AlertRule、AlertEvent）由 `SQLModel.metadata.create_all` 自动建表，SQLite 和 PG 均适用。

### ✨新增 — 配置项

- `AUTO_REFRESH_ENABLED`、`AUTO_REFRESH_TIME`、`AUTO_REFRESH_INTERVAL_HOURS`、`AUTO_REFRESH_TIMEZONE`、`AUTO_REFRESH_ON_STARTUP`
- `ALERTS_ENABLED`

### 📝文档

- README.md / README.zh-CN.md 更新功能表、配置表、路线图、PostgreSQL 部署说明。

### 🐛修复

- alert_service.py 函数返回注解改用 `Optional[T]`，兼容 Python 3.9。

## [新增] - 2026-06-28 研究闭环：AI 报告跟踪 / 决策日志 / 持仓研究摘要

### 类型：✨新增

- **改了什么**：
  - **AI 报告结构化输出**：`research_prompt_builder.py` 在所有报告 prompt 的 Execution Requirements 区块追加「研究闭环输出要求」，要求 AI 必须输出六个固定章节——结论摘要、核心假设、主要风险、待验证问题、跟踪指标、行动项；行动项必须使用清单列表；报告必须标注数据时点；不确定信息必须标注假设或待验证；不得包装成确定性建议。中英文报告使用对应语言标题结构（英文为 Summary / Core Assumptions / Key Risks / Questions to Verify / Tracking Metrics / Action Items）。
  - **Note 模型升级为投资决策日志**：Note 新增字段 `related_holding_id`、`source_report_id`、`symbol`、`note_type`（thesis/risk/review/action/observation/general）、`status`（active/resolved/invalidated/archived）、`tags`（逗号分隔）；旧数据自动迁移，默认 note_type=general / status=active；`NoteCreate` / `NoteUpdate` 同步扩展；`_migrate_add_user_id` 补足 note 表新列。
  - **Notes API 升级**：`GET /api/notes` 支持按 symbol、note_type、status、related_holding_id、source_report_id、keyword（标题+内容模糊）筛选；create/update 新增字段；校验 related_holding_id / source_report_id 属于当前用户，不合法返回 404；用户隔离不变。
  - **AI 报告生成跟踪事项**：新增 `POST /api/research/reports/{report_id}/tracking-notes`；解析报告 Markdown 中的「行动项」或「Action Items」章节（支持 `#`、`##`、`###` 标题，支持 `-`/`*`/`+`/有序列表行）；每条行动项创建一条 note_type=action 的 Note，携带 source_report_id、related_holding_id、symbol（优先取 report.symbol，否则从 related holding 取）；重复调用返回已有记录（reused=true），不重复创建；无 report_md 或无行动项章节返回 400。
  - **持仓研究摘要**：新增 `GET /api/holdings/{holding_id}/research-brief`；按 related_holding_id 或 symbol 双向匹配返回当前用户的 notes（最多 20 条，按 updated_at 倒序）和 reports（最多 10 条）；严格用户隔离。
  - **Notes 页面改造**：Notes.jsx 重写为投资决策日志，新增筛选栏（关键词、symbol、类型、状态）、类型/状态 Tag 展示、tags 展示、来源报告标识；创建/编辑 Modal 增加 note_type、status、symbol、tags 字段；支持读取 URL query（?symbol=AAPL、?source_report_id=12、?note_type=action）并初始化筛选；保留自由文本笔记能力。
  - **Research 页面**：ReportDetail 在报告完成且有内容时展示「生成跟踪事项」按钮，点击调用 tracking-notes 接口，成功后提示生成数量并附「前往查看」链接（带 source_report_id 过滤跳转 /notes）；重复调用时提示「已存在跟踪事项」。
  - **PlatformDetail 持仓研究记录**：持仓表格操作列新增书本图标按钮，点击打开 Drawer，展示该持仓相关 notes（按类型分组：买入逻辑、行动项、风险点、复盘、观察、笔记）和 AI 报告列表；Drawer footer 提供「查看全部相关笔记」和「去投研工作台」快捷跳转。
  - **API 层**：`listNotes(params)` 支持筛选参数；新增 `generateTrackingNotes(reportId)`、`getHoldingResearchBrief(holdingId)`。
  - **测试**：新增 `backend/tests/test_notes_extended.py`（13 个测试，覆盖新字段 CRUD、五种筛选维度、用户隔离、related_holding 越权拒绝）和 `backend/tests/test_research_tracking.py`（12 个测试，覆盖中英文行动项提取、无 report_md/无行动项的 400、重复调用、symbol 来源逻辑、research brief 基础/symbol 匹配/用户隔离、prompt 六章节验证、清单列表要求）。全套 152 个测试通过。
- **为什么**：对应 `6_28_advice.md` 第二阶段：让 AI 报告结论沉淀为可跟踪的行动项，让笔记成为关联标的和持仓的投资决策日志，让持仓页能直接看到 thesis / 风险 / 复盘记录，形成「研究→报告→跟踪→复盘」完整闭环。
- **影响范围**：`backend/models.py`（Note 表+Schema）、`backend/database.py`（migration）、`backend/research_prompt_builder.py`、`backend/routers/notes.py`（重写）、`backend/routers/research.py`（新增接口）、`backend/routers/holdings.py`（新增接口）；新增 `backend/tests/test_notes_extended.py`、`backend/tests/test_research_tracking.py`；`frontend/src/api/index.js`、`frontend/src/pages/Notes.jsx`（重写）、`frontend/src/pages/Research.jsx`、`frontend/src/pages/PlatformDetail.jsx`。
- **注意事项**：
  - 无破坏性变更，Note 老数据 note_type=general / status=active，自动兼容。
  - `source_report_id` 外键指向 `researchreport` 表，仅逻辑关联，删除报告时 notes 的 source_report_id 不级联清空（SQLite 不强制 FK）。
  - Notes 页面 URL query 驱动筛选：从 Research 或 PlatformDetail 跳转时会自动带上对应参数。
  - 已验证：后端 pytest 152/152 通过，前端 `npm run build` 通过。

## [新增] - 2026-06-28 交易筛选 / Dashboard 归因 / CSV 导入

### 类型：✨新增

- **改了什么**：
  - **交易筛选**：`GET /api/transactions` 新增查询参数 `action`、`currency`、`keyword`（模糊匹配 name/symbol/note）、`date_from`、`date_to`；前端交易页筛选栏支持关键词输入、平台/类型/币种下拉、日期范围选择、查询 / 重置按钮，表格上方显示"共 N 条交易"；后端基于 SQLAlchemy `or_` 做模糊搜索，不在前端假筛选。
  - **Dashboard 归因**：`GET /api/summary` 新增三个字段——`top_movers`（今日涨跌贡献前 5，按 display_change 绝对值排序，仅含 open 持仓且有昨收/现价）、`return_breakdown`（未实现盈亏/已实现盈亏/分红利息/总收益，均按显示货币折算）、`data_freshness`（有价格持仓数、过期/缺失持仓数、stale_items 最多 5 条，仅统计 open 持仓，判定阈值 24 小时）；前端 Dashboard 插入"今日归因 / 数据状态"卡片，展示 Top movers（带涨跌额和涨跌%，颜色跟随 colorScheme）、收益组成 4 个数值、行情状态（过期持仓清单），兼容隐私打码。
  - **标准 CSV 导入**：新增 `POST /api/transactions/import/preview`（解析校验，不写库，返回逐行结果，最多展示前 100 行）和 `POST /api/transactions/import/commit`（全部有效则导入，有错误则返回 400 带 preview 结构，不导入任何一行）；CSV 字段：`date,action,name,symbol,platform,currency,quantity,price,fee,amount,note`；UTF-8-BOM 兼容；平台名必须精确匹配当前用户已有平台，buy/sell/dividend 同步 derived 持仓；前端交易页新增"导入 CSV"按钮，弹窗含格式说明、模板下载、Dragger 上传、逐行 preview 表格（错误行红色）、仅全部有效时可点确认导入。
  - **依赖**：后端新增 `python-multipart`（multipart/form-data 上传支持，已写入 requirements.txt）。
  - **测试**：新增 `backend/tests/test_transactions_filter_import.py`（18 个测试，覆盖筛选、CSV preview/commit、BOM、持仓同步）和 `backend/tests/test_summary_extended.py`（13 个测试，覆盖 top_movers 排序/截断/closed 排除、return_breakdown、data_freshness 时间阈值/截断/closed 排除）。全套 127 个测试通过。
- **为什么**：对应 `6_28_advice.md` 第一阶段：导入能力降低录入门槛，Dashboard 归因让用户知道"发生了什么"，交易筛选让流水账本从"记录"升级为"可查询的数据库"。
- **影响范围**：`backend/routers/transactions.py`、`backend/routers/summary.py`、`backend/requirements.txt`；新增 `backend/tests/test_transactions_filter_import.py`、`backend/tests/test_summary_extended.py`；`frontend/src/api/index.js`、`frontend/src/pages/Transactions.jsx`、`frontend/src/pages/Dashboard.jsx`。
- **注意事项**：
  - `python-multipart` 新增依赖：若手动管理虚拟环境，需 `pip install python-multipart`；`dev.py start` 会自动安装。
  - 无数据库结构变更，重启即生效。
  - CSV 导入仅支持标准模板格式，暂不兼容富途 / IBKR / 老虎等券商导出格式（列入后续路线图）。
  - 已验证：后端 pytest 127/127 通过，前端 `npm run build` 通过。

## [新增] - 2026-06-27 认证系统升级：邮箱验证、找回密码、旧 Token 失效与限流

### 类型：✨新增 / 💥破坏性变更（注册字段）

- **改了什么**：
  - **User 模型**：新增 `email_normalized`（唯一性用）、`email_verified`、`email_verified_at`、`password_changed_at`、`last_login_at`、`status`（active/disabled）字段；新增 `AuthToken` 表（统一存储邮箱验证和密码重置 token 的 sha256 哈希）。
  - **注册**：`email` 改为必填；username 加正则校验（3–32 位字母/数字/下划线/短横线）；密码最少 8 位；注册后自动发送邮箱验证邮件；`email_normalized` 唯一约束在应用层校验。
  - **新接口**：`POST /api/auth/resend-verification`（重发验证邮件，需登录，限流 3次/小时）；`POST /api/auth/verify-email`（验证邮箱 token）；`POST /api/auth/forgot-password`（防枚举，统一返回同样响应，限流 5次/小时）；`POST /api/auth/reset-password`（重置密码，token 有效期 30 分钟）。
  - **JWT 旧 token 失效**：`create_access_token` 加入 `iat`；`get_current_user` 检查 `iat < password_changed_at` 或 `status != active` 时返回 401，使 `change-password` 和 `reset-password` 后旧 JWT 立即作废。
  - **进程内限流**：新增 `rate_limit.py`，滑动窗口计数，不依赖 Redis；覆盖注册、登录、重发验证、忘记密码。
  - **邮件服务**：新增 `email_service.py`；`EMAIL_ENABLED=false`（默认）时打印验证链接到控制台方便本地开发，`true` 时通过 SMTP 发送；生产日志不打印 token 明文。
  - **生产配置检查**：`ENV=production` 时启动检查 `SECRET_KEY`/`APP_BASE_URL`/SMTP 配置完整性，缺失则 `sys.exit(1)`。
  - **前端**：注册表单 email 改必填、密码改 8 位下限；Login 页新增"忘记密码"表单（防枚举统一提示）和"重置密码"表单（从 URL `?token=` 读取）；App.jsx 已登录但邮箱未验证时显示不阻塞的顶部 Alert + "重新发送验证邮件"按钮；已登录时处理 `/verify-email?token=` 链接。
  - **测试**：新增 `backend/tests/test_auth.py`，覆盖 17 个场景（注册校验、邮箱验证、防枚举、token 失效、disabled 用户、限流核心）；全套 68 个测试通过。
- **为什么**：项目已公开开放注册，需要邮箱验证闭环防止垃圾账号；密码修改/重置后旧 JWT 立即失效是基本安全要求；找回密码是必要的用户体验；生产配置检查避免上线后忘记设 SECRET_KEY。
- **影响范围**：`backend/models.py`、`backend/auth.py`、`backend/routers/auth.py`、`backend/database.py`（迁移补列）、`backend/config.py`、新增 `backend/email_service.py`、新增 `backend/rate_limit.py`、`backend/main.py`、新增 `backend/tests/test_auth.py`、`backend/.env.example`；前端 `frontend/src/api/index.js`、`frontend/src/pages/Login.jsx`、`frontend/src/App.jsx`。
- **注意事项**：
  - **注册字段破坏性变更**：`email` 改为必填，现有前端客户端若依赖旧接口（email 为可选）需同步更新。
  - 老库无需手动迁移，`init_db()` 启动时自动给 `user` 表补 6 个新列（additive/幂等）；`AuthToken` 表自动建。
  - **本地开发验证邮箱**：`EMAIL_ENABLED=false` 时，注册后在终端看 `[DEV EMAIL]` 打印的链接，复制到浏览器即可。
  - **Fly.io 上线前**需 `fly secrets set ENV=production SECRET_KEY=<random> APP_BASE_URL=https://tsfinancialsystem.fly.dev`，如需真实邮件还需配置 `EMAIL_ENABLED=true SMTP_HOST=... SMTP_USERNAME=... SMTP_PASSWORD=...`。
  - 后端 `pytest` 68/68 通过；前端 `npm run build` 通过。

## [优化] - 2026-06-27 GitHub README、部署配置与资产驾驶舱布局
### 类型：📝文档 / ⚡优化 / 🐛修复
- **改了什么**：重写 GitHub README，新增英文主 README 与中文 `README.zh-CN.md`，顶部加入语言切换、线上站点 `https://tsfinancialsystem.fly.dev/`、项目截图、功能亮点、部署说明和路线图；补充 `backend/.env.example` 中的 AI provider 与汇率缓存配置；修正 DeepSeek 未配置时的错误提示，明确本地用 `backend/.env`、Fly.io 生产环境用 `fly secrets set`；汇率接口改为首次/过期自动刷新，避免长期显示默认 `7.2`；前端总览页重排为资产驾驶舱，新增现金占比、股票/ETF 占比、最大平台、累计收益率卡片，并将总资产走势提前；平台管理页改为“资产账户”页，新增账户卡片区和账户明细表；顶栏导航改为“总览 / 资产 / 交易 / 投研 / 笔记”。
- **为什么**：让 GitHub 首页更直观，访问者能立刻看到线上 Demo、截图、功能价值和中英文介绍；解决 Fly.io 上使用 DeepSeek 时环境变量未配置但错误提示误导的问题；让汇率展示更接近实时缓存逻辑；把产品布局从“后台管理表格”调整为更适合日常查看的个人资产驾驶舱。
- **影响范围**：`README.md`、`README.zh-CN.md`、`backend/.env.example`、`backend/research_service.py`、`backend/routers/fx.py`、`backend/tests/test_fx.py`、`frontend/src/App.jsx`、`frontend/src/pages/Dashboard.jsx`、`frontend/src/pages/Platforms.jsx`。
- **注意事项**：本地改动尚未推送 GitHub、也尚未部署到 Fly.io；线上生效需要先配置 `fly secrets set DEEPSEEK_API_KEY="..." AI_PROVIDER="deepseek"`，再执行 `fly deploy`。已验证：后端 `pytest` 通过，前端 `npm run build` 通过；Vite 仍有原有大 chunk 提示，不影响运行。

## [新增] - 2026-06-26 AI 投研工作台
### 类型：✨新增
- **改了什么**：新增投研工作台模块，接入 AI Berkshire 风格投研模板与本地 vendored skill 资源；支持生成单公司研究、投资委员会讨论、买入前检查、段永平提问、财报复盘、行业研究、组合复盘、新闻脉冲、投资 thesis 跟踪等报告；支持关联当前持仓、自动带入平台/币种/数量/成本/市值/盈亏等上下文；新增手动 prompt 生成、AI 直接生成、报告列表、报告详情、编辑、删除、刷新状态、取消任务、来源引用与免责声明；AI provider 抽象支持 GPT、DeepSeek、GLM、Claude，并保存 provider、model、prompt、skill_md、input_context、report_language、sources 等可复盘字段。
- **为什么**：把“资产记录”扩展到“投资研究闭环”，让持仓数据可以直接进入研究模板，减少复制粘贴和空白 prompt，形成从资产、交易、笔记到投研报告的工作流。
- **影响范围**：后端新增/更新 `ai_client.py`、`research_service.py`、`research_prompt_builder.py`、`research_templates.py`、`ai_berkshire_loader.py`、`routers/research.py`、`research_assets/ai_berkshire/`、`models.py`、`routers/backup.py`；前端新增/更新 `pages/Research.jsx`、`api/index.js`、`App.jsx`；测试覆盖 `backend/tests/test_research.py`。
- **注意事项**：使用 AI 直接生成报告需要在本地 `.env` 或生产环境 secrets 中配置对应 provider API key，例如 `OPENAI_API_KEY`、`DEEPSEEK_API_KEY`、`GLM_API_KEY`、`ANTHROPIC_API_KEY`；AI 生成内容仅用于投研记录，不构成投资建议。已通过 mock AI 的后端测试验证核心流程。

## [新增] - 2026-06-16 交易驱动持仓（前端 UX · Plan 2）
### 类型：✨新增
- **改了什么**：新建资产支持「按交易记录」（记一笔买入自动建 derived 持仓）/「直接手填」两种模式；derived 持仓数量/成本只读并标「流水」🔗、编辑禁用、不可直接删除；持仓表新增「已实现」列、清仓持仓默认隐藏（开关可显示并标「已清仓」）、卖超显示「数量异常」；总览顶部「累计盈亏」升级为「总收益」并悬浮拆分 未实现/已实现/分红；交易页文案改为说明会驱动持仓、保存后提示已同步；平台展开行标记 derived 持仓。
- **为什么**：把 Plan 1 的后端能力暴露给用户，让"交易→持仓"闭环可用。
- **影响范围**：前端 新增 `src/holdings.js`；`constants.js`、`pages/PlatformDetail.jsx`、`pages/Platforms.jsx`、`pages/Transactions.jsx`、`pages/Dashboard.jsx`。
- **注意事项**：无后端改动；无新依赖。前端无单测框架，验证为 `npm run build` + 浏览器手动冒烟。

## [新增] - 2026-06-15 交易驱动持仓（后端引擎）
### 类型：✨新增
- **改了什么**：derived(交易驱动)/manual(手填)混合持仓；买/卖流水自动驱动持仓数量与移动加权成本；卖出结转已实现盈亏；分红计入已实现收益；清仓持仓置 closed 并默认隐藏；总览新增 已实现盈亏/分红收入/总收益；备份导出导入往返保真且兼容旧备份。
- **为什么**：此前交易流水与持仓是两本账、需双重录入，且盈亏用单一成本价不准；让交易成为唯一事实来源，使数量与盈亏可信。
- **影响范围**：后端 `models.py`、`database.py`（迁移补列）、新增 `position.py`、`routers/transactions.py`、`routers/holdings.py`、`routers/summary.py`、`routers/backup.py`；新增 `backend/tests/`（pytest 测试基础设施 + 用例）。
- **注意事项**：重启后端自动迁移补列（additive、幂等），**存量手填持仓行为与数字不变**；derived 持仓数量/成本只读，需通过交易记录修改；**已知小限制**：经 API 直接修改某条已绑定 derived 持仓的交易的 symbol/platform 不会自动改绑到新持仓（前端将限制此操作，列为 Plan 2 / 后续跟进）；前端 UX 在 Plan 2 实现。

## [修复] - 2026-06-14 隐私模式漏打码
### 类型：🐛修复
- **改了什么**：隐私模式开启后仍显示金额的几处补齐打码：①总览「人民币/美元资产」原用 antd `<Statistic>` 不经过 fmt → 改为 fmt 渲染；②饼图悬浮提示的金额 `{c}` → 改函数格式化按隐私打码；③切换隐私时给内容区加 key 强制当前页重渲染，避免 antd 表格渲染优化导致偶发不刷新。
- **为什么**：`<Statistic>` 和 echarts tooltip 不走 fmt，绕过了打码逻辑。
- **影响范围**：前端 `Dashboard.jsx`、`App.jsx`
- **注意事项**：build 通过。

## [新增] - 2026-06-14 体验增强：隐私/深色/改密码/自动刷新
### 类型：✨新增
- **改了什么**：右上角用户菜单新增 4 项体验功能：
  1. **隐私模式**：一键把所有金额显示为 `****`（含走势图坐标轴），手机/公共场合/截图时用。状态本地记忆。
  2. **深色模式**：整站切换 antd 深色主题（含登录页）。状态本地记忆。
  3. **修改密码**：界面内改密码（校验原密码 + 两次确认），不用再走 CLI。
  4. **进总览自动刷新**：开启后每次进总览自动更新一次行情。状态本地记忆。
- **为什么**：提升日常使用体验，补齐「界面内改密码」的账号闭环。
- **影响范围**：
  - 后端：`routers/auth.py` 加 `POST /api/auth/change-password`；`models.py` 加 `PasswordChange`
  - 前端：`App.jsx`（4 个开关 + 改密码弹窗 + ConfigProvider 主题）、`constants.js`（隐私 fmt 打码 + isMasked）、`Dashboard.jsx`（自动刷新 + 图表打码）、`api/index.js`
- **注意事项**：
  - 隐私模式只影响「显示」，不改数据；靠 localStorage 记忆，换浏览器/清缓存会重置。
  - 已验证：前端 build 通过；改密码（原密码错→400、改成功→200、旧密码登录→401、新密码→200）。

## [新增] - 2026-06-14 五大功能批量上线
### 类型：✨新增
- **改了什么**：一次性补齐 5 个功能：
  1. **盈亏分析**：用已填的成本价算「累计盈亏」。总览顶部新增累计盈亏额+%，平台管理展开行、平台详情列表新增「成本/盈亏」列（红盈绿亏）。仅统计填了成本价的资产。
  2. **总资产走势图**：净值快照改为每人每天一条，总览新增折线图（默认近 180 天，¥/$ 跟随切换）。
  3. **资产配置占比**：总览新增「类型占比」饼图（股/基/债/加密/现金），与原「平台占比」并列。
  4. **数据备份导入/导出**：右上角用户菜单「导出备份」下载整账 JSON；「导入备份」覆盖式恢复（强确认 + 不可撤销提示）。
  5. **交易记录**：新增顶部菜单「交易记录」，独立流水账本（买入/卖出/分红/入金/出金/其它），可增删改，按平台筛选。**不自动改持仓**，仅作记录。
- **为什么**：把已采集但没用上的数据（成本价、净值快照）变现；补齐资产管理核心视图与数据安全。
- **影响范围**：
  - 后端：`models.py`（Snapshot 加 user_id/day；新增 Transaction 表 + schema；cost_basis/profit 助手）；`database.py`（snapshot 迁移补列）；`summary.py`（累计盈亏 + by_type + 每日快照 upsert）；新增 `routers/snapshots.py`/`transactions.py`/`backup.py`；`main.py` 挂载
  - 前端：`Dashboard.jsx`（盈亏/走势/类型饼图）、`PlatformDetail.jsx`+`Platforms.jsx`（盈亏列）、新增 `Transactions.jsx`、`App.jsx`（交易菜单 + 备份导入导出）、`api/index.js`、`constants.js`
- **注意事项**：
  - **重启后端**生效（`init_db()` 自动给 snapshot 补 user_id/day 列、建 transaction 表）。
  - 盈亏需要资产填了「成本价」且行情已刷新（无现价时市值记 0）。
  - 走势图需累计 ≥2 天数据；每天打开总览自动记一个点。
  - 「导入备份」是**覆盖式**：会清空当前账号全部数据再按备份重建，操作前先导出。
  - 已端到端验证：盈亏(1500/500/50%)、快照、交易 CRUD、备份导入导出往返均通过。

## [新增] - 2026-06-14 多用户登录（阶段1）
### 类型：✨新增
- **改了什么**：接入多用户登录系统。①打开应用先登录/注册（开放自助注册）；②数据按用户隔离——每人只能看到自己的平台/资产/心得；③登录用 JWT token，有效期 7 天；④密钥/CORS/注册开关全部走 `.env`，代码可安全开源；⑤忘记密码用 CLI 兜底：`python dev.py reset-password <用户名> [新密码]`、`python dev.py list-users`。
- **为什么**：为开源 + 上云 + 手机访问做准备；多人各自管理各自资产。
- **影响范围**：
  - 后端：新增 `config.py`/`auth.py`/`routers/auth.py`/`manage.py`；`models.py`（新增 User 表，platform/holding/note 加 user_id）；`database.py`（迁移：给旧表补 user_id 列）；`main.py`（挂 auth 路由 + CORS 走配置）；platforms/holdings/notes/summary/fx 全部加鉴权并按 user_id 过滤；requirements 加 `python-jose`/`bcrypt`/`python-dotenv`
  - 前端：新增 `pages/Login.jsx`；`api/index.js`（token 拦截器 + 认证接口）；`App.jsx`（登录守卫 + 顶栏用户名/登出）
  - 新增 `.env.example`，`.gitignore` 忽略 `.env`
- **注意事项**：
  - **重启后端**生效（`init_db()` 会自动建 user 表 + 给旧表补列，无需手动迁移）。
  - **第一个注册的账号**会自动认领你现有的全部数据（已验证：总额 ¥600,721.32 完整）。所以**首次请你自己先注册**，别让别人抢先。
  - 本地 `.env` 已生成（含随机 SECRET_KEY）；上云前务必在服务器设置固定 SECRET_KEY 并把 CORS_ORIGINS 收紧。
  - 阶段2（邮箱找回密码）、阶段3（HTTPS/上云部署）尚未做。

## [新增] - 2026-06-14
### 类型：✨新增
- **改了什么**：①平台管理页升级：每个平台可展开看下属资产（名称/现价/市值/仓位比例），新增「总额」列，支持 ¥/$ 切换；仓位比例只在本平台内计算，混合币种统一折算后再算占比。②顶部菜单新增「投资心得」，纯文本备忘录，可自由记录/编辑/删除投资语录与笔记。
- **为什么**：平台管理页原来只有平台名+备注，看不到各平台真实持仓与占比；另需一个地方沉淀投资心得。
- **影响范围**：
  - 前端：`pages/Platforms.jsx`（重写）、新增 `pages/Notes.jsx`、`App.jsx`（菜单+路由）、`api/index.js`（notes 接口）
  - 后端：`models.py`（新增 Note 表 + schema）、新增 `routers/notes.py`、`main.py`（挂载路由）
- **注意事项**：后端**新增了 `note` 表**——重启后端时 `init_db()` 会自动建表，无需手动迁移；不影响现有 platform/holding/data.db 数据。前端已 `vite build` 通过。

## [修复] - 2026-06-14
### 类型：🐛修复
- **改了什么**：重建后端虚拟环境 `backend/.venv`（坏的旧环境备份为 `backend/.venv_broken_mac`）
- **为什么**：旧 `.venv` 的 `pyvenv.cfg` 指向 macOS 路径（从 Mac 拷过来的），Windows 上无法启动 → 后端起不来 → 前端「加载汇总失败：status code 500」
- **影响范围**：仅 `backend/.venv`；数据库 `data.db`、业务代码均未改动，资产记录无损（总额 ¥600,721.32）
- **注意事项**：用系统 Python 3.11.9 重建并装好依赖；确认无误后可删除备份目录 `backend/.venv_broken_mac`

## [0.1.0] - 2026-06-14
### 类型：📝文档
- **改了什么**：新增 `CHANGELOG.md`（本文件）与 `ARCHITECTURE.md`（工程结构总览）
- **为什么**：记录每次迭代内容，并让后续开发能快速读懂整体框架
- **影响范围**：仅新增两个根目录文档，不影响代码与数据
- **注意事项**：无

## [0.1.0] - 起始版本
### 类型：✨新增
- **改了什么**：个人资产管理平台 MVP：平台管理、资产持仓管理、实时行情/汇率刷新、总资产与今日涨跌汇总、¥/$ 币种切换
- **为什么**：按平台 + 币种统一管理多类资产（股票/基金/债券/加密/现金）
- **影响范围**：backend（FastAPI + SQLite + akshare）、frontend（React + Vite + Ant Design）
- **注意事项**：首次运行需建后端虚拟环境并装依赖、前端 npm install（见 README）
