# 首页全账户 AI 问答（Portfolio Chat）设计

日期：2026-11-13
状态：已实现（2026-11-13）；2026-11-27 增补交易流水与操作回顾，2026-11-29 修复目标价解析与中文名匹配

## 意图与原因

首页「投资总览」当前的「全账户 AI 分析」只展示最近一份全账户报告的摘要，追问问答绑定在那份报告的生成时点与输入快照上。用户希望直接在这里提问（例如「我的 NVDA 在所有账户里一共多少股、总成本多少」「按当前价，META 总浮盈多少」），由 AI 用全部账户的实时数据简短作答，并能联网查新闻。

核心要求：
- 简短直接：先给数字/结论，1–4 句。
- 数字可信：跨账户股数、成本、市值、盈亏由后端精确汇总，模型只负责措辞。
- 价格来自项目自己的行情接口，不靠 AI 从网页摘二手价。
- 聊天为主，右上角保留「查看完整报告」与「重新分析」入口。
- 每个用户一条持续会话，历史入库，可一键清空。

## 目标 / 非目标

目标：
1. 首页卡片内嵌聊天：提问、流式轮询、停止、失败重试、清空历史。
2. 每次提问重建实时上下文：按需刷新行情、精确聚合、附上现有账户摘要与持仓明细。
3. 联网检索只用于新闻/事件/背景，并标注来源与时间。
4. 复用现有 BYOK、模型路由、后台线程/轮询、用量统计。

非目标：
- 不做模型工具调用循环（方案 B）。
- 不改动现有报告内追问（research_chat）。
- 不做逐 token 流式输出；沿用 2.5 秒轮询。
- 不做按账户区分的多条会话。
- 不自动生成投资指令或收益承诺。

反目标（即使能跑也算失败）：
- 模型自行相加股数/成本导致数字错误。
- 用网页价格冒充实时行情。
- 清空历史后旧任务仍在后台写回消息。

## 约束

- 后端 FastAPI + SQLModel，SQLite/PostgreSQL 双兼容；新表由 `SQLModel.metadata.create_all` 创建，无需迁移。
- 前端 React + Ant Design，沿用 `ReportChat` 的交互模式。
- Provider 仅 gpt / deepseek；DeepSeek 联网走独立 Search API，GPT 走服务端 `web_search_preview`。
- 已有 `price_provider.fetch_quote(market, symbol)` 与腾讯行情主源、akshare 兜底、CoinGecko/基金净值。
- 汇率口径与 `/api/summary`、`portfolio_context` 一致（USD/CNY + HKD 7.8 联系汇率估算）。

## 方案与取舍

**A. 每次提问重建实时上下文，单次模型调用（选定）**
后端识别问题中的标的 → 只刷新这些标的行情（新鲜则跳过）→ Python 精确聚合「按标的全账户合计」→ 拼上 compact 账户上下文与近期对话 → 一次调用模型。联网检索按需预取（DeepSeek）或由服务端工具完成（GPT）。

- 优点：数字准确、一次调用、延迟十秒级、复用最多。
- 代价：prompt 携带整张持仓表（compact 约几千字）；历史过长需压缩（复用确定性压缩策略）。

**B. 模型工具调用循环（未选）**
给模型 `aggregate(symbol)`、`filter_holdings`、`top_by`、`web_search` 等工具。

- 优点：任意组合问题、prompt 短。
- 代价：`ai_client` 目前无工具循环，两条 Provider 路径都要新写；多次调用更慢更贵，预算/取消/超时逻辑翻倍。为「简短查数」不值。

**C. 纯本地解析 + 模板回答（排除）**
正则提代码、后端算数、模板出话，答不了再转模型。

- 优点：即时、免调用费。
- 代价：规则脆弱、不能联网、不能对话，等于维护两套系统。

## 数据链路（A 的关键设计）

1. **标的识别**：用提问文本匹配当前持仓的 `symbol`（大写、边界匹配，长度 ≥2）与 `name`（中文名子串，长度 ≥2）。命中则只刷新这些标的；未命中或提问含「总/全部/所有」则刷新全部可抓价持仓。识别不到具体标的时，仍提供全量上下文，不阻断回答。
2. **行情刷新**：命中持仓中 `manual_value is None` 且有 `symbol` 的记录，若 `price_updated_at` 距现在超过 `PORTFOLIO_CHAT_QUOTE_TTL_SECONDS`（默认 300 秒），调用 `fetch_quote` 写回 `current_price / prev_close / price_updated_at`。单条失败保留旧价，事实块标注「本次刷新失败，使用上次价格（时间）」。
3. **精确聚合**：按 `(market, symbol, currency)` 汇总未清仓持仓：
   - 总股数 = Σ quantity（任一为 None 则标「部分缺失」）
   - 总成本 = Σ cost_basis（任一为 None 则标「部分成本未知」）
   - 均价 = 总成本 / 总股数
   - 最新价与行情时间（取该组最新 `price_updated_at`）
   - 市值 = Σ market_value
   - 未实现盈亏 = Σ profit（缺成本项标「部分未知」）
   - 分账户明细：平台名 → 股数 / 成本 / 市值
   同一代码跨市场（US vs HK）分开；不同币种不跨币种相加。
