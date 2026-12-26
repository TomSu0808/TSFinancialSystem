"""区间历史盈亏 / 月份窗口回归。"""
import json
from datetime import date, datetime, timedelta

from models import DailyPnl, Platform, Transaction
import portfolio_chat_context as ctx
import portfolio_history as ph

TO_CNY = None
TODAY = date(2026, 12, 24)


def _pnl_row(session, user_id, day, pnl_cny, details=None):
    row = DailyPnl(
        user_id=user_id, day=day, pnl_cny=pnl_cny,
        details_json=json.dumps(details or []),
    )
    session.add(row)
    session.commit()
    return row


def _detail(symbol, cumulative, ts):
    return {
        "symbol": symbol, "asset_type": "stock", "currency": "USD",
        "cumulative": cumulative, "fx_rate": 7.0, "excluded": False,
    }


def test_parse_periods_handles_open_ended_and_multi_month():
    assert ph.parse_periods("我11月份所有持仓最高盈利了多少钱", TODAY) == [
        (date(2026, 11, 1), date(2026, 11, 30), "2026-11")
    ]
    assert ph.parse_periods("我11月和12月各赚或者亏了多少钱", TODAY) == [
        (date(2026, 11, 1), date(2026, 11, 30), "2026-11"),
        (date(2026, 12, 1), date(2026, 12, 24), "2026-12"),
    ]
    assert ph.parse_periods("我11月到现在一共亏了多少钱", TODAY) == [
        (date(2026, 11, 1), date(2026, 12, 24), "2026-11-01 至今")
    ]
    assert ph.parse_periods("确认11月1日往后的", TODAY) == [
        (date(2026, 11, 1), date(2026, 12, 24), "2026-11-01 至今")
    ]


def test_txn_window_accepts_month_and_followup(session, user, monkeypatch):
    monkeypatch.setattr(ctx, "local_today", lambda: TODAY)
    assert ctx.resolve_txn_window("我11月到现在买了多少股票", today=TODAY)[:2] == (
        "2026-11-01", "2026-12-24",
    )
    assert ctx.resolve_txn_window("确认11月1日往后的", today=TODAY)[:2] == (
        "2026-11-01", "2026-12-24",
    )


def test_peak_profit_from_recorded_daily_pnl(session, user):
    # 11月已记录：10/31 累计 1000（CNY 7000）→ 11/1 持平 → 11/2 峰值 1500 → 11/3 1200
    _pnl_row(session, user.id, "2026-10-31", None, [_detail("NVDA", 1000, "t")])
    _pnl_row(session, user.id, "2026-11-01", 0, [_detail("NVDA", 1000, "t")])
    _pnl_row(session, user.id, "2026-11-02", 500, [_detail("NVDA", 1500, "t")])
    _pnl_row(session, user.id, "2026-11-03", -300, [_detail("NVDA", 1200, "t")])

    facts = ph.build_history_facts(
        session, user, "我11月份所有持仓最高盈利了多少钱", today=date(2026, 11, 3),
    )
    assert "累计盈亏最高：10,500.00 CNY（2026-11-02）" in facts
    assert "区间净盈亏：200.00 CNY" in facts
    assert "盈利日合计 500.00 CNY" in facts
    assert "亏损日合计 -300.00 CNY" in facts
    assert "已记录 3 天" in facts
    assert "缺失 0 天" in facts


