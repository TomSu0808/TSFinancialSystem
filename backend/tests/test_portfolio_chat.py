"""首页全账户问答：聚合、标的识别、编排与清空测试。"""
from datetime import datetime, timedelta

import pytest
from sqlmodel import select

import portfolio_chat
import portfolio_chat_context as ctx
from models import (
    Currency, Holding, Platform, PortfolioChatMessage, User,
)

TO_CNY = {Currency.CNY: 1.0, Currency.USD: 7.0, Currency.HKD: 6.0}


def _platform(session, user, name):
    p = Platform(user_id=user.id, name=name)
    session.add(p)
    session.commit()
    session.refresh(p)
    return p


def _holding(session, user, platform, **overrides):
    fields = dict(
        user_id=user.id,
        platform_id=platform.id,
        currency="USD",
        market="US",
        symbol="META",
        name="Meta",
        quantity=10.0,
        cost_price=100.0,
        current_price=150.0,
        price_updated_at=datetime.utcnow(),
        status="open",
    )
    fields.update(overrides)
    h = Holding(**fields)
    session.add(h)
    session.commit()
    session.refresh(h)
    return h


def _all_holdings(session):
    return list(session.exec(select(Holding)).all())


def test_aggregate_across_accounts(session, user):
    p1 = _platform(session, user, "富途")
    p2 = _platform(session, user, "IBKR")
    _holding(session, user, p1, quantity=10, cost_price=100, current_price=150)
    _holding(session, user, p2, quantity=20, cost_price=200, current_price=150)

    facts = ctx.build_symbol_facts(
        _all_holdings(session), {p1.id: p1.name, p2.id: p2.name},
        Currency.CNY, TO_CNY,
        {"refreshed": 0, "failed": 0, "skipped_fresh": 2, "at": "now", "results": []},
    )
    assert "总股数：30" in facts
    assert "总成本：5,000.00 USD" in facts
    assert "均价 166.67 USD" in facts
    assert "市值：4,500.00 USD" in facts
    assert "-500.00 USD" in facts
    assert "富途" in facts and "IBKR" in facts


def test_currencies_are_not_merged(session, user):
    p = _platform(session, user, "账户")
    _holding(session, user, p, market="HK", symbol="700", name="腾讯",
             currency="HKD", quantity=100, cost_price=10, current_price=12)
    _holding(session, user, p, market="US", symbol="700", name="示例",
             currency="USD", quantity=10, cost_price=10, current_price=12)

    facts = ctx.build_symbol_facts(
        _all_holdings(session), {p.id: p.name}, Currency.CNY, TO_CNY,
    )
    assert "### 700（HK:700）· HKD" in facts
    assert "### 700（US:700）· USD" in facts
    assert "1,200.00 HKD" in facts
    assert "120.00 USD" in facts


def test_missing_cost_is_marked(session, user):
    p = _platform(session, user, "账户")
    _holding(session, user, p, quantity=10, cost_price=None, cost_value=None)

    facts = ctx.build_symbol_facts(
        _all_holdings(session), {p.id: p.name}, Currency.CNY, TO_CNY,
    )
    assert "总成本：未知" in facts
    assert "部分，另有持仓成本未知" in facts


def test_manual_value_listed_separately(session, user):
    p = _platform(session, user, "账户")
    _holding(session, user, p, market="NONE", symbol="", name="某基金",
             currency="CNY", quantity=None, manual_value=12000,
             cost_price=None, current_price=None)

    facts = ctx.build_symbol_facts(
        _all_holdings(session), {p.id: p.name}, Currency.CNY, TO_CNY,
    )
    assert "### 手填估值资产" in facts
    assert "12,000.00 CNY" in facts
    assert "暂无可按标的汇总的持仓" in facts


def test_collect_referenced_holdings(session, user):
    p = _platform(session, user, "账户")
    nvda = _holding(session, user, p, symbol="NVDA", name="英伟达")
    meta = _holding(session, user, p, symbol="META", name="Meta")
    holdings = [nvda, meta]

    assert [h.id for h in ctx.collect_referenced_holdings("我的 NVDA 一共多少股", holdings)] == [nvda.id]
    assert [h.id for h in ctx.collect_referenced_holdings("英伟达成本多少", holdings)] == [nvda.id]
    assert [h.id for h in ctx.collect_referenced_holdings("两只都怎么样", holdings)] == []


def test_holdings_lookup_detection():
    marker = [object()]
    assert ctx.is_holdings_lookup("META 持仓多少股", marker) is True
    assert ctx.is_holdings_lookup("我总资产多少", marker) is True
    assert ctx.is_holdings_lookup("META 最新消息", marker) is False
    assert ctx.is_holdings_lookup("META 市盈率是多少", marker) is False


def test_refresh_quotes_skips_fresh(session, user, monkeypatch):
    p = _platform(session, user, "账户")
    h = _holding(session, user, p, price_updated_at=datetime.utcnow())
    calls = []
    monkeypatch.setattr(
        ctx, "fetch_quote",
        lambda market, symbol: calls.append(symbol) or {"price": 999.0, "prev_close": 1.0},
    )
    summary = ctx.refresh_quotes(session, [h])
    assert summary["skipped_fresh"] == 1
    assert summary["refreshed"] == 0
    assert calls == []
    assert h.current_price == 150.0