4. **上下文组成**：`标的全账户合计` + `build_account_context(compact=True)`（账户汇总、集中度、持仓明细、笔记、数据质量说明）+ 最近对话（超长确定性压缩，保留首 2 条与最近 6 条，原始消息仍在库）。
5. **未持仓标的现查行情**：问题里出现当前持仓之外的标的（例如「昨天英伟达收盘价多少钱」）也要能答，价格仍只来自行情接口：
   - 代码识别：字母代码先试美股、再试加密货币；6 位数字试 A 股/场外基金；3–5 位数字试港股。数字后紧跟「年/月/日/点/%」时视为日期或涨跌幅，不作为代码。
   - 中文名/别名：用一次轻量同步模型调用（`ai_client.complete_text`，JSON 输出）解析成 `market + symbol`；结果还要经行情接口验证，取不到行情就丢弃。
   - 行情进入独立的「非持仓行情」事实块：最新价、昨收、行情时间、接口名称，并标注「非持仓，仅市场参考」。模型引用时必须注明非持仓与行情时间；行情时间早于今天时，「最新价」即该交易日收盘价（用于回答「昨天收盘价」），否则用「昨收」。
   - 纯价格问题一旦取到行情，自动跳过联网检索。
6. **联网白名单**：UI 提供「联网」开关，默认开。只有问题包含新闻/事件/公告/财报/业绩/政策/宏观/最新/最近/怎么样/如何/情况/怎么看/前景/估值/分析师/评级/目标价/分红/回购/诉讼/监管/收购/裁员等词时才检索；纯持仓、价格、情景测算和量化追问一律跳过，`search_status = skipped_lookup`。DeepSeek 调 `web_search.run_search`（1–2 条查询），GPT 打开服务端 `web_search_preview`。检索失败/空结果要显式说明，不伪造来源。
7. **数字规则写进 prompt**：数字只能引用事实块；不得自行加减/估算；价格必须带时效状态（实时/最近收盘/可能滞后）与行情时间；美股盘后/周末只能表述为「最近收盘」；缺失值不得补 0；成本与盈亏按原币种，跨币种汇总才用展示币种折算并注明汇率时点。

**情景测算与追问**：
- 目标价类问题（「如果涨到 240 美元一股能赚多少」）由后端 `extract_target_price` 取目标价，`build_scenario_facts` 按标的组计算目标市值、相对总成本盈亏和相对当前市值变化，写入独立「情景测算」事实块；prompt 明确允许模型直接引用该块，不再要求它自行换算。
- 短追问（如「不扣税」）：问题短于 40 字且未提到新标的时，用最近两条用户消息识别标的；当前问题没有目标价时，从最近三条用户消息回溯。
- 只有新闻/事件类问题才联网；量化、情景和追问一律不检索，避免把「不扣税」当成独立搜索词。

**交易流水与操作回顾（2026-11-27 增补）**：
- 触发：问题含买卖/操作词（买入、卖出、加仓、减仓、调仓、交易、操作、定投、复盘、流水、成交等），或「时间词 + 回顾意图（怎么样/表现/干了什么）」且未点名具体标的。「成交量/交易额」等市场数据不算。
- 时间窗一律以「今天」为锚点，今天按 `AUTO_REFRESH_TIMEZONE`（默认 Asia/Shanghai）计算，避免北京时间 0–8 点算错一天。支持：本周/上周、本月/上月、去年、今年/年初至今、半年、过去 N 天/N 周/N 个月（阿拉伯数字与中文数字均可，如「三个月」「两周」）；无时间词默认近 30 天，并在事实块标题里写明窗口。短追问（如「整体评价一下」）沿用上一轮用户消息里的时间窗。
- 生成独立「交易流水」事实块（`build_transaction_facts`）：按 (symbol, 结算币种) 分组，逐动作给笔数/数量/金额/手续费，并逐条列出日期、数量、成交价、金额、账户（每组每动作最多 8 条，更早的只进汇总并注明省略数）；金额口径与现金账本一致（手填 `amount` 优先，否则量×价±费，跨币种乘 `fx_rate`）；缺失标「数量缺失/金额未知」；空窗口显式写「该窗口内没有交易记录」。持仓校准不产生现金流，只给「参考金额（非现金流）」。
- 另给两块后端算好的评价依据：买入金额的 CNY 折算合计（缺汇率/缺金额时不给）、窗口内买入均价 vs 当前持仓最新价的涨跌幅（带行情时间；跨币种结算的组跳过，避免混币种）。
- 评价约束写进 prompt：只能基于上述可核对角度（买入时点与现价差距、加仓对均价的影响、卖出后现价、权重变化、集中度）；不得编造成本/收益率/基准对比；不承诺收益、不写成买卖指令。
- 交易类问题归入 `is_quant`，自动跳过联网检索。