def test_missing_day_recomputed_from_history_quotes(session, user, monkeypatch):
    p = Platform(user_id=user.id, name="账户")
    session.add(p)
    session.commit()
    session.refresh(p)
    h = ctx_holding(session, user, p)
    session.add(Transaction(
        user_id=user.id, platform_id=p.id, holding_id=h.id, date="2026-10-01",
        action="buy", symbol="NVDA", name="英伟达", currency="USD",
        quantity=100, price=100,
    ))
    session.commit()
    # 11/2、11/3 没有每日记录，但能按当时收盘价重算；11/4 缺价格标缺失
    monkeypatch.setattr(
        ph.price_provider, "fetch_daily_bars",
        lambda m, s, count=90: [
            {"day": "2026-11-01", "close": 110.0},
            {"day": "2026-11-02", "close": 120.0},
            {"day": "2026-11-03", "close": 115.0},
        ],
    )
    monkeypatch.setattr(ph.fx_provider, "fetch_historical_usdcny", lambda d: 7.0)

    facts = ph.build_history_facts(
        session, user, "我11月到现在一共赚了多少钱", today=date(2026, 11, 4),
    )
    assert "按当时收盘价重算" in facts
    # 11/2 累计 (120-100)*100*7=14000；11/3 (115-100)*100*7=10500；11/4 缺失
    assert "14,000.00 CNY" in facts
    assert "缺失日期" in facts and "2026-11-04" in facts
    assert "未能计算" not in facts


def ctx_holding(session, user, platform):
    from models import Holding
    h = Holding(
        user_id=user.id, platform_id=platform.id, currency="USD", market="US",
        symbol="NVDA", name="英伟达", quantity=100, cost_price=100,
        current_price=150, price_updated_at=datetime.utcnow(), status="open",
    )
    session.add(h)
    session.commit()
    session.refresh(h)
    return h


def test_monthly_net_summary_uses_two_periods(session, user):
    _pnl_row(session, user.id, "2026-11-05", 100, [_detail("NVDA", 100, "t")])
    _pnl_row(session, user.id, "2026-12-02", -60, [_detail("NVDA", 40, "t")])
    facts = ph.build_history_facts(
        session, user, "我11月和12月各赚或者亏了多少钱", today=TODAY,
    )
    assert "2026-11" in facts and "2026-12" in facts
    assert facts.count("区间净盈亏") == 2


def test_history_question_reaches_prompt(session, user, monkeypatch):
    import portfolio_chat
    import portfolio_chat_context

    p = Platform(user_id=user.id, name="账户")
    session.add(p)
    session.commit()
    session.refresh(p)
    h = ctx_holding(session, user, p)
    _pnl_row(session, user.id, "2026-11-02", 500, [
        {"symbol": "NVDA", "asset_type": "stock", "currency": "USD",
         "cumulative": 1500, "fx_rate": 7.0, "excluded": False},
    ])
    monkeypatch.setattr(portfolio_chat_context, "local_today", lambda: TODAY)
    monkeypatch.setattr(ph.price_provider, "fetch_daily_bars", lambda m, s, count=90: None)
    monkeypatch.setattr(ph.fx_provider, "fetch_historical_usdcny", lambda d: None)
    monkeypatch.setattr(portfolio_chat_context, "refresh_quotes", lambda s, hs: {
        "checked": 0, "refreshed": 0, "failed": 0, "skipped_fresh": 0,
        "at": "now", "results": [],
    })
    captured = {}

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
            status="completed", output_text="按记录，11 月最高累计盈亏 10,500.00 CNY（2026-11-02）。",
            output=[], usage=None,
        ),
    )
    message = portfolio_chat.start_question(
        session, user, "我11月份所有持仓最高盈利了多少钱",
        False, portfolio_chat.Currency.CNY, run_inline=True,
    )
    assert message.status == "completed"
    assert "## 历史盈亏" in captured["prompt"]
    assert "累计盈亏最高：10,500.00 CNY（2026-11-02）" in captured["prompt"]


