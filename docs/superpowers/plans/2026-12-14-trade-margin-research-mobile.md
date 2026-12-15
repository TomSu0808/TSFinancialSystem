# 交易录入、保证金现金与 AI 投研改版实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 简化买卖录入，按账户支持保证金负现金，重做 AI 投研首页与报告阅读，移除手机重复导航。

**Architecture:** 后端给 `Platform` 增加 `allow_negative_cash`，现金重放按账户放宽买入造成的负余额，出金仍严格。前端把交易弹窗拆成买入/卖出/其他入口并折叠结算字段；账户页提供开关；投研页改为任务与最近报告双栏；手机只保留抽屉导航。

**Tech Stack:** FastAPI + SQLModel + pytest；React 18 + Ant Design 5 + Vite；Node 内置测试。

**Spec:** `docs/superpowers/specs/2026-12-14-trade-margin-research-mobile-design.md`

## Global Constraints

- 数据库兼容 SQLite 与 PostgreSQL，新增列走 `database.py` 的轻量迁移。
- 负现金只放宽证券买入；出金仍不得新增或扩大负余额。
- 普通账户行为与现有测试保持一致，默认 `allow_negative_cash = false`。
- 旧备份缺少新字段时按 `false` 还原。
- 所有金额保留现有 `Decimal` 与 `to_float` 口径。
- 不提交代码，除非用户另行要求。

## Review Focus

- 保证金账户先录买入再补录 BIL 卖出时，现金重放按日期排序，期末余额必须正确。
- 关闭保证金开关后，新入金可以缩小既有负余额，但不能扩大。
- 编辑跨账户或跨币种交易时，新旧账本都按各自账户设置校验。
- 券商导入逐行提交，后行依赖前行已写入的现金状态。
- 手机抽屉跳转后关闭，当前项高亮。

---

### Task 1: 账户保证金字段与备份往返

**Files:**
- Modify: `backend/models.py`, `backend/database.py`, `backend/routers/backup.py`
- Test: `backend/tests/test_cash.py`

**Interfaces:**
- Produces: `Platform.allow_negative_cash: bool = False`; `PlatformCreate/PlatformUpdate.allow_negative_cash`; 备份平台对象新增 `allow_negative_cash`。

- [ ] **Step 1: 写失败测试**

```python
def test_platform_allow_negative_cash_roundtrip(client):
    pid = client.post("/api/platforms", json={
        "name": "融资账户", "allow_negative_cash": True,
    }).json()["id"]
    assert client.get("/api/platforms").json()[0]["allow_negative_cash"] is True
    client.put(f"/api/platforms/{pid}", json={"allow_negative_cash": False})
    assert client.get("/api/platforms").json()[0]["allow_negative_cash"] is False
```

再加备份测试：导出平台含 `allow_negative_cash`，导入后仍为 `True`。

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend && python3 -m pytest tests/test_cash.py::test_platform_allow_negative_cash_roundtrip -q`
Expected: FAIL，`allow_negative_cash` 不在响应中。

- [ ] **Step 3: 实现字段、迁移与备份**

`Platform`、`PlatformCreate`、`PlatformUpdate` 增加布尔字段；`database.py` 的 `wanted["platform"]` 增加 `"allow_negative_cash": "BOOLEAN DEFAULT FALSE"`；备份导出与导入传递该字段。

- [ ] **Step 4: 运行测试确认通过**

Run: `cd backend && python3 -m pytest tests/test_cash.py -q`

- [ ] **Step 5: 不提交（按用户要求）**

### Task 2: 现金重放支持保证金账户

**Files:**
- Modify: `backend/cash_service.py`, `backend/routers/transactions.py`
- Test: `backend/tests/test_cash.py`

**Interfaces:**
- Produces: `replay_cash(..., allow_negative: bool = False)`; `platform_allows_negative(session, platform_id) -> bool`; `check_cash` 自动读取平台设置。

- [ ] **Step 1: 写失败测试**

```python
def test_margin_account_buy_before_bil_sale(client):
    pid = client.post("/api/platforms", json={"name": "融资", "allow_negative_cash": True}).json()["id"]
    assert _txn(client, platform_id=pid, action="cash_adjust", date="2026-12-01",
                currency="USD", amount=300).status_code == 200
    assert _txn(client, platform_id=pid, action="buy", date="2026-12-10", symbol="AAPL",
                currency="USD", quantity=10, price=230).status_code == 200
    assert _cash_value(client, pid) == -2000
    assert _txn(client, platform_id=pid, action="sell", date="2026-12-11", symbol="BIL",
                currency="USD", quantity=21, price=100).status_code == 200
    assert _cash_value(client, pid) == 100


def test_margin_account_still_rejects_withdraw_into_deficit(client):
    pid = client.post("/api/platforms", json={"name": "融资", "allow_negative_cash": True}).json()["id"]
    _txn(client, platform_id=pid, action="cash_adjust", date="2026-12-01", currency="USD", amount=300)
    _txn(client, platform_id=pid, action="buy", date="2026-12-10", symbol="AAPL",
         currency="USD", quantity=10, price=230)
    assert _txn(client, platform_id=pid, action="withdraw", date="2026-12-11",
                currency="USD", amount=100).status_code == 400


def test_closing_margin_allows_deposit_to_shrink_deficit(client):
    pid = client.post("/api/platforms", json={"name": "融资", "allow_negative_cash": True}).json()["id"]
    _txn(client, platform_id=pid, action="cash_adjust", date="2026-12-01", currency="USD", amount=300)
    _txn(client, platform_id=pid, action="buy", date="2026-12-10", symbol="AAPL",
         currency="USD", quantity=10, price=230)
    client.put(f"/api/platforms/{pid}", json={"allow_negative_cash": False})
    assert _txn(client, platform_id=pid, action="deposit", date="2026-12-11",
                currency="USD", amount=500).status_code == 200
    assert _cash_value(client, pid) == -1500
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend && python3 -m pytest tests/test_cash.py::test_margin_account_buy_before_bil_sale -q`
Expected: FAIL，买入仍是 400。

- [ ] **Step 3: 实现现金规则**

`replay_cash` 增加 `allow_negative`：买入允许产生/扩大负余额；出金沿用时间线校验，新出金为负或扩大既有缺口即拒绝；其余正向动作允许延续或缩小既有缺口。`check_cash` 读取平台开关；`transactions.py` 更新与删除旧账本时传入旧平台设置。

- [ ] **Step 4: 运行测试确认通过**

Run: `cd backend && python3 -m pytest tests/test_cash.py tests/test_cross_currency_trade.py tests/test_transactions_drive_holdings.py -q`

- [ ] **Step 5: 不提交**

### Task 3: 交易录入改版

**Files:**
- Modify: `frontend/src/pages/Transactions.jsx`, `frontend/src/cash.js`, `frontend/src/responsive.css`
- Test: `frontend/tests/transaction-refresh.test.js` 或新建 `frontend/tests/cash-helpers.test.js`

**Interfaces:**
- Produces: `cashBalanceNotice({ initialized, balance, allowNegative })` 辅助函数；交易页「记录买入」「记录卖出」「其他记录」入口。

- [ ] **Step 1: 写失败测试**

```js
test('margin account explains negative projected cash instead of blocking', () => {
  assert.equal(cashBalanceNotice({ initialized: true, balance: -2000, allowNegative: true }).tone, 'margin')
  assert.equal(cashBalanceNotice({ initialized: true, balance: -2000, allowNegative: false }).tone, 'warning')
})
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd frontend && npm test -- cash-helpers`
Expected: FAIL，函数不存在。

- [ ] **Step 3: 实现**

工具栏增加买入/卖出入口；弹窗按方向预填并隐藏无关字段；结算币种、汇率、实际金额、备注放入「结算与备注」折叠区；保证金账户显示可保存提示；保存失败保留表单并显示原因。

- [ ] **Step 4: 运行测试与构建**

Run: `cd frontend && npm test && npm run build`

- [ ] **Step 5: 不提交**

### Task 4: 账户设置与负现金展示

**Files:**
- Modify: `frontend/src/pages/Platforms.jsx`, `frontend/src/pages/PlatformDetail.jsx`, `frontend/src/pages/Dashboard.jsx`, `frontend/src/dashboard.js`
- Test: `frontend/tests/dashboard-helpers.test.js`

**Interfaces:**
- Produces: 账户编辑表单开关「保证金账户（允许负现金）」；`signedComposition(summary)` 返回带符号构成行。

- [ ] **Step 1: 写失败测试**

```js
test('signedComposition exposes negative cash for list rendering', () => {
  const rows = signedComposition({ by_type: [
    { asset_type: 'stock', display_total: 1000 },
    { asset_type: 'cash', display_total: -200 },
  ] })
  assert.deepEqual(rows.map((r) => r.value), [1000, -200])
})
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd frontend && npm test -- dashboard`
Expected: FAIL，`signedComposition` 未导出。

- [ ] **Step 3: 实现**

账户编辑弹窗增加 Switch；账户卡片显示「保证金」标签；账户详情负现金按开关显示「负现金（保证金账户）」或「核对流水」；总览构成含负数时用金额列表替代饼图。

- [ ] **Step 4: 运行测试与构建**

Run: `cd frontend && npm test && npm run build`

- [ ] **Step 5: 不提交**

### Task 5: AI 投研界面改版

**Files:**
- Modify: `frontend/src/pages/Research.jsx`, `frontend/src/responsive.css`
- Test: `frontend/tests/research-helpers.test.js`

**Interfaces:**
- Produces: `researchMetaLine(report)` 辅助函数，合并状态、语言、模型与数据时点；投研首页双栏布局。

- [ ] **Step 1: 写失败测试**

```js
test('researchMetaLine omits empty metadata', () => {
  assert.equal(researchMetaLine({ status: 'completed', report_language: 'zh' }), '中文报告')
})
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd frontend && npm test -- research`
Expected: FAIL，函数不存在。

- [ ] **Step 3: 实现**

首页改为「任务入口 + 最近报告」双栏；任务卡片减少说明噪音；报告详情合并重复标签，正文使用独立阅读容器和更大行距；移动端任务卡片单列。

- [ ] **Step 4: 运行测试与构建**

Run: `cd frontend && npm test && npm run build`

- [ ] **Step 5: 不提交**

### Task 6: 移除手机底部导航

**Files:**
- Modify: `frontend/src/App.jsx`, `frontend/src/responsive.css`
- Test: 无自动化 UI 测试；以 `npm run build` 与代码检查验证。

- [ ] **Step 1: 写验证检查**

`rg -n "mobile-bottom-nav" frontend/src` 应只在移除前命中；移除后无结果。

- [ ] **Step 2: 实现**

删除 `App.jsx` 底部 `<nav>` 与 `responsive.css` 对应规则；`.app-content` 手机底部 padding 改为正常安全区；抽屉跳转后关闭并高亮当前项。

- [ ] **Step 3: 验证**

Run: `cd frontend && npm run build && rg -n "mobile-bottom-nav" src`
Expected: 构建通过，搜索无结果。

- [ ] **Step 4: 不提交**