def test_refresh_quotes_updates_and_handles_failure(session, user, monkeypatch):
    p = _platform(session, user, "账户")
    h = _holding(
        session, user, p,
        price_updated_at=datetime.utcnow() - timedelta(seconds=ctx.QUOTE_TTL_SECONDS + 60),
    )
    monkeypatch.setattr(
        ctx, "fetch_quote",
        lambda market, symbol: {"price": 999.0, "prev_close": 1.0},
    )
    summary = ctx.refresh_quotes(session, [h])
    assert summary["refreshed"] == 1
    assert h.current_price == 999.0

    h.price_updated_at = datetime.utcnow() - timedelta(seconds=ctx.QUOTE_TTL_SECONDS + 60)
    session.add(h)
    session.commit()
    monkeypatch.setattr(ctx, "fetch_quote", lambda market, symbol: None)
    summary = ctx.refresh_quotes(session, [h])
    assert summary["failed"] == 1
    assert h.current_price == 999.0  # 失败保留旧价


def test_chat_context_refreshes_only_referenced(session, user, monkeypatch):
    p = _platform(session, user, "账户")
    stale = datetime.utcnow() - timedelta(seconds=ctx.QUOTE_TTL_SECONDS + 60)
    _holding(session, user, p, symbol="META", name="Meta", price_updated_at=stale)
    _holding(session, user, p, symbol="NVDA", name="英伟达", price_updated_at=stale)

    calls = []
    monkeypatch.setattr(
        ctx, "fetch_quote",
        lambda market, symbol: calls.append(symbol) or {"price": 200.0, "prev_close": 150.0},
    )
    result = ctx.build_chat_context(
        session, user, "我的 META 一共有多少股？", Currency.CNY,
    )
    assert calls == ["META"]
    assert [h.symbol for h in result.referenced_holdings] == ["META"]
    assert "META" in result.facts_md and "NVDA" in result.facts_md


def test_start_question_and_clear(session, user, monkeypatch):
    monkeypatch.setattr(
        portfolio_chat, "_resolve_key",
        lambda session, user: (None, "deepseek", None, "deepseek-flash"),
    )

    def fake_run(session, assistant_id, user_id, question, use_web_search,
                 display_currency, cancel_flag=None):
        m = session.get(PortfolioChatMessage, assistant_id)
        m.status = "completed"
        m.content = "ok"
        session.add(m)
        session.commit()

    monkeypatch.setattr(portfolio_chat, "_run_answer", fake_run)

    message = portfolio_chat.start_question(
        session, user, "我有多少持仓？", False, Currency.CNY, run_inline=True,
    )
    assert message.status == "completed"
    assert len(portfolio_chat.list_messages(session, user)) == 2

    result = portfolio_chat.clear_history(session, user)
    assert result["deleted"] == 2
    assert portfolio_chat.list_messages(session, user) == []


def test_active_answer_blocks_new_question(session, user):
    session.add(PortfolioChatMessage(
        user_id=user.id, role="assistant", content="", status="running",
    ))
    session.commit()
    with pytest.raises(ValueError):
        portfolio_chat.start_question(session, user, "还有多少？")


def test_daily_limit(session, user, monkeypatch):
    monkeypatch.setattr(portfolio_chat, "DAILY_LIMIT", 1)
    monkeypatch.setattr(
        portfolio_chat, "_resolve_key",
        lambda session, user: (None, "deepseek", None, "deepseek-flash"),
    )
    session.add(PortfolioChatMessage(
        user_id=user.id, role="user", content="旧问题", status="completed",
    ))
    session.commit()
    with pytest.raises(ValueError):
        portfolio_chat.start_question(session, user, "新问题")


def test_idempotent_request_id(session, user, monkeypatch):
    monkeypatch.setattr(
        portfolio_chat, "_resolve_key",
        lambda session, user: (None, "deepseek", None, "deepseek-flash"),
    )

    def fake_run(session, assistant_id, user_id, question, use_web_search,
                 display_currency, cancel_flag=None):
        m = session.get(PortfolioChatMessage, assistant_id)
        m.status = "completed"
        session.add(m)
        session.commit()

    monkeypatch.setattr(portfolio_chat, "_run_answer", fake_run)
    first = portfolio_chat.start_question(
        session, user, "问题", True, Currency.CNY, request_id="req-1", run_inline=True,
    )
    second = portfolio_chat.start_question(
        session, user, "问题", True, Currency.CNY, request_id="req-1", run_inline=True,
    )
    assert first.id == second.id
    assert len(portfolio_chat.list_messages(session, user)) == 2


def test_messages_scoped_to_user(client, session, user):
    other = User(username="other")
    session.add(other)
    session.commit()
    session.refresh(other)
    session.add(PortfolioChatMessage(
        user_id=other.id, role="assistant", content="other", status="completed",
    ))
    session.add(PortfolioChatMessage(
        user_id=user.id, role="user", content="mine", status="completed",
    ))
    session.commit()

    response = client.get("/api/portfolio-chat/messages")
    assert response.status_code == 200
    assert [m["content"] for m in response.json()] == ["mine"]


def test_clear_endpoint(client, session, user):
    session.add(PortfolioChatMessage(
        user_id=user.id, role="user", content="hi", status="completed",
    ))
    session.commit()
    response = client.delete("/api/portfolio-chat/messages")
    assert response.status_code == 200
    assert response.json()["deleted"] == 1


def test_status_endpoint(client):
    response = client.get("/api/portfolio-chat/status")
    assert response.status_code == 200
    body = response.json()
    assert "configured" in body
    assert "suggestions" in body


# ---- 非持仓标的：现查行情 ----

def test_extract_ticker_candidates():
    pairs = [
        (c["symbol"], tuple(c["markets"]))
        for c in ctx.extract_ticker_candidates("NVDA 现价多少？再看看 700 和 600519")
    ]
    assert ("NVDA", ("US", "CRYPTO")) in pairs
    assert ("700", ("HK",)) in pairs
    assert ("600519", ("A", "FUND")) in pairs
    assert ctx.extract_ticker_candidates("what is the price of the stock") == []
    assert ctx.extract_ticker_candidates("2026年怎么样") == []
    assert ctx.extract_ticker_candidates("如果涨到240美元一股能赚多少") == []


def test_market_quote_facts():
    md = ctx.build_market_quote_facts([{
        "market": "US", "symbol": "NVDA", "name": "英伟达",
        "price": 166.19, "prev_close": 173.73,
        "quoted_at": "2026-11-12 16:00:01 美东",
    }])
    assert "非持仓行情" in md
    assert "166.19 USD" in md
    assert "173.73 USD" in md
    assert "英伟达" in md
    assert "非持仓，仅市场参考" in md


def test_fetch_market_quotes_skips_held(monkeypatch):
    calls = []
    monkeypatch.setattr(
        ctx, "fetch_quote",
        lambda market, symbol: calls.append((market, symbol)) or {"price": 1.0},
    )
    quotes = ctx.fetch_market_quotes(
        [{"symbol": "META", "markets": ["US", "CRYPTO"]}], {("US", "META")},
    )
    assert quotes == []
    assert calls == []


def test_fetch_market_quotes_falls_through_markets(monkeypatch):
    def fake(market, symbol):
        if market == "US":
            return None
        return {"price": 60000.0, "prev_close": 59000.0,
                "name": "Bitcoin", "quoted_at": "2026-11-13 04:59:00 UTC"}

    monkeypatch.setattr(ctx, "fetch_quote", fake)
    quotes = ctx.fetch_market_quotes(
        [{"symbol": "BTC", "markets": ["US", "CRYPTO"]}], set(),
    )
    assert [q["market"] for q in quotes] == ["CRYPTO"]


def test_resolve_instruments(monkeypatch):
    monkeypatch.setattr(
        portfolio_chat.ai_client, "complete_text",
        lambda *args, **kwargs: (
            '{"items":[{"name":"英伟达","market":"US","symbol":"NVDA"},'
            '{"name":"坏数据","market":"XX","symbol":"???"}]}'
        ),
    )
    items = portfolio_chat._resolve_instruments(
        "昨天英伟达收盘价多少", "deepseek", "deepseek-flash", None, None,
    )
    assert items == [{"symbol": "NVDA", "markets": ["US"], "name": "英伟达"}]


def _fake_provider(monkeypatch, captured):
    from types import SimpleNamespace

    monkeypatch.setattr(
        portfolio_chat, "_resolve_key",
        lambda session, user: (None, "deepseek", None, "deepseek-flash"),
    )
    monkeypatch.setattr(
        portfolio_chat.ai_client, "start_research",
        lambda prompt, **kwargs: captured.setdefault("prompt", prompt) or "sync-test",
    )
    monkeypatch.setattr(
        portfolio_chat.ai_client, "retrieve_response",
        lambda response_id, **kwargs: SimpleNamespace(
            status="completed", output_text="ok", output=[], usage=None,
        ),
    )


def test_non_held_quote_reaches_prompt(session, user, monkeypatch):
    captured = {}
    _fake_provider(monkeypatch, captured)
    monkeypatch.setattr(
        ctx, "fetch_quote",
        lambda market, symbol: {
            "price": 166.19, "prev_close": 173.73,
            "name": "英伟达", "quoted_at": "2026-11-12 16:00:01 美东",
        },
    )
    message = portfolio_chat.start_question(
        session, user, "NVDA 现在收盘价多少钱？", True, Currency.CNY, run_inline=True,
    )
    assert message.status == "completed"
    assert "非持仓行情" in captured["prompt"]
    assert "166.19 USD" in captured["prompt"]


def test_chinese_name_resolved_to_quote(session, user, monkeypatch):
    captured = {}
    _fake_provider(monkeypatch, captured)
    monkeypatch.setattr(
        portfolio_chat, "_resolve_instruments",
        lambda *args, **kwargs: [{"symbol": "NVDA", "markets": ["US"], "name": "英伟达"}],
    )
    monkeypatch.setattr(
        ctx, "fetch_quote",
        lambda market, symbol: {
            "price": 166.19, "prev_close": 173.73,
            "name": "英伟达", "quoted_at": "2026-11-12 16:00:01 美东",
        },
    )
    message = portfolio_chat.start_question(
        session, user, "昨天英伟达收盘价多少钱？", True, Currency.CNY, run_inline=True,
    )
    assert message.status == "completed"
    assert "非持仓行情" in captured["prompt"]
    assert "166.19 USD" in captured["prompt"]


# ---- 情景测算与追问 ----

def test_extract_target_price():
    assert ctx.extract_target_price("如果涨到240美元一股能赚多少钱") == 240.0
    assert ctx.extract_target_price("跌到 $120 会亏多少") == 120.0
    assert ctx.extract_target_price("不扣税") is None
    assert ctx.extract_target_price("平均成本多少钱") is None


def test_extract_target_price_without_currency_word():
    # 真实用户措辞：价格后直接跟「一股」，没有「美元/美金」单位。
    assert ctx.extract_target_price("如果英伟达涨到了210 一股，我会总盈利多少钱") == 210.0
    assert ctx.extract_target_price("如果英伟达涨到了210，我会总盈利多少钱") == 210.0
    assert ctx.extract_target_price("英伟达每股210能赚多少") == 210.0


def test_scenario_facts_computed_server_side(session, user):
    p = _platform(session, user, "账户")
    h = _holding(
        session, user, p, symbol="NVDA", name="英伟达",
        quantity=100, cost_price=100, current_price=150,
    )
    facts = ctx.build_scenario_facts([h], 240.0)
    assert "情景测算" in facts
    assert "目标市值 24,000.00 USD" in facts
    assert "14,000.00 USD（+140.00%）" in facts  # (240-100)*100
    assert "相对当前市值变化 9,000.00 USD" in facts


def test_followup_inherits_symbol_and_scenario(session, user, monkeypatch):
    p = _platform(session, user, "账户")
    _holding(
        session, user, p, symbol="NVDA", name="英伟达",
        quantity=100, cost_price=100, current_price=150,
        price_updated_at=datetime.utcnow(),
    )
    result = ctx.build_chat_context(
        session, user, "如果涨到240美元能赚多少，不扣税", Currency.CNY,
        context_hint="查一下我现在多少股 NVDA", target_price=240.0,
    )
    assert [h.symbol for h in result.referenced_holdings] == ["NVDA"]
    assert "14,000.00 USD（+140.00%）" in result.scenario_md


def test_quant_followup_never_searches(session, user, monkeypatch):
    p = _platform(session, user, "账户")
    _holding(
        session, user, p, symbol="NVDA", name="英伟达",
        quantity=100, cost_price=100, current_price=150,
        price_updated_at=datetime.utcnow(),
    )
    session.add(PortfolioChatMessage(
        user_id=user.id, role="user", content="查一下我现在多少股 NVDA", status="completed",
    ))
    session.add(PortfolioChatMessage(
        user_id=user.id, role="assistant", content="你持有 100 股", status="completed",
    ))
    session.commit()

    captured = {}
    _fake_provider(monkeypatch, captured)
    searches = []

    def fake_search(**kwargs):
        searches.append(kwargs)
        return {
            "ok": True, "results": [], "queries": kwargs.get("queries") or [],
            "billed_requests": 0, "errors": [], "retrieved_at": "now",
        }

    monkeypatch.setattr(portfolio_chat.web_search, "run_search", fake_search)
    message = portfolio_chat.start_question(
        session, user, "如果涨到240美元一股能赚多少钱，不扣税",
        True, Currency.CNY, run_inline=True,
    )
    assert message.status == "completed"
    assert searches == []  # 量化/情景追问不联网
    assert "情景测算" in captured["prompt"]
    assert "14,000.00 USD（+140.00%）" in captured["prompt"]


def test_scenario_by_chinese_nickname_matches_english_holding_name(session, user):
    # 真实数据里持仓名常是英文（NVIDIA Corp），用户却用中文名提问。
    p = _platform(session, user, "账户")
    nvda = _holding(
        session, user, p, symbol="NVDA", name="NVIDIA Corp",
        quantity=100, cost_price=100, current_price=150,
        price_updated_at=datetime.utcnow(),
    )
    matched = ctx.holdings_for_resolved_symbols(
        _all_holdings(session), [{"symbol": "NVDA", "markets": ["US"]}],
    )
    assert [h.id for h in matched] == [nvda.id]
    facts = ctx.build_scenario_facts(matched, 210.0)
    assert "11,000.00 USD（+110.00%）" in facts


def test_scenario_by_chinese_nickname_reaches_prompt(session, user, monkeypatch):
    # 用户原话：中文名 + 「210 一股」不带币种，持仓名却是英文。
    p = _platform(session, user, "账户")
    _holding(
        session, user, p, symbol="NVDA", name="NVIDIA Corp",
        quantity=100, cost_price=100, current_price=150,
        price_updated_at=datetime.utcnow(),
    )
    captured = {}
    _fake_provider(monkeypatch, captured)
    monkeypatch.setattr(
        portfolio_chat.ai_client, "complete_text",
        lambda *args, **kwargs: '{"items":[{"name":"英伟达","market":"US","symbol":"NVDA"}]}',
    )
    message = portfolio_chat.start_question(
        session, user, "如果英伟达涨到了210 一股，我会总盈利多少钱",
        False, Currency.CNY, run_inline=True,
    )
    assert message.status == "completed"
    assert "情景测算" in captured["prompt"]
    assert "11,000.00 USD（+110.00%）" in captured["prompt"]


def test_news_question_still_searches(session, user, monkeypatch):
    p = _platform(session, user, "账户")
    _holding(
        session, user, p, symbol="NVDA", name="英伟达",
        quantity=100, cost_price=100, current_price=150,
        price_updated_at=datetime.utcnow(),
    )
    captured = {}
    _fake_provider(monkeypatch, captured)
    searches = []

    def fake_search(**kwargs):
        searches.append(kwargs)
        return {
            "ok": True,
            "results": [{
                "title": "NVIDIA news", "url": "https://example.com/nvda",
                "date": "2026-11-13", "via": "deepseek_search",
            }],
            "queries": kwargs.get("queries") or [],
            "billed_requests": 1, "errors": [], "retrieved_at": "now",
        }

    monkeypatch.setattr(portfolio_chat.web_search, "run_search", fake_search)
    message = portfolio_chat.start_question(
        session, user, "NVDA 最近有什么新闻？", True, Currency.CNY, run_inline=True,
    )
    assert message.status == "completed"
    assert len(searches) == 1

# ---- 交易流水：按「今天」锚定窗口 ----

def _txn(session, user, platform, date, action, **overrides):
    from models import Transaction
    fields = dict(
        user_id=user.id, platform_id=platform.id, date=date, action=action,
        name="Meta", symbol="META", currency="USD", quantity=10.0, price=100.0,
    )
    fields.update(overrides)
    t = Transaction(**fields)
    session.add(t)
    session.commit()
    session.refresh(t)
    return t


def test_resolve_txn_window_anchors_on_today():
    today = datetime(2026, 11, 27)  # 周五
    start, end, label = ctx.resolve_txn_window("我上周买了什么", today=today)
    assert (start, end) == ("2026-11-16", "2026-11-22")
    assert label == "上周"

    start, end, label = ctx.resolve_txn_window("这周操作怎么样", today=today)
    assert (start, end) == ("2026-11-23", "2026-11-27")

    start, end, label = ctx.resolve_txn_window("过去一周", today=today)
    assert (start, end) == ("2026-11-20", "2026-11-27")

    start, end, label = ctx.resolve_txn_window("上个月买了什么", today=today)
    assert (start, end) == ("2026-10-01", "2026-10-31")
    assert label == "上月"

    start, end, label = ctx.resolve_txn_window("过去一个月", today=today)
    assert (start, end) == ("2026-10-28", "2026-11-27")

    start, end, label = ctx.resolve_txn_window("最近 45 天", today=today)
    assert (start, end) == ("2026-10-13", "2026-11-27")

    start, end, label = ctx.resolve_txn_window("把全部持仓说一遍", today=today)
    assert (start, end) == ("2026-10-28", "2026-11-27")  # 未给时间词时默认近 30 天
    assert label == "近 30 天"


def test_transaction_facts_group_and_flag_missing_dates(session, user):
    from models import Transaction
    p = _platform(session, user, "富途")
    _txn(session, user, p, "2026-11-24", "buy", quantity=10, price=100)
    _txn(session, user, p, "2026-11-25", "buy", quantity=5, price=110, fee=1, amount=551)
    _txn(session, user, p, "2026-11-26", "sell", quantity=4, price=120, name="Meta")
    _txn(session, user, p, "2026-11-26", "buy", quantity=100, price=1,
         symbol="000001", name="平安银行", currency="CNY")
    _txn(session, user, p, "2026-10-01", "buy", quantity=1, price=1)  # 窗口外

    facts = ctx.build_transaction_facts(
        session, user, "2026-11-23", "2026-11-27", "本周", TO_CNY,
    )
    assert "2026-10-01" not in facts
    assert "META" in facts and "000001" in facts
    assert "买入 2 笔，合计 15 股" in facts
    assert "卖出 1 笔，合计 4 股" in facts
    assert "1,551.00 USD" in facts   # 10×100 + 手填净额 551
    assert "551.00 USD" in facts     # 手填净额优先于 量×价
    assert "手续费 1.00 USD" in facts
    assert "000001" in facts and "CNY" in facts


def test_transaction_facts_mark_missing_price(session, user):
    p = _platform(session, user, "账户")
    _txn(session, user, p, "2026-11-24", "buy", quantity=None, price=None)
    facts = ctx.build_transaction_facts(
        session, user, "2026-11-23", "2026-11-27", "本周", TO_CNY,
    )
    assert "数量缺失" in facts
    assert "金额未知" in facts


def test_transaction_facts_empty_window_is_explicit(session, user):
    p = _platform(session, user, "账户")
    _txn(session, user, p, "2026-07-01", "buy")
    facts = ctx.build_transaction_facts(
        session, user, "2026-11-23", "2026-11-27", "本周", TO_CNY,
    )
    assert "该窗口内没有交易记录" in facts
    assert "2026-11-23 至 2026-11-27" in facts


def test_build_chat_context_includes_transactions(session, user, monkeypatch):
    p = _platform(session, user, "账户")
    _holding(session, user, p, price_updated_at=datetime.utcnow())
    _txn(session, user, p, (datetime.utcnow() - timedelta(days=2)).strftime("%Y-%m-%d"), "buy")
    _txn(session, user, p, "2020-01-02", "buy", price=1, quantity=1)
    monkeypatch.setattr(ctx, "fetch_quote", lambda m, s: {"price": 150.0})

    result = ctx.build_chat_context(
        session, user, "我过去一周买了什么，操作怎么样", Currency.CNY,
    )
    assert "交易流水" in result.txn_md
    assert "2020-01-02" not in result.txn_md


def test_prompt_includes_transaction_block(session, user, monkeypatch):
    p = _platform(session, user, "账户")
    _holding(session, user, p, price_updated_at=datetime.utcnow())
    today = datetime.utcnow().strftime("%Y-%m-%d")
    _txn(session, user, p, today, "buy", quantity=7, price=50)
    captured = {}
    _fake_provider(monkeypatch, captured)
    monkeypatch.setattr(ctx, "fetch_quote", lambda m, s: {"price": 150.0})

    message = portfolio_chat.start_question(
        session, user, "我这周都买了什么，整体操作怎么样？", True, Currency.CNY, run_inline=True,
    )
    assert message.status == "completed"
    prompt = captured["prompt"]
    assert "## 交易流水" in prompt
    assert "350.00 USD" in prompt
    assert "操作评价" in prompt


def test_txn_question_skips_news_search(session, user, monkeypatch):
    captured = {}
    _fake_provider(monkeypatch, captured)
    searches = []
    monkeypatch.setattr(
        portfolio_chat.web_search, "run_search",
        lambda **kwargs: searches.append(kwargs) or {"ok": True, "results": []},
    )
    message = portfolio_chat.start_question(
        session, user, "我过去一个月买了什么，觉得我操作怎么样？",
        True, Currency.CNY, run_inline=True,
    )
    assert message.status == "completed"
    assert searches == []
    assert "## 交易流水" in captured["prompt"]


def test_operation_review_with_month_word_is_transaction_question():
    assert ctx.is_transaction_question("上个月操作怎么样")
    assert ctx.is_transaction_question("我买了什么")
    assert not ctx.is_transaction_question("NVDA 现在多少钱")


def test_transaction_facts_marks_unknown_fx(session, user):
    p = _platform(session, user, "沪港通")
    _txn(session, user, p, "2026-11-24", "buy", currency="HKD", cash_currency="CNY",
         fx_rate=None, quantity=100, price=10)
    to_cny = {Currency.CNY: 1.0}
    facts = ctx.build_transaction_facts(
        session, user, "2026-11-23", "2026-11-27", "本周", to_cny,
    )
    assert "部分金额缺失" in facts
    assert "未给出折算合计" in facts


def test_transaction_facts_adjust_and_dividend_semantics(session, user):
    p = _platform(session, user, "账户")
    _txn(session, user, p, "2026-11-24", "adjust", quantity=50, price=90)
    _txn(session, user, p, "2026-11-25", "dividend", quantity=12.5)
    facts = ctx.build_transaction_facts(
        session, user, "2026-11-23", "2026-11-27", "本周", TO_CNY,
    )
    assert "持仓校准 1 笔" in facts
    assert "校准后数量 50 股" in facts
    assert "均价 90.00 USD" in facts
    assert "分红/利息 1 笔，金额 12.50 USD" in facts
    assert "买入金额合计" not in facts  # 没有买入时不报折算合计


def test_transaction_facts_sell_only_has_no_buy_total(session, user):
    p = _platform(session, user, "账户")
    _txn(session, user, p, "2026-11-24", "sell", quantity=10, price=120)
    facts = ctx.build_transaction_facts(
        session, user, "2026-11-23", "2026-11-27", "本周", TO_CNY,
    )
    assert "卖出 1 笔，合计 10 股" in facts
    assert "买入金额合计" not in facts
    assert "未给出折算合计" not in facts


def test_transaction_question_requires_intent_with_only_time_words():
    assert ctx.is_transaction_question("上个月操作怎么样")
    assert ctx.is_transaction_question("这周都干了什么")
    assert not ctx.is_transaction_question("NVDA 最近一年涨了多少")
    assert not ctx.is_transaction_question("上个月 NVDA 收盘价多少")


def test_local_today_uses_configured_timezone():
    from datetime import timezone
    # 2026-11-26 20:00 UTC = 2026-11-27 04:00 北京时间
    moment = datetime(2026, 11, 26, 20, 0, tzinfo=timezone.utc)
    assert ctx.local_today(moment) == datetime(2026, 11, 27).date()
    assert ctx.local_today(datetime(2026, 11, 26, 2, 0, tzinfo=timezone.utc)) == datetime(2026, 11, 26).date()


def test_txn_window_uses_local_today(monkeypatch):
    from datetime import timezone
    monkeypatch.setattr(
        ctx, "_now", lambda: datetime(2026, 11, 26, 20, 0, tzinfo=timezone.utc),
    )
    assert ctx.resolve_txn_window("本周")[:2] == ("2026-11-23", "2026-11-27")


def test_transaction_facts_compare_buy_price_with_latest(session, user):
    p = _platform(session, user, "账户")
    _holding(
        session, user, p, symbol="META", name="Meta", quantity=15,
        cost_price=100.0, current_price=150.0,
        price_updated_at=datetime.utcnow(),
    )
    _txn(session, user, p, "2026-11-24", "buy", quantity=10, price=100)
    _txn(session, user, p, "2026-11-25", "buy", quantity=5, price=110)
    facts = ctx.build_transaction_facts(
        session, user, "2026-11-23", "2026-11-27", "本周", TO_CNY,
    )
    assert "窗口内买入标的的现价对照" in facts
    assert "买入均价 103.33 USD" in facts
    assert "最新价 150.00 USD" in facts
    assert "+45.16%" in facts


def test_transaction_facts_skip_comparison_without_quote(session, user):
    p = _platform(session, user, "账户")
    _txn(session, user, p, "2026-11-24", "buy", symbol="ZZZZ", quantity=1, price=10)
    facts = ctx.build_transaction_facts(
        session, user, "2026-11-23", "2026-11-27", "本周", TO_CNY,
    )
    assert "窗口内买入标的的现价对照" not in facts


def test_transaction_question_time_only_needs_first_person():
    assert ctx.is_transaction_question("我这周都干了什么")
    assert ctx.is_transaction_question("我上个月表现如何")
    # 命中具体标的时问的是行情，不是流水。
    assert not ctx.is_transaction_question("上周英伟达怎么样", referenced=1)


def test_suggestions_include_transaction_review(session, user):
    p = _platform(session, user, "账户")
    _holding(session, user, p, price_updated_at=datetime.utcnow())
    items = portfolio_chat._suggestions(session, user)
    assert any("买了什么" in s for s in items)


def test_buy_comparison_skips_cross_currency_settlement(session, user):
    p = _platform(session, user, "沪港通")
    _holding(
        session, user, p, market="HK", symbol="700", name="腾讯",
        currency="HKD", quantity=100, cost_price=300.0, current_price=400.0,
        price_updated_at=datetime.utcnow(),
    )
    _txn(session, user, p, "2026-11-24", "buy", market="HK", symbol="700",
         currency="HKD", cash_currency="CNY", fx_rate=0.9, quantity=100, price=300)
    facts = ctx.build_transaction_facts(
        session, user, "2026-11-23", "2026-11-27", "本周", TO_CNY,
    )
    # 均价是 HKD，结算币种是 CNY，直接比会混币种，故不给对照。
    assert "窗口内买入标的的现价对照" not in facts


def test_market_volume_question_is_not_a_transaction_review():
    assert not ctx.is_transaction_question("NVDA 今天成交量多少")
    assert not ctx.is_transaction_question("英伟达交易量大吗")


def test_txn_window_accepts_chinese_numerals():
    today = datetime(2026, 11, 27)
    assert ctx.resolve_txn_window("过去三个月买了什么", today=today)[:2] == (
        "2026-08-29", "2026-11-27",
    )
    assert ctx.resolve_txn_window("最近两周操作怎么样", today=today)[:2] == (
        "2026-11-13", "2026-11-27",
    )
    assert ctx.resolve_txn_window("最近十天", today=today)[:2] == (
        "2026-11-17", "2026-11-27",
    )


def test_txn_window_half_year_and_last_year():
    today = datetime(2026, 11, 27)
    assert ctx.resolve_txn_window("我半年内买了什么", today=today)[:2] == (
        "2026-05-29", "2026-11-27",
    )
    assert ctx.resolve_txn_window("去年操作怎么样", today=today)[:2] == (
        "2025-01-01", "2025-12-31",
    )


def test_transaction_facts_caps_detail_rows(session, user):
    p = _platform(session, user, "账户")
    for day in range(1, 16):
        _txn(session, user, p, f"2026-11-{day:02d}", "buy", quantity=1, price=float(day))
    facts = ctx.build_transaction_facts(
        session, user, "2026-11-01", "2026-11-27", "本月", TO_CNY,
    )
    assert "买入 15 笔" in facts
    assert "2026-11-01 买入" not in facts   # 最早的逐条省略
    assert "2026-11-15 买入" in facts       # 最近 8 笔保留
    assert "另有 7 笔较早记录未逐条列出" in facts


def test_adjust_detail_is_marked_non_cashflow(session, user):
    p = _platform(session, user, "账户")
    _txn(session, user, p, "2026-11-24", "adjust", quantity=50, price=90)
    facts = ctx.build_transaction_facts(
        session, user, "2026-11-23", "2026-11-27", "本周", TO_CNY,
    )
    assert "参考金额 4,500.00 USD（非现金流）" in facts


def test_buy_comparison_carries_quote_time(session, user):
    p = _platform(session, user, "账户")
    stamp = datetime(2026, 11, 26, 9, 30)
    _holding(
        session, user, p, symbol="META", name="Meta", quantity=10,
        cost_price=100.0, current_price=150.0, price_updated_at=stamp,
    )
    _txn(session, user, p, "2026-11-24", "buy", quantity=10, price=100)
    facts = ctx.build_transaction_facts(
        session, user, "2026-11-23", "2026-11-27", "本周", TO_CNY,
    )
    assert "行情时间 2026-11-26T09:30:00" in facts


def test_short_followup_inherits_transaction_window(session, user, monkeypatch):
    p = _platform(session, user, "账户")
    _holding(session, user, p, price_updated_at=datetime.utcnow())
    today = datetime.utcnow().strftime("%Y-%m-%d")
    _txn(session, user, p, today, "buy", quantity=3, price=50)
    monkeypatch.setattr(ctx, "fetch_quote", lambda m, s: {"price": 150.0})

    result = ctx.build_chat_context(
        session, user, "整体评价一下", Currency.CNY,
        context_hint="我过去一个月买了什么",
    )
    assert "## 交易流水" in result.txn_md
    assert "150.00 USD" in result.txn_md  # 跟随窗口应为近 30 天，含今天的买入


# ---- 情景追问：口语化目标价与「历史最高价」 ----

def test_extract_target_price_bare_number_followup():
    # 用户先问「假如 NVDA 回到最高点」，被追问后只回「230 美元 / 230」
    assert ctx.extract_target_price("230美元一股") == 230.0
    assert ctx.extract_target_price("230") is None  # 裸数字默认不猜，避免误取
    # 但上一轮问过「最高点」时，裸数字就是目标价回答。
    assert ctx.extract_target_price("230", bare_ok=True) == 230.0


def test_scenario_falls_back_to_single_open_holding(session, user):
    # 「回到最高点能赚多少」里没有标的，但账户只有一只票时不应丢情景。
    p = _platform(session, user, "账户")
    h = _holding(
        session, user, p, symbol="NVDA", name="NVIDIA Corp",
        quantity=321.66, cost_price=156.10, current_price=141.22,
        price_updated_at=datetime.utcnow(),
    )
    result = ctx.build_chat_context(
        session, user, "假如nvda回到最高点 我能赚多少钱", Currency.CNY,
        target_price=230.0,
    )
    assert [x.id for x in result.referenced_holdings] == [h.id]
    assert "情景测算" in result.scenario_md
    assert "73,981" in result.scenario_md


def test_scenario_skips_restore_followup_message(session, user):
    # 「那你联网」这类追问不该把上一轮的目标价带丢。
    p = _platform(session, user, "账户")
    _holding(
        session, user, p, symbol="NVDA", name="NVIDIA Corp",
        quantity=100, cost_price=100, current_price=150,
        price_updated_at=datetime.utcnow(),
    )
    result = ctx.build_chat_context(
        session, user, "那你联网", Currency.CNY, target_price=210.0,
    )
    assert "情景测算" in result.scenario_md
    assert "11,000.00 USD" in result.scenario_md


def test_scenario_unmeasurable_states_reason(session, user):
    # 手填市值的持仓没有股数，给目标价也测算不出来，块里必须写明原因。
    p = _platform(session, user, "账户")
    h = _holding(session, user, p, symbol="NVDA", name="英伟达")
    h.manual_value = 1000.0
    session.add(h)
    session.commit()
    facts = ctx.build_scenario_facts([h], 230.0)
    assert "未能计算" in facts
    assert "手填市值" in facts


def test_historic_high_uses_52w_high(session, user, monkeypatch):
    # 「回到最高点」用行情源返回的近 52 周最高价测算，不再让用户自己报前高。
    p = _platform(session, user, "账户")
    _holding(
        session, user, p, symbol="NVDA", name="英伟达",
        quantity=100, cost_price=100, current_price=141.22,
        price_updated_at=datetime.utcnow(),
    )
    monkeypatch.setattr(
        ctx, "fetch_quote",
        lambda m, s: {"price": 141.22, "high_52w": 242.98, "low_52w": 118.25},
    )
    result = ctx.build_chat_context(
        session, user, "假如nvda回到最高点 我能赚多少钱", Currency.CNY,
    )
    assert "近 52 周最高价" in result.scenario_md
    assert "242.98 USD" in result.scenario_md
    assert "14,298.00 USD（+142.98%）" in result.scenario_md


def test_historic_high_without_quote_explains_missing(session, user, monkeypatch):
    p = _platform(session, user, "账户")
    _holding(
        session, user, p, symbol="NVDA", name="英伟达",
        quantity=100, cost_price=100, current_price=141.22,
        price_updated_at=datetime.utcnow(),
    )
    monkeypatch.setattr(ctx, "fetch_quote", lambda m, s: {"price": 141.22})
    result = ctx.build_chat_context(
        session, user, "假如nvda回到最高点 我能赚多少钱", Currency.CNY,
    )
    assert "未能计算" in result.scenario_md
    assert "请给出目标价" in result.scenario_md


def test_extract_target_price_trailing_particle():
    assert ctx.extract_target_price("250 USD/股 呢") == 250.0
    assert ctx.extract_target_price("250美元一股呢？") == 250.0
    assert ctx.extract_target_price("250 呢", bare_ok=True) == 250.0
    assert ctx.extract_target_price("250 呢") is None


def test_followup_new_price_replaces_old_scenario(session, user, monkeypatch):
    # 用户先给了 230，隔天换「250 USD/股 呢」：应以新价重算，不能沿用旧价。
    p = _platform(session, user, "账户")
    _holding(
        session, user, p, symbol="NVDA", name="NVIDIA Corp",
        quantity=100, cost_price=100, current_price=150,
        price_updated_at=datetime.utcnow(),
    )
    session.add(PortfolioChatMessage(
        user_id=user.id, role="user",
        content="假如 nvda 回到最高点 我能赚多少", status="completed",
    ))
    session.add(PortfolioChatMessage(
        user_id=user.id, role="assistant", content="请给出目标价", status="completed",
    ))
    session.add(PortfolioChatMessage(
        user_id=user.id, role="user", content="230 USD/股", status="completed",
    ))
    session.commit()

    captured = {}
    _fake_provider(monkeypatch, captured)
    message = portfolio_chat.start_question(
        session, user, "250 USD/股 呢", False, Currency.CNY, run_inline=True,
    )
    assert message.status == "completed"
    assert "25,000.00 USD" in captured["prompt"]
    assert "15,000.00 USD（+150.00%）" in captured["prompt"]