def _open_question_fixture(session, user, monkeypatch):
    """构造一只 NVDA 持仓 + 10/1 买入流水 + 每日收盘价；11 月有涨有跌。"""
    from models import Holding

    p = Platform(user_id=user.id, name="富途")
    session.add(p)
    session.commit()
    session.refresh(p)
    h = Holding(
        user_id=user.id, platform_id=p.id, currency="USD", market="US",
        symbol="NVDA", name="英伟达", quantity=100, cost_price=100,
        current_price=125, price_updated_at=datetime.utcnow(), status="open",
    )
    session.add(h)
    session.commit()
    session.refresh(h)
    session.add(Transaction(
        user_id=user.id, platform_id=p.id, holding_id=h.id, date="2026-10-01",
        action="buy", symbol="NVDA", name="英伟达", currency="USD",
        quantity=100, price=100,
    ))
    session.commit()

    start = date(2026, 10, 1)

    def price(day):
        if day.month == 11:
            if day.day <= 10:
                return 109 + (day.day - 1) * 0.9
            if day.day <= 20:
                return 117.1 - (day.day - 10) * 0.5
            return 112.1 + (day.day - 20) * 0.79
        if day.month == 12:
            return 120 + (day.day - 1) * 0.22 - (2.5 if day.day > 15 else 0)
        return 100 + (day - start).days * 0.3

    bars = []
    d = start
    while d <= TODAY:
        bars.append({"day": d.isoformat(), "close": price(d)})
        d += timedelta(days=1)

    monkeypatch.setattr(ph.price_provider, "fetch_daily_bars", lambda m, s, count=90: bars)
    monkeypatch.setattr(ph.fx_provider, "fetch_historical_usdcny", lambda day: 7.0)
    return price


def _reference_series(price):
    start = date(2026, 10, 1)
    out = {}
    d = start
    from datetime import timedelta as td
    while d <= TODAY:
        out[d] = round((price(d) - 100) * 100 * 7.0, 2)
        d += td(days=1)
    return out


def test_four_open_questions_with_recomputed_history(session, user, monkeypatch):
    price = _open_question_fixture(session, user, monkeypatch)
    ref = _reference_series(price)

    # 1) 11 月所有持仓最高盈利：11 月内累计盈亏最高的一天
    f1 = ph.build_history_facts(session, user, "我11月份所有持仓最高盈利了多少钱", today=TODAY)
    nov_days = [d for d in ref if d.month == 11]
    peak_day = max(nov_days, key=lambda d: ref[d])
    assert f"区间内累计盈亏最高：{ref[peak_day]:,.2f} CNY（{peak_day.isoformat()}）" in f1

    # 2) 11 月和 12 月各赚或者亏了多少：分别给两段净盈亏
    nov_net = ref[date(2026, 11, 30)] - ref[date(2026, 10, 31)]
    dec_days = [d for d in ref if d.month == 12]
    dec_net = ref[dec_days[-1]] - ref[date(2026, 11, 30)]
    f2 = ph.build_history_facts(session, user, "我11月和12月各赚或者亏了多少钱", today=TODAY)
    assert "### 2026-11" in f2 and "### 2026-12" in f2
    assert f"区间净盈亏：{nov_net:,.2f} CNY" in f2
    assert f"区间净盈亏：{dec_net:,.2f} CNY" in f2

    # 3) 11 月到现在一共亏了多少：净盈亏 + 亏损日合计
    period = [d for d in ref if date(2026, 11, 1) <= d <= TODAY]
    net = ref[TODAY] - ref[date(2026, 10, 31)]
    loss_sum = 0.0
    prev = ref[date(2026, 10, 31)]
    gain_sum = 0.0
    for d in period:
        delta = ref[d] - prev
        if delta > 0:
            gain_sum += delta
        elif delta < 0:
            loss_sum += delta
        prev = ref[d]
    f3 = ph.build_history_facts(session, user, "我11月到现在一共亏了多少钱", today=TODAY)
    assert f"区间净盈亏：{net:,.2f} CNY" in f3
    assert f"亏损日合计 {loss_sum:,.2f} CNY" in f3
    assert "缺失 0 天" in f3

    # 4) 11 月到现在一共赚了多少：同一净盈亏 + 盈利日合计
    f4 = ph.build_history_facts(session, user, "我11月到现在一共赚了多少钱", today=TODAY)
    assert f"区间净盈亏：{net:,.2f} CNY" in f4
    assert f"盈利日合计 {gain_sum:,.2f} CNY" in f4