## 后端设计

### 模型（models.py）

```python
class PortfolioChatMessage(SQLModel, table=True):
    """首页全账户问答。每个用户一条持续会话，不绑定报告；可整段清空。"""
    id: Optional[int] = None
    user_id: int                       # FK user.id, index
    role: str = ""                     # user | assistant
    content: str = ""
    status: str = "completed"          # queued/running/completed/failed/cancelled
    request_id: Optional[str] = None   # 幂等键，index
    provider: Optional[str] = None
    model: Optional[str] = None
    provider_response_id: Optional[str] = None
    sources_json: Optional[str] = None
    data_as_of: Optional[str] = None
    used_web_search: bool = False
    search_status: Optional[str] = None   # requested/ok/no_results/failed/skipped_lookup/unsupported_provider/not_requested
    quote_refresh_json: Optional[str] = None
    context_compressed: bool = False
    error_message: Optional[str] = None
    usage_json: Optional[str] = None
    cancelled_at: Optional[datetime] = None
    created_at / updated_at
```

### 上下文模块（新增 portfolio_chat_context.py）

- `collect_referenced_holdings(question, holdings) -> List[Holding]`
- `refresh_quotes(session, holdings) -> Dict`（逐条，失败不抛）
- `build_symbol_facts(holdings, platforms) -> str`（第 3 步的精确聚合，Markdown 事实块）
- `build_chat_context(session, user, question, display_currency) -> ChatContext`（含 `facts_md`、`account_md`、`data_as_of`、`refresh_summary`、`referenced`）

### 提示词（新增 portfolio_chat_prompt.py）

`build_prompt(...)` 输出：角色与「简短直接」要求、数据时点、硬性数字/价格/联网规则、事实块、账户上下文、对话历史（含压缩说明）、检索来源块、用户问题。中文为主。

### 编排（新增 portfolio_chat.py）

仿 `research_chat.py`：

- `list_messages(session, user)`
- `start_question(session, user, question, use_web_search, display_currency, request_id, run_inline=False)`
  - 校验长度 ≤ 2000；`request_id` 幂等；同一用户仅一条 queued/running。
  - 每日提问上限 `PORTFOLIO_CHAT_DAILY_QUESTIONS`（默认 100，按 UTC 当日 user 消息数）。
  - 写入 user 消息 + assistant 消息（queued），后台线程执行。
- `_run_answer(...)`
  - 解析 Key：用户默认 Key（`is_default` 优先）→ 否则 `ALLOW_SYSTEM_AI_FALLBACK` 下用系统 Key；都不可用则 failed，提示「请先配置 AI Key」。
  - 识别标的 → 刷新行情 → 构建上下文 → 决定是否检索 → 组 prompt → `ai_client.start_research` → 轮询 `retrieve_response`（上限 `PORTFOLIO_CHAT_MAX_SECONDS`，默认 300 秒，每 2 秒）。
  - 写入正文、来源、usage、provider/model、data_as_of；取消与失败状态与报告追问一致。
- `cancel_message(session, user, message)`（含 Provider 中断确认）。
- `clear_history(session, user)`：先对活跃线程置取消标记，再删除该用户全部消息；返回删除条数。
- `status(session, user)`：`configured / provider / model / web_search_supported / daily_used / daily_limit / quote_ttl_seconds / suggestions`（建议问题取「我过去一周买了什么」+ 市值前 3 标的，如「NVDA 总股数与总成本」）。

### 路由（新增 routers/portfolio_chat.py，main.py 注册）

```
GET    /api/portfolio-chat/status
GET    /api/portfolio-chat/messages
POST   /api/portfolio-chat/messages        {question, use_web_search, request_id, display_currency}
POST   /api/portfolio-chat/messages/{id}/cancel
DELETE /api/portfolio-chat/messages         # 清空
```

所有接口按 `get_current_user` 隔离；取消/清空只影响本人。

## 前端设计

### API（api/index.js）

`getPortfolioChatStatus / listPortfolioChatMessages / createPortfolioChatMessage / cancelPortfolioChatMessage / clearPortfolioChatMessages`。

### 组件（新增 components/PortfolioChat.jsx）

