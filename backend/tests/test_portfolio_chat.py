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