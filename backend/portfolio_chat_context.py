"""首页全账户问答的上下文构建。

数字一律在 Python 侧精确汇总，模型只负责措辞；价格只来自 price_provider，
联网检索只用于新闻/事件（见 web_search）。
"""
import os
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlmodel import Session, select

from models import (
    AssetType, Currency, Holding, HoldingStatus, Market, Platform, User,
    cost_basis, has_valuation, market_value, profit,
)
from portfolio_context import build_account_context, get_to_cny_rates
from price_provider import fetch_quote

# 行情新鲜度：该秒数内视为仍可复用，避免每道题都重新抓价。
QUOTE_TTL_SECONDS = int(os.getenv("PORTFOLIO_CHAT_QUOTE_TTL_SECONDS", "300"))

LOOKUP_TERMS = (
    "多少股", "几股", "股数", "持股", "持有", "持仓", "仓位", "成本", "均价",
    "盈亏", "浮亏", "浮盈", "市值", "占比", "总资产", "总成本", "现金",
)
ACCOUNT_TERMS = (
    "我的", "账户", "持仓", "仓位", "总资产", "总成本", "总股数", "全账户", "现金",
)


@dataclass
class ChatContext:
    facts_md: str
    account_md: str
    data_as_of: str
    refresh_summary: Dict[str, Any]
    referenced_holdings: List[Holding]
    held_pairs: set
    all_holdings: List[Holding]
    scenario_md: str = ""


def _enum_value(value: Any) -> str:
    return value.value if hasattr(value, "value") else str(value)


def _money(value: Optional[float], currency: str, digits: int = 2) -> str:
    if value is None:
        return "未知"
    return f"{value:,.{digits}f} {currency}"


def _qty(value: float) -> str:
    return f"{value:g}"


def collect_referenced_holdings(question: str, holdings: List[Holding]) -> List[Holding]:
    """从提问里识别当前持仓中的标的；命中不到的留给调用方决定是否全量刷新。"""
    text = question or ""
    upper = text.upper()
    matched: List[Holding] = []
    for h in holdings:
        if h.status != HoldingStatus.open:
            continue
        symbol = (h.symbol or "").strip()
        name = (h.name or "").strip()
        hit = False
        if len(symbol) >= 2:
            pattern = r"(?<![A-Z0-9])" + re.escape(symbol.upper()) + r"(?![A-Z0-9])"
            if re.search(pattern, upper):
                hit = True
        if not hit and len(name) >= 2 and name in text:
            hit = True
        if hit:
            matched.append(h)
    return matched


def is_holdings_lookup(question: str, referenced: List[Holding]) -> bool:
    """纯持仓事实问题：有行情事实块即可回答，无需联网。"""
    q = question or ""
    if not any(term in q for term in LOOKUP_TERMS):
        return False
    return bool(referenced) or any(term in q for term in ACCOUNT_TERMS)


PRICE_TERMS = (
    "价格", "现价", "收盘", "股价", "报价", "多少钱", "涨跌", "涨幅", "跌幅",
    "市盈率", "市值", "最新价", "成交价", "quote", "price", "close",
)

# 常见英文词与金融缩写，避免把普通单词误当成股票代码。
TICKER_STOPWORDS = {
    "THE", "AND", "FOR", "YOU", "ARE", "NOT", "WHAT", "WHEN", "WHY", "HOW",
    "THIS", "THAT", "WITH", "FROM", "ABOUT", "HAVE", "WILL", "CAN", "COULD",
    "PRICE", "STOCK", "STOCKS", "MARKET", "CLOSE", "OPEN", "HIGH", "LOW",
    "QUOTE", "NEWS", "BUY", "SELL", "HOLD", "OK", "AI", "PE", "PB", "ROE",
    "EPS", "IPO", "ETF", "CEO", "CFO", "USD", "CNY", "HKD", "US", "HK",
    "IT", "IS", "AT", "IN", "ON", "TO", "OF", "BY", "AS", "BE", "DO", "IF",
    "OR", "SO", "UP", "WE", "MY", "ME", "NO", "ALL", "NOW", "ANY", "GET",
    "GDP", "CPI", "FED", "SEC", "YOY", "QOQ", "TTM", "RSI", "MACD", "KDJ",
    "MA", "EMA", "IPO", "QE", "PBOC", "ETF",
}

CURRENCY_BY_MARKET = {
    "US": "USD", "HK": "HKD", "A": "CNY", "ETF": "CNY", "FUND": "CNY",
    "CRYPTO": "USD",
}


def is_price_question(question: str) -> bool:
    q = (question or "").lower()
    return any(term.lower() in q for term in PRICE_TERMS)