- 挂载时拉 `status` + `messages`；有 queued/running 时每 2.5 秒轮询。
- 未配置 Key：提示「请先在投研页配置 AI Key」，禁用输入。
- 消息气泡：用户右侧、助手左侧；状态标签（生成中/失败/已取消/检索状态）；来源可展开；`data_as_of` 脚注；失败可重试上一问题；生成中可停止。
- 输入框 + 发送按钮；`联网` 开关（默认开，提示「纯持仓查询会自动跳过检索」）。
- 快捷问题 chips 来自 `status.suggestions`，点击即发送。
- 「清空」按钮 `Popconfirm` 确认后调用 DELETE 并刷新。
- 隐私模式：沿用 Dashboard 的 `masked`，开启时隐藏消息内容并禁用发送，提示「隐私模式下已隐藏问答内容」。
- 空态示例：「问：我的 NVDA 在所有账户里一共多少股、总成本多少？」

### Dashboard 接入

- 卡片标题改为「全账户 AI 问答」，正文替换为 `<PortfolioChat masked={masked} />`。
- 卡片不再依赖「已有报告」即可显示；`extra` 保留「查看完整报告」（仅有报告时显示）与「重新分析」。
- 保留原有任务状态 Alert（报告生成中/失败）。

## 测试

后端（`backend/tests/test_portfolio_chat.py`）：
- 跨账户同标的股数/成本/市值/盈亏聚合正确。
- 不同币种不合并；成本缺失/数量缺失显式标注；手填估值资产不计入标的聚合。
- 标的识别：代码边界匹配、中文名匹配、无命中回退全量。
- 纯持仓查询跳过检索；新闻类问题保留检索状态语义。
- 未持仓标的：字母代码/数字代码/中文名识别，现查行情；非持仓行情块进入 prompt；纯价格问题跳过检索。
- 情景测算：目标价解析、跨账户情景盈亏、短追问继承标的与目标价、量化追问不触发检索、新闻问题仍检索。
- 交易流水：窗口解析（本周/上周/本月/上月/近 N 天/默认 30 天、本地时区锚定）、分组汇总、手填净额优先、缺失标注、空窗口提示、跨币种缺汇率不给折算、校准/分红语义、买入均价 vs 现价对照（跨币种跳过）、交易类问题跳过检索。
- `start_question` 幂等、活跃互斥、每日上限。
- 清空历史删除全部消息并取消活跃任务。
- 用户隔离（A 不能读到/取消 B 的消息）。
- 用 monkeypatch 替换 `ai_client.start_research/retrieve_response` 与 `price_provider.fetch_quote`，不发真实网络/计费请求。

前端：沿用现有构建与手工验证；若现有 vitest 结构支持，补一个组件渲染/发送的轻量测试。

## 运行配置

| 变量 | 默认 | 说明 |
|------|------|------|
| `PORTFOLIO_CHAT_DAILY_QUESTIONS` | 100 | 每用户每日提问上限 |
| `PORTFOLIO_CHAT_QUOTE_TTL_SECONDS` | 300 | 行情新鲜度阈值 |
| `PORTFOLIO_CHAT_MAX_SECONDS` | 300 | 单次回答执行上限 |
| `PORTFOLIO_CHAT_RESOLVE_INSTRUMENTS` | true | 是否允许用轻量模型调用把中文名解析成行情代码 |
| `AI_ENABLE_WEB_SEARCH` | true | 复用全局联网开关 |
| `ALLOW_SYSTEM_AI_FALLBACK` | false | 无 BYOK 时是否允许系统 Key |

## 风险与缓解

- **GPT 后台模式较慢（30–60 秒）**：显示「生成中」、支持停止；DeepSeek 通常 5–15 秒。
- **行情接口失败**：保留旧价并标注时间与失败状态，回答不假装实时。
- **跨币种成本不可直接相加**：事实块按币种分行；只引用账户汇总的折算值。
- **基金/加密行情滞后**：标注行情时间；手填估值资产不参与标的聚合。
- **中文名解析多一次轻量调用**：仅在问题含价格词且没有可识别代码时触发；解析失败则退化为原有行为，不阻断回答。
- **追问缺少主语**：短追问靠最近用户消息回溯标的与目标价；回溯不到时说明缺少哪一项，不编造数字。
- **上下文过大**：`build_account_context(compact=True)` + 历史确定性压缩；主源输入上限沿用 `AI_MAX_INPUT_CHARS`。
- **清空与后台线程竞争**：清空前先置取消标记，线程写回前检查消息是否仍存在。

## 已决定的调用（builder 可核对）

- 会话为每用户一条、存库、可清空；不绑定报告。
- 行情刷新按问题识别标的，TTL 300 秒；识别不到则全量刷新。
- 纯持仓查询自动跳过联网，UI 开关默认开。
- 卡片始终显示；报告入口仅在存在报告时出现。
- 隐私模式隐藏问答内容并禁用发送。
- 不做流式 token、不做工具调用循环、不改报告追问。