def extract_ticker_candidates(question: str) -> List[Dict[str, Any]]:
    """从问题中抽取可能的代码/标的；只给候选，能否取到行情由行情接口验证。

    字母代码先试美股、再试加密货币；6 位数字试 A 股/场外基金；3–5 位数字试港股。
    数字后紧跟「年/月/日/点/%」时视为日期或涨跌幅，不当作代码。
    """
    text = question or ""
    out: List[Dict[str, Any]] = []
    seen = set()

    def add(symbol: str, markets: List[str]) -> None:
        key = (symbol.upper(), tuple(markets))
        if key in seen:
            return
        seen.add(key)
        out.append({"symbol": symbol.upper(), "markets": list(markets)})

    for match in re.finditer(r"(?<![A-Za-z0-9])([A-Za-z]{1,5})(?![A-Za-z0-9])", text):
        token = match.group(1)
        upper = token.upper()
        if len(upper) < 2:
            continue
        if upper in TICKER_STOPWORDS:
            continue
        add(upper, ["US", "CRYPTO"])

    for match in re.finditer(r"(?<![A-Za-z0-9])(\d{1,6})(?![A-Za-z0-9])", text):
        raw = match.group(1)
        tail = text[match.end():match.end() + 1]
        if tail in ("年", "月", "日", "点", "%", "％"):
            continue
        # 「240 美元/股」这类价格不是股票代码。
        after = text[match.end():match.end() + 3].lstrip()
        before = text[max(0, match.start() - 4):match.start()]
        if after.startswith(("美元", "美金", "USD", "元", "块", "刀", "股")):
            continue
        if before.endswith("$") or before.endswith(("涨到", "跌到", "目标价")):
            continue
        if len(raw) == 6:
            add(raw, ["A", "FUND"])
        elif 3 <= len(raw) <= 5:
            add(raw, ["HK"])

    return out


def fetch_market_quotes(
    candidates: List[Dict[str, Any]],
    held_pairs: set,
    max_items: int = 3,
) -> List[Dict[str, Any]]:
    """对未持有的候选标的现查行情；单条失败直接跳过。"""
    quotes: List[Dict[str, Any]] = []
    for candidate in candidates or []:
        if len(quotes) >= max_items:
            break
        symbol = (candidate.get("symbol") or "").upper().strip()
        markets = candidate.get("markets") or []
        if not symbol or not markets:
            continue
        if any((market, symbol) in held_pairs for market in markets):
            continue
        for market in markets:
            try:
                quote = fetch_quote(market, symbol)
            except Exception:
                quote = None
            if quote and quote.get("price") is not None:
                prev_close = quote.get("prev_close")
                quotes.append({
                    "market": market,
                    "symbol": symbol,
                    "name": (quote.get("name") or "").strip(),
                    "price": float(quote["price"]),
                    "prev_close": float(prev_close) if prev_close is not None else None,
                    "quoted_at": quote.get("quoted_at") or "",
                })
                break
    return quotes


def build_market_quote_facts(quotes: List[Dict[str, Any]]) -> str:
    """非持仓行情的独立事实块；价格来自行情接口，不是检索结果。"""
    if not quotes:
        return ""
    lines = [
        "## 非持仓行情（系统行情接口，仅供参考）",
        "- 以下标的不在当前持仓中；价格来自行情接口，不是模型检索结果。",
        "- 「最新价」是接口最近成交/收盘价；「昨收」是上一交易日收盘价。"
        "回答「昨天收盘价」时先看行情时间的日期：若行情时间早于今天，最新价即该交易日收盘价；否则用昨收。",
    ]
    for quote in quotes:
        currency = CURRENCY_BY_MARKET.get(quote["market"], "")
        name = f"，名称：{quote['name']}" if quote.get("name") else ""
        parts = [f"- {quote['symbol']}（{quote['market']}:{quote['symbol']}{name}）"]
        parts.append(f"最新价 {_money(quote['price'], currency)}")
        if quote.get("quoted_at"):
            parts.append(f"行情时间 {quote['quoted_at']}")
        if quote.get("prev_close") is not None:
            parts.append(f"昨收 {_money(quote['prev_close'], currency)}")
        parts.append("非持仓，仅市场参考")
        lines.append(parts[0] + "：" + "；".join(parts[1:]) + "。")
    return "\n".join(lines)


SCENARIO_HINTS = (
    "涨到", "跌到", "达到", "变成", "目标价", "如果", "假如", "若",
    "能赚", "赚多少", "盈利多少", "收益多少", "值多少", "市值多少",
)


def extract_target_price(question: str) -> Optional[float]:
    """从「如果涨到 240 美元/股」这类问题里取目标价；取不到返回 None。"""
    q = question or ""
    if not any(hint in q for hint in SCENARIO_HINTS):
        return None
    patterns = (
        r"(?:涨到|跌到|达到|变成|目标价(?:是|为)?|到)\s*\$?\s*(\d+(?:\.\d+)?)",
        r"\$\s*(\d+(?:\.\d+)?)",
        r"(\d+(?:\.\d+)?)\s*(?:美元|美金|USD|刀|块)(?:\s*(?:/股|每股|一股))?",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, q, re.I):
            try:
                value = float(match.group(1))
            except (TypeError, ValueError):
                continue
            if 0 < value < 10_000_000:
                return value
    return None


def build_scenario_facts(
    referenced: List[Holding],
    target_price: Optional[float],
) -> str:
    """按用户给出的目标价预先算好情景盈亏，避免让模型自己做换算。"""
    if target_price is None or not referenced:
        return ""
    groups: Dict[tuple, Dict[str, Any]] = {}
    for h in referenced:
        if h.status != HoldingStatus.open:
            continue
        if h.manual_value is not None or not (h.symbol or "").strip() or h.market == Market.NONE:
            continue
        key = (_enum_value(h.market), h.symbol.upper(), _enum_value(h.currency))
        g = groups.setdefault(key, {
            "market": _enum_value(h.market),
            "symbol": h.symbol.upper(),
            "currency": _enum_value(h.currency),
            "name": (h.name or "").strip() or h.symbol.upper(),
            "qty": 0.0, "qty_missing": False,
            "cost": 0.0, "cost_missing": False,
            "mv": 0.0,
        })
        if h.quantity is None:
            g["qty_missing"] = True
        else:
            g["qty"] += float(h.quantity)
        cb = cost_basis(h)
        if cb is None:
            g["cost_missing"] = True
        else:
            g["cost"] += float(cb)
        if has_valuation(h):
            g["mv"] += market_value(h)

    lines: List[str] = ["## 情景测算（后端按给定目标价计算，勿重算）"]
    produced = False
    for g in groups.values():
        if g["qty_missing"] or g["qty"] <= 0:
            continue
        cur = g["currency"]
        target_mv = target_price * g["qty"]
        parts = [
            f"- {g['symbol']}（{g['market']}:{g['symbol']}）· {cur}："
            f"持股 {_qty(g['qty'])}；目标价 {_money(target_price, cur)}/股"
            f"→ 目标市值 {_money(target_mv, cur)}"
        ]
        if g["cost_missing"] or g["cost"] <= 0:
            parts.append("平均成本未知，无法计算盈利")
        else:
            avg = g["cost"] / g["qty"]
            pnl = target_mv - g["cost"]
            pct = pnl / g["cost"] * 100
            parts.append(
                f"平均成本 {_money(avg, cur)}/股；相对总成本盈利 "
                f"{_money(pnl, cur)}（{pct:+.2f}%）"
            )
            parts.append(f"相对当前市值变化 {_money(target_mv - g['mv'], cur)}")
        parts.append("未计交易费用与税费")
        lines.append(parts[0] + "；" + "；".join(parts[1:]) + "。")
        produced = True
    if not produced:
        return ""
    return "\n".join(lines)


def refresh_quotes(session: Session, holdings: List[Holding]) -> Dict[str, Any]:
    """只刷新给定持仓中过期的行情；单条失败保留旧价，不抛异常。"""
    now = datetime.utcnow()
    results: List[Dict[str, Any]] = []
    refreshed = failed = skipped = 0
    for h in holdings:
        if h.status != HoldingStatus.open:
            continue
        symbol = (h.symbol or "").strip()
        if h.manual_value is not None or not symbol or h.market == Market.NONE:
            continue
        if (
            h.price_updated_at is not None
            and (now - h.price_updated_at).total_seconds() < QUOTE_TTL_SECONDS
        ):
            skipped += 1
            continue
        quote = None
        try:
            quote = fetch_quote(_enum_value(h.market), symbol)
        except Exception:
            quote = None
        if quote and quote.get("price") is not None:
            h.current_price = quote["price"]
            h.prev_close = quote.get("prev_close")
            h.price_updated_at = now
            session.add(h)
            refreshed += 1
            results.append({
                "id": h.id, "symbol": symbol,
                "market": _enum_value(h.market), "status": "ok",
            })
        else:
            failed += 1
            results.append({
                "id": h.id, "symbol": symbol,
                "market": _enum_value(h.market), "status": "failed",
            })
    if refreshed:
        session.commit()
    return {
        "checked": len(results),
        "refreshed": refreshed,
        "failed": failed,
        "skipped_fresh": skipped,
        "at": now.isoformat() + "Z",
        "results": results,
    }


def build_symbol_facts(
    holdings: List[Holding],
    platforms: Dict[int, str],
    display_currency: Currency,
    to_cny: Dict[Currency, float],
    refresh_summary: Optional[Dict[str, Any]] = None,
) -> str:
    """把跨账户同标的合并成精确事实块；缺失值显式标注，不补 0。"""
    failed_ids = {
        r.get("id")
        for r in ((refresh_summary or {}).get("results") or [])
        if r.get("status") == "failed"
    }
    groups: Dict[tuple, Dict[str, Any]] = {}
    manual: List[Holding] = []

    for h in holdings:
        if h.status != HoldingStatus.open:
            continue
        if h.manual_value is not None:
            if h.asset_type != AssetType.cash:
                manual.append(h)
            continue
        symbol = (h.symbol or "").strip()
        if not symbol or h.market == Market.NONE:
            continue
        market = _enum_value(h.market)
        currency = _enum_value(h.currency)
        key = (market, symbol.upper(), currency)
        g = groups.get(key)
        if g is None:
            g = {
                "market": market, "symbol": symbol.upper(), "currency": currency,
                "name": (h.name or "").strip() or symbol.upper(),
                "qty": 0.0, "qty_missing": False,
                "cost": 0.0, "cost_missing": False,
                "mv": 0.0, "mv_missing": False,
                "pnl": 0.0, "pnl_missing": False,
                "price": None, "price_at": None,
                "failed_refresh": False,
                "accounts": {},
            }
            groups[key] = g
        if not (h.name or "").strip() and g["name"] == g["symbol"]:
            g["name"] = g["symbol"]

        if h.quantity is None:
            g["qty_missing"] = True
        else:
            g["qty"] += float(h.quantity)
        cb = cost_basis(h)
        if cb is None:
            g["cost_missing"] = True
        else:
            g["cost"] += float(cb)
        if has_valuation(h):
            g["mv"] += market_value(h)
        else:
            g["mv_missing"] = True
        pnl = profit(h)
        if pnl is None:
            g["pnl_missing"] = True
        else:
            g["pnl"] += float(pnl)
        if h.current_price is not None:
            if g["price_at"] is None or (h.price_updated_at and h.price_updated_at > g["price_at"]):
                g["price"] = float(h.current_price)
                g["price_at"] = h.price_updated_at
        if h.id in failed_ids:
            g["failed_refresh"] = True

        acct = platforms.get(h.platform_id, f"#{h.platform_id}")
        a = g["accounts"].setdefault(
            acct, {"qty": 0.0, "qty_missing": False, "cost": 0.0, "cost_missing": False}
        )
        if h.quantity is None:
            a["qty_missing"] = True
        else:
            a["qty"] += float(h.quantity)
        if cb is None:
            a["cost_missing"] = True
        else:
            a["cost"] += float(cb)

    lines: List[str] = ["## 标的全账户合计（后端精确计算，勿重算）"]
    if refresh_summary:
        lines.append(
            f"- 行情刷新：成功 {refresh_summary.get('refreshed', 0)} 条，"
            f"失败 {refresh_summary.get('failed', 0)} 条，"
            f"{refresh_summary.get('skipped_fresh', 0)} 条在 {QUOTE_TTL_SECONDS} 秒内跳过；"
            f"刷新时间 {refresh_summary.get('at')}"
        )
    else:
        lines.append("- 行情刷新：本次未刷新，使用数据库中的最近价格")

    ordered = sorted(
        groups.values(),
        key=lambda g: g["mv"] * to_cny.get(Currency(g["currency"]), 1.0),
        reverse=True,
    )
    if not ordered:
        lines.append("- （暂无可按标的汇总的持仓）")

    for g in ordered:
        cur = g["currency"]
        lines.append("")
        lines.append(f"### {g['symbol']}（{g['market']}:{g['symbol']}）· {cur} · {g['name']}")
        if g["qty_missing"]:
            lines.append(f"- 总股数：{_qty(g['qty'])}（部分持仓数量缺失）")
        else:
            lines.append(f"- 总股数：{_qty(g['qty'])}")

        if g["cost"] == 0 and g["cost_missing"]:
            lines.append("- 总成本：未知（成本价与投入成本均缺失）")
        else:
            cost_text = _money(g["cost"], cur)
            if g["cost_missing"]:
                cost_text += "（部分持仓成本未知）"
            avg = (
                g["cost"] / g["qty"]
                if g["qty"] and not g["qty_missing"] and g["qty"] > 0
                else None
            )
            suffix = f"（均价 {_money(avg, cur)}）" if avg is not None else ""
            lines.append(f"- 总成本：{cost_text}{suffix}")

        if g["price"] is None:
            lines.append("- 最新价：缺失（未获取到行情）")
        else:
            at = (g["price_at"].isoformat() + "Z") if g["price_at"] else "时间未知"
            note = "；本次刷新失败，使用上次价格" if g["failed_refresh"] else ""
            lines.append(f"- 最新价：{_money(g['price'], cur)}（行情时间 {at}{note}）")

        if g["mv_missing"] and g["mv"] == 0:
            lines.append("- 市值：缺失（缺现价）")
        else:
            mv_text = _money(g["mv"], cur)
            if g["mv_missing"]:
                mv_text += "（部分缺失）"
            lines.append(f"- 市值：{mv_text}")

        if g["pnl_missing"]:
            lines.append(f"- 未实现盈亏：{_money(g['pnl'], cur)}（部分，另有持仓成本未知）")
        else:
            pct = (g["pnl"] / g["cost"] * 100) if g["cost"] > 0 else None
            pct_text = f"（{pct:+.2f}%）" if pct is not None else ""
            lines.append(f"- 未实现盈亏：{_money(g['pnl'], cur)}{pct_text}")

        acct_parts = []
        for name, a in sorted(g["accounts"].items()):
            q = _qty(a["qty"]) if not a["qty_missing"] else "数量缺失"
            c = _money(a["cost"], cur) if not a["cost_missing"] else "成本未知"
            acct_parts.append(f"{name} {q} 股，成本 {c}")
        lines.append("- 账户明细：" + "；".join(acct_parts))

    if manual:
        lines.append("")
        lines.append("### 手填估值资产（无实时行情，不参与行情盈亏计算）")
        for h in sorted(
            manual,
            key=lambda x: float(x.manual_value or 0)
            * to_cny.get(Currency(_enum_value(x.currency)), 1.0),
            reverse=True,
        ):
            name = (h.name or "").strip() or (h.symbol or "未命名")
            acct = platforms.get(h.platform_id, f"#{h.platform_id}")
            lines.append(
                f"- {name}（账户：{acct}）："
                f"{_money(float(h.manual_value or 0), _enum_value(h.currency))}（手填）"
            )

    lines.append("")
    lines.append(
        "- 口径：同一代码在不同市场分开统计；不同币种不跨币种相加；"
        "手填估值资产不参与行情盈亏计算。"
    )
    return "\n".join(lines)


def build_chat_context(
    session: Session,
    user: User,
    question: str,
    display_currency: Currency,
    context_hint: str = "",
    target_price: Optional[float] = None,
) -> ChatContext:
    holdings = list(
        session.exec(select(Holding).where(Holding.user_id == user.id)).all()
    )
    platforms = {
        p.id: p.name
        for p in session.exec(select(Platform).where(Platform.user_id == user.id)).all()
    }
    referenced = collect_referenced_holdings(question, holdings)
    # 短追问（如「不扣税」「平均成本多少」）沿用上一轮提到的标的，避免丢掉上下文。
    if not referenced and context_hint and len((question or "").strip()) <= 40:
        referenced = collect_referenced_holdings(context_hint, holdings)
    open_holdings = [h for h in holdings if h.status == HoldingStatus.open]
    held_pairs = {
        (_enum_value(h.market), (h.symbol or "").upper())
        for h in open_holdings
        if (h.symbol or "").strip() and h.market != Market.NONE
    }
    targets = referenced or open_holdings
    refresh_summary = refresh_quotes(session, targets)
    to_cny, _usdcny, _fx_updated_at = get_to_cny_rates(session)
    facts = build_symbol_facts(holdings, platforms, display_currency, to_cny, refresh_summary)
    scenario = build_scenario_facts(referenced, target_price)
    account = build_account_context(session, user, display_currency, compact=True)
    now = datetime.utcnow()
    data_as_of = (
        f"{now:%Y-%m-%d %H:%M} UTC（行情刷新：成功 {refresh_summary['refreshed']}，"
        f"失败 {refresh_summary['failed']}，{refresh_summary['skipped_fresh']} 条在 "
        f"{QUOTE_TTL_SECONDS} 秒内跳过）"
    )
    return ChatContext(
        facts_md=facts,
        account_md=account,
        data_as_of=data_as_of,
        refresh_summary=refresh_summary,
        referenced_holdings=referenced,
        held_pairs=held_pairs,
        all_holdings=holdings,
        scenario_md=scenario,
    )