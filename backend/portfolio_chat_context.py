"""首页全账户问答的上下文构建。

数字一律在 Python 侧精确汇总，模型只负责措辞；价格只来自 price_provider，
联网检索只用于新闻/事件（见 web_search）。
"""
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from sqlmodel import Session, select

from config import AUTO_REFRESH_TIMEZONE
from models import (
    AssetType, Currency, Holding, HoldingStatus, Market, Platform, Transaction,
    TxnAction, User, cost_basis, has_valuation, market_value, profit,
)
from portfolio_context import build_account_context, get_to_cny_rates
from price_provider import fetch_quote
import portfolio_history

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
    txn_md: str = ""
    history_md: str = ""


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


def holdings_for_resolved_symbols(
    holdings: List[Holding],
    resolved: List[Dict[str, Any]],
) -> List[Holding]:
    """把已解析的 (market, symbol) 映射回持仓。

    持仓名常是导入时的英文名（如 NVIDIA Corp），用户却用中文名（英伟达）提问；
    按名称匹配会落空，需要先解析出代码再反查持仓，情景测算才有标的可算。
    """
    pairs = set()
    for item in resolved or []:
        symbol = str(item.get("symbol") or "").upper().strip()
        if not symbol:
            continue
        markets = item.get("markets") or ([item["market"]] if item.get("market") else [])
        for market in markets:
            pairs.add((str(market or "").upper(), symbol))
    if not pairs:
        return []
    return [
        h for h in holdings
        if h.status == HoldingStatus.open
        and (_enum_value(h.market), (h.symbol or "").upper()) in pairs
    ]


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

# 「回到最高点」类问法：没有历史最高价数据源，只能请用户给目标价。
HISTORIC_HIGH_TERMS = ("最高点", "最高价", "历史最高", "前高", "新高", "最高位")


# 只有价格本身、没有情景词的追问（用户被问到目标价后只回「230美元一股」）。
# 必须带币种或「/股」单位，裸数字（「230」）不猜，避免把数量/天数当目标价。
BARE_PRICE_RE = re.compile(
    r"^\s*[\$￥]?\s*(\d+(?:\.\d+)?)\s*(美元|美金|usd|刀|块)?\s*(?:/股|每股|一股)?"
    r"\s*[。.!！?？]?\s*$",
    re.I,
)


# 追问句尾常见的语气词与标点：「250 USD/股 呢？」「230吧」。
FOLLOWUP_TAIL_RE = re.compile(r"(?:呢|吧|啊|呀|嘛|哈|的话|的话呢|的话呢？)$")
EDGE_PUNCT_RE = re.compile(r"^[\s。．.！!？?~～…]+|[\s。．.！!？?~～…]+$")


def _strip_followup_tail(q: str) -> str:
    text = EDGE_PUNCT_RE.sub("", q or "")
    text = FOLLOWUP_TAIL_RE.sub("", text)
    return EDGE_PUNCT_RE.sub("", text).strip()


def _bare_price_followup(q: str, bare_ok: bool = False) -> Optional[float]:
    text = _strip_followup_tail(q)
    match = BARE_PRICE_RE.match(text)
    if not match:
        return None
    has_unit = (
        match.group(2)
        or any(unit in text for unit in ("/股", "每股", "一股"))
        or text.lstrip()[:1] in ("$", "￥")
    )
    if not has_unit and not bare_ok:
        return None
    try:
        value = float(match.group(1))
    except (TypeError, ValueError):
        return None
    return value if 0 < value < 10_000_000 else None


def extract_target_price(question: str, bare_ok: bool = False) -> Optional[float]:
    """从「如果涨到 240 美元/股」这类问题里取目标价；取不到返回 None。

    bare_ok=True 时接受裸数字（「230」）；只在上一轮明确问过目标价/最高点的
    追问里开启，避免把数量、天数当成价格。
    """
    q = question or ""
    if not any(hint in q for hint in SCENARIO_HINTS):
        # 上一轮问的是「回到最高点」、用户这一轮只补目标价的情形。
        return _bare_price_followup(q, bare_ok=bare_ok)
    patterns = (
        r"(?:涨到|跌到|涨至|跌至|达到|变成|目标价(?:是|为)?|到)\s*了?\s*\$?\s*(\d+(?:\.\d+)?)",
        r"\$\s*(\d+(?:\.\d+)?)",
        r"每股\s*\$?\s*(\d+(?:\.\d+)?)",
        r"(\d+(?:\.\d+)?)\s*(?:美元|美金|USD|刀|块)(?:\s*(?:/股|每股|一股))?",
        # 「210 一股」这类不带币种单位、只跟「一股/每股」的口语写法。
        r"(\d+(?:\.\d+)?)\s*(?:/股|每股|一股)",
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
    target_map: Optional[Dict[tuple, float]] = None,
    price_label: str = "目标价",
) -> str:
    """按用户给出的目标价（或逐标的的 52 周最高价）预先算好情景盈亏，避免模型换算。

    给了目标价却算不出来时，不返回空块，而是写成「未能计算 + 原因」，
    这样模型能照实说明卡在哪，而不是笼统地说事实块缺失。
    """
    if target_price is None and not target_map:
        return ""
    if not referenced:
        shown = (
            _money(target_price, "USD") if target_price is not None else price_label
        )
        return (
            "## 情景测算（未能计算）\n\n"
            f"- 没有识别到可测算的持仓标的，无法给出 {shown} 下的盈亏；"
            "请指出标的名称或代码。\n"
            "- 不得自行用股数×价差估算。"
        )
    groups: Dict[tuple, Dict[str, Any]] = {}
    skipped: List[str] = []
    for h in referenced:
        if h.status != HoldingStatus.open:
            skipped.append(
                f"- {(h.name or h.symbol or '未知标的')}：已平仓，不参与情景测算。"
            )
            continue
        if h.manual_value is not None:
            skipped.append(
                f"- {(h.name or h.symbol or '未知标的')}：记录为手填市值，"
                "没有持股数量，无法按目标价测算。"
            )
            continue
        if not (h.symbol or "").strip() or h.market == Market.NONE:
            skipped.append(
                f"- {(h.name or '未知标的')}：缺少标的代码或市场，无法取价测算。"
            )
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

    lines: List[str] = [
        f"## 情景测算（后端按{price_label}计算，勿重算）"
    ]
    produced = False
    for g in groups.values():
        if g["qty_missing"] or g["qty"] <= 0:
            skipped.append(
                f"- {g['symbol']}：持股数量缺失或为 0，无法算目标市值。"
            )
            continue
        price = (
            target_map.get((g["market"], g["symbol"]))
            if target_map is not None else target_price
        )
        if price is None:
            skipped.append(
                f"- {g['symbol']}：取不到{price_label}（行情源未返回），"
                "无法测算该标的。"
            )
            continue
        cur = g["currency"]
        target_mv = price * g["qty"]
        parts = [
            f"- {g['symbol']}（{g['market']}:{g['symbol']}）· {cur}："
            f"持股 {_qty(g['qty'])}；{price_label} {_money(price, cur)}/股"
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
        shown = (
            f"目标价 {_money(target_price, 'USD')}/股"
            if target_price is not None else price_label
        )
        return "\n".join(
            [
                "## 情景测算（未能计算）",
                "",
                f"{shown} 已确定，但以下持仓无法测算：",
                *skipped,
                "",
                "- 不得自行用股数×价差估算；请按上述原因向用户说明缺什么。",
            ]
        )
    if skipped:
        lines.append("")
        lines.append("### 以下标的不计入测算")
        lines.extend(skipped)
    return "\n".join(lines)


# 交易/操作类问题：需要流水事实，且不应触发联网检索。
TXN_TERMS = (
    "买入", "卖出", "买了", "卖了", "买过", "卖过", "买的", "卖的", "加仓",
    "减仓", "建仓", "清仓", "调仓", "交易", "操作", "定投", "复盘", "流水",
    "成交",
)
DEFAULT_TXN_DAYS = 30
# 每组每动作最多逐条列出的笔数；更早的只进汇总，避免 prompt 过长。
TXN_DETAIL_LIMIT = 8
# 只提到时间词时，还需「回顾操作」的意图；且不能只盯着某个标的
# （「上周英伟达怎么样」问的是行情，不是自己的流水）。
TXN_REVIEW_TERMS = (
    "做了", "干了", "表现", "怎么样", "如何", "情况", "回顾", "看看",
)
# 「成交量/交易量」是市场数据，不是自己的流水。
MARKET_VOLUME_TERMS = ("成交量", "交易量", "成交额", "交易额", "成交明细")


def is_transaction_question(question: str, referenced: int = 0) -> bool:
    q = question or ""
    if any(term in q for term in MARKET_VOLUME_TERMS):
        return False
    if any(term in q for term in TXN_TERMS):
        return True
    if referenced:
        return False
    if not any(term in q for term in TXN_REVIEW_TERMS):
        return False
    return _match_txn_window(q, local_today()) is not None


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _now() -> datetime:
    """当前时刻（UTC，带 tzinfo），便于测试替换。"""
    return datetime.now(timezone.utc)


def local_today(moment: Optional[datetime] = None) -> date:
    """「今天」按 AUTO_REFRESH_TIMEZONE 计算（默认 Asia/Shanghai）。

    交易日期是用户本地日期，直接用 UTC 会在北京时间 0–8 点算错一天。
    """
    moment = moment or _now()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        tz = ZoneInfo(AUTO_REFRESH_TIMEZONE)
    except Exception:
        tz = timezone.utc
    return moment.astimezone(tz).date()


def _prev_month_range(d: date) -> Tuple[date, date]:
    last_prev = _month_start(d) - timedelta(days=1)
    return _month_start(last_prev), last_prev


_CN_NUMERALS = {
    "一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}


def _parse_count(token: str) -> Optional[int]:
    """解析「3」「三」「十二」「二十」「两」这类数量词。"""
    token = (token or "").strip()
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token in ("十一", "十二"):
        return 10 + _CN_NUMERALS[token[-1]]
    if token.startswith("十"):
        rest = token[1:]
        return 10 + (_CN_NUMERALS.get(rest, 0) if rest else 0)
    if token.endswith("十"):
        return _CN_NUMERALS.get(token[0], 0) * 10
    return _CN_NUMERALS.get(token)


_COUNT = r"(\d+|[一二两三四五六七八九十]+)"


def _match_txn_window(question: str, today: date) -> Optional[Tuple[date, date, str]]:
    """解析问题里的显式时间词；没有时间词返回 None。以 today 为锚点。"""
    q = question or ""

    # 「过去/近/最近 N 天/周/个月」优先，避免被「一个月」的月规则截走。
    match = re.search(rf"(?:过去|近|最近)\s*{_COUNT}\s*(天|日)", q)
    if match:
        n = _parse_count(match.group(1))
        if n:
            n = max(1, min(n, 3650))
            return today - timedelta(days=n), today, f"近 {n} 天"
    match = re.search(rf"(?:过去|近|最近)\s*{_COUNT}\s*(?:个)?(?:周|星期|礼拜)", q)
    if match:
        n = _parse_count(match.group(1))
        if n:
            n = max(1, min(n, 520)) * 7
            return today - timedelta(days=n), today, f"近 {n} 天"
    match = re.search(rf"(?:过去|近|最近)\s*{_COUNT}\s*个?月", q)
    if match:
        n = _parse_count(match.group(1))
        if n:
            n = max(1, min(n, 120)) * 30
            return today - timedelta(days=n), today, f"近 {n} 天"

    if re.search(r"(?:上个?|前个?)(?:周|星期|礼拜)", q):
        this_monday = today - timedelta(days=today.weekday())
        return this_monday - timedelta(days=7), this_monday - timedelta(days=1), "上周"
    if re.search(r"本周|这周|这星期|这个?礼拜", q):
        return today - timedelta(days=today.weekday()), today, "本周"
    if re.search(r"过去一周|近一周|最近一周|过去7天|近7天|最近7天", q):
        return today - timedelta(days=7), today, "近 7 天"
    if re.search(r"上个?月|前个?月", q):
        start, end = _prev_month_range(today)
        return start, end, "上月"
    if re.search(r"本月|这个?月|这月", q):
        return _month_start(today), today, "本月"
    if re.search(r"过去一个月|近一个月|最近一个月", q):
        return today - timedelta(days=DEFAULT_TXN_DAYS), today, f"近 {DEFAULT_TXN_DAYS} 天"
    if re.search(r"去年", q):
        last_year = today.year - 1
        return (
            date(last_year, 1, 1), date(last_year, 12, 31), f"{last_year} 年",
        )
    if re.search(r"半年", q):
        return today - timedelta(days=182), today, "近 182 天"
    if re.search(r"今年|年初至今|过去一年|近一年|最近一年", q):
        return today.replace(month=1, day=1), today, "今年"

    # 月份类：「11月」「11月到现在」「11月1日往后」；可带年份或中文数字。
    month_match = re.search(
        r"(?:(\d{4})\s*年\s*)?(\d{1,2}|[一二三四五六七八九十]{1,2})\s*月"
        r"(?:\s*(\d{1,2})\s*[日号])?",
        q,
    )
    if month_match:
        token = month_match.group(2)
        if token.isdigit():
            month = int(token)
        elif token in ("十一", "十二"):
            month = 10 + _CN_NUMERALS[token[-1]]
        else:
            month = _CN_NUMERALS.get(token)
        if month and 1 <= month <= 12:
            year = int(month_match.group(1)) if month_match.group(1) else (
                today.year if month <= today.month else today.year - 1
            )
            day = int(month_match.group(3)) if month_match.group(3) else 1
            if not (1 <= day <= 31):
                day = 1
            start = date(year, month, day)
            if any(t in q for t in ("到现在", "到今天", "至今", "以来", "往后", "起", "开始")):
                return start, today, f"{start.isoformat()} 至今"
            last_day = (date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)) - timedelta(days=1)
            end = min(last_day, today)
            return start, end, f"{year}-{month:02d}"
    return None


def resolve_txn_window(
    question: str,
    today: Optional[Any] = None,
) -> Tuple[str, str, str]:
    """把问题里的时间词解析成 (起始日, 结束日, 标签)，以「今天」为锚点。

    没有时间词时默认最近 30 天；不解析模糊表述（「前段时间」按默认窗口）。
    """
    if today is None:
        today = local_today()
    if isinstance(today, datetime):
        today = today.date()
    window = _match_txn_window(question or "", today)
    if window is None:
        window = (today - timedelta(days=DEFAULT_TXN_DAYS), today, f"近 {DEFAULT_TXN_DAYS} 天")
    start, end, label = window
    return start.isoformat(), end.isoformat(), label


def _txn_net(txn: Transaction) -> Optional[float]:
    """成交金额（结算币种）；手填 amount 优先；缺价或缺汇率返回 None。

    - buy/sell：净现金流，量×价±费（跨币种再乘汇率）
    - dividend：实际到账，amount 优先，其次 quantity（与现金账本口径一致）
    - adjust：持仓校准无现金流，按「校准后数量 × 校准均价」给参考金额
    """
    if txn.action == TxnAction.adjust:
        if txn.quantity is None or txn.price is None:
            return None
        return float(txn.quantity) * float(txn.price)
    if txn.action == TxnAction.dividend:
        if txn.amount is not None and txn.amount > 0:
            return float(txn.amount)
        return float(txn.quantity) if txn.quantity is not None else None
    if txn.amount is not None:
        return float(txn.amount)
    if txn.quantity is None or txn.price is None:
        return None
    gross = float(txn.quantity) * float(txn.price)
    fee = float(txn.fee or 0.0)
    net = gross + fee if txn.action == TxnAction.buy else gross - fee
    cash_currency = txn.cash_currency
    if cash_currency is not None and cash_currency != txn.currency:
        if txn.fx_rate is None:
            return None
        net *= float(txn.fx_rate)
    return net


def build_transaction_facts(
    session: Session,
    user: User,
    date_from: str,
    date_to: str,
    label: str,
    to_cny: Dict[Currency, float],
) -> str:
    """窗口内交易流水事实块；只做精确汇总，缺失值显式标注。

    买卖金额按结算币种统计，不同币种不跨币种相加；另给一行 CNY 折算合计
    供「整体操作」评价使用。
    """
    txns = [
        t for t in session.exec(
            select(Transaction).where(
                Transaction.user_id == user.id,
                Transaction.date >= date_from,
                Transaction.date <= date_to,
            )
        ).all()
    ]
    platforms = {
        p.id: p.name
        for p in session.exec(select(Platform).where(Platform.user_id == user.id)).all()
    }
    lines = [f"## 交易流水（{date_from} 至 {date_to}，{label}；以今天为锚点）"]
    lines.append(
        "- 数据来自交易记录；金额为结算币种；手填净额优先于「量×价±费」；"
        "缺失值显式标注，不补 0。"
    )
    if not txns:
        lines.append(f"- 该窗口内没有交易记录（{date_from} 至 {date_to}）。")
        return "\n".join(lines)

    trade_actions = (TxnAction.buy, TxnAction.sell, TxnAction.adjust, TxnAction.dividend)
    cash_actions = (TxnAction.deposit, TxnAction.withdraw, TxnAction.cash_adjust)
    trades = sorted(
        [t for t in txns if t.action in trade_actions],
        key=lambda t: (t.date or "", t.id or 0),
    )
    cash_rows = [t for t in txns if t.action in cash_actions]
    if not trades:
        lines.append("- 该窗口内只有入金/出金或现金校准，没有买卖与分红记录。")
    else:
        lines.append(f"- 窗口内共 {len(trades)} 笔交易记录（不含入金/出金）。")

    groups: Dict[tuple, Dict[str, Any]] = {}
    for t in trades:
        currency = _enum_value(t.cash_currency or t.currency)
        key = ((t.symbol or "").strip().upper(), currency)
        g = groups.get(key)
        if g is None:
            g = {
                "symbol": (t.symbol or "").strip().upper(),
                "name": (t.name or "").strip(),
                "currency": currency,
                "actions": {},
            }
            groups[key] = g
        action = _enum_value(t.action)
        net = _txn_net(t)
        a = g["actions"].setdefault(
            action, {"count": 0, "qty": 0.0, "qty_missing": False,
                     "amount": 0.0, "amount_missing": False, "fee": 0.0, "rows": []},
        )
        a["count"] += 1
        if t.quantity is None:
            a["qty_missing"] = True
        else:
            a["qty"] += float(t.quantity)
        if net is None:
            a["amount_missing"] = True
        else:
            a["amount"] += net
        a["fee"] += float(t.fee or 0.0)
        a["rows"].append((t, net))

    action_label = {
        "buy": "买入", "sell": "卖出", "adjust": "持仓校准", "dividend": "分红/利息",
    }
    for g in groups.values():
        title = g["symbol"] or g["name"] or "未知标的"
        lines.append("")
        head = f"### {title}"
        if g["name"] and g["name"] != title:
            head += f" · {g['name']}"
        lines.append(head + f" · {g['currency']}")
        for action in ("buy", "sell", "adjust", "dividend"):
            a = g["actions"].get(action)
            if not a:
                continue
            label_text = action_label.get(action, action)
            if action == "adjust":
                last = a["rows"][-1][0]
                parts = [f"{label_text} {a['count']} 笔"]
                if last.quantity is None:
                    parts.append("校准后数量缺失")
                else:
                    parts.append(f"校准后数量 {_qty(float(last.quantity))} 股")
                if last.price is not None:
                    parts.append(f"均价 {_money(float(last.price), _enum_value(last.currency))}")
                if a["amount_missing"]:
                    parts.append("参考金额未知")
                lines.append("- " + "，".join(parts))
            else:
                parts = [f"{label_text} {a['count']} 笔"]
                if action != "dividend":
                    if a["qty_missing"]:
                        parts.append(f"合计 {_qty(a['qty'])} 股（部分数量缺失）")
                    elif a["qty"]:
                        parts.append(f"合计 {_qty(a['qty'])} 股")
                if a["amount_missing"]:
                    parts.append(f"金额 {_money(a['amount'], g['currency'])}（部分金额缺失）")
                else:
                    parts.append(f"金额 {_money(a['amount'], g['currency'])}")
                if a["fee"]:
                    parts.append(f"手续费 {_money(a['fee'], g['currency'])}")
                lines.append("- " + "，".join(parts))

            rows = a["rows"]
            omitted = max(0, len(rows) - TXN_DETAIL_LIMIT)
            for t, net in rows[omitted:]:
                acct = platforms.get(t.platform_id, f"#{t.platform_id}")
                bits = [f"{t.date} {label_text}"]
                if t.action == TxnAction.adjust:
                    bits.append("数量缺失" if t.quantity is None else f"{_qty(float(t.quantity))} 股")
                    if t.price is not None:
                        bits.append(f"@ 均价 {_money(float(t.price), _enum_value(t.currency))}")
                elif t.action == TxnAction.dividend:
                    if t.quantity is not None:
                        bits.append(f"{_qty(float(t.quantity))} 份/股")
                else:
                    if t.quantity is None:
                        bits.append("数量缺失")
                    else:
                        bits.append(f"{_qty(float(t.quantity))} 股")
                    if t.price is not None:
                        bits.append(f"@ {_money(float(t.price), _enum_value(t.currency))}")
                if net is None:
                    bits.append("金额未知")
                elif t.action == TxnAction.adjust:
                    bits.append(f"参考金额 {_money(net, g['currency'])}（非现金流）")
                else:
                    bits.append(f"= {_money(net, g['currency'])}")
                if t.fee:
                    bits.append(f"费 {_money(float(t.fee), _enum_value(t.currency))}")
                bits.append(f"账户：{acct}")
                lines.append("  - " + "，".join(bits))
            if omitted:
                lines.append(f"  - （另有 {omitted} 笔较早记录未逐条列出，已计入上方汇总）")

    if cash_rows:
        deposits = [t for t in cash_rows if _enum_value(t.action) == "deposit"]
        withdraws = [t for t in cash_rows if _enum_value(t.action) == "withdraw"]
        bits = [f"另含现金流水 {len(cash_rows)} 笔（不计入买卖统计）"]
        if deposits:
            bits.append(f"入金 {len(deposits)} 笔")
        if withdraws:
            bits.append(f"出金 {len(withdraws)} 笔")
        lines.append("")
        lines.append("- " + "；".join(bits) + "。")

    total_cny = 0.0
    complete = True
    saw_buy = False
    for g in groups.values():
        buy = g["actions"].get("buy")
        if not buy:
            continue
        saw_buy = True
        rate = to_cny.get(Currency(g["currency"]), None)
        if rate is None or buy["amount_missing"]:
            complete = False
            continue
        total_cny += buy["amount"] * rate
    if saw_buy:
        lines.append("")
        if complete and total_cny:
            lines.append(
                f"- 买入金额合计约 {total_cny:,.2f} CNY（按当前汇率折算，仅用于看总投入规模）。"
            )
        else:
            lines.append(
                "- 买入金额跨币种合计：存在缺失金额或未知汇率，未给出折算合计。"
            )
    comparison = _buy_vs_latest_lines(session, user, groups)
    if comparison:
        lines.append("")
        lines.append("### 窗口内买入标的的现价对照（后端计算，勿重算）")
        lines.extend(comparison)
    lines.append(
        "- 本块只描述「发生了什么」，不评价决策质量；评价要求见提示词。"
    )
    return "\n".join(lines)


def _buy_vs_latest_lines(
    session: Session,
    user: User,
    groups: Dict[tuple, Dict[str, Any]],
) -> List[str]:
    """窗口内买入均价 vs 当前持仓最新价，供「买得怎么样」评价引用。

    只比较有数量、有成交价的买入；取不到现价就不出现该项。
    """
    prices: Dict[tuple, Tuple[float, Optional[datetime]]] = {}
    for h in session.exec(
        select(Holding).where(
            Holding.user_id == user.id, Holding.status == HoldingStatus.open,
        )
    ).all():
        symbol = (h.symbol or "").strip().upper()
        if not symbol or h.current_price is None:
            continue
        key = (symbol, _enum_value(h.currency))
        prices[key] = (float(h.current_price), h.price_updated_at)

    lines: List[str] = []
    for key, g in groups.items():
        buy = g["actions"].get("buy")
        if not buy:
            continue
        # 跨币种结算时成交价是计价币种、金额是结算币种，直接比会混币种。
        if any(t.cash_currency is not None and t.cash_currency != t.currency
               for t, _ in buy["rows"]):
            continue
        qty = 0.0
        notional = 0.0
        usable = True
        for t, _net in buy["rows"]:
            if t.quantity is None or t.price is None:
                usable = False
                break
            qty += float(t.quantity)
            notional += float(t.quantity) * float(t.price)
        if not usable or qty <= 0:
            continue
        latest_entry = prices.get(key)
        if latest_entry is None:
            continue
        latest, quoted_at = latest_entry
        avg = notional / qty
        if avg <= 0:
            continue
        change = (latest / avg - 1) * 100
        at_text = f"，行情时间 {quoted_at.isoformat()}Z" if quoted_at else "，行情时间未知"
        lines.append(
            f"- {g['symbol'] or g['name']} · {g['currency']}："
            f"买入均价 {_money(avg, g['currency'])}，最新价 {_money(latest, g['currency'])}"
            f"{at_text}，较买入均价 {change:+.2f}%（未计费用，不是已实现收益）"
        )
    return lines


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


def _high_52w_targets(holdings: List[Holding]) -> Dict[tuple, float]:
    """按行情源返回的近 52 周最高价给每个 (market, symbol) 一个目标价。

    只在用户问「回到最高点」且没给具体价格时使用；取不到的不放进去。
    """
    out: Dict[tuple, float] = {}
    for h in holdings:
        if h.status != HoldingStatus.open or h.manual_value is not None:
            continue
        symbol = (h.symbol or "").strip()
        if not symbol or h.market == Market.NONE:
            continue
        key = (_enum_value(h.market), symbol.upper())
        if key in out:
            continue
        try:
            quote = fetch_quote(key[0], symbol)
        except Exception:
            quote = None
        high = (quote or {}).get("high_52w")
        if high and float(high) > 0:
            out[key] = float(high)
    return out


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
    resolve_missing: Optional[Callable[[], List[Dict[str, Any]]]] = None,
) -> ChatContext:
    holdings = list(
        session.exec(select(Holding).where(Holding.user_id == user.id)).all()
    )
    platforms = {
        p.id: p.name
        for p in session.exec(select(Platform).where(Platform.user_id == user.id)).all()
    }
    referenced = collect_referenced_holdings(question, holdings)
    # 中文名对不上英文持仓名时，先用模型解析出代码再反查持仓，情景测算才有标的。
    if not referenced and target_price is not None and resolve_missing:
        referenced = holdings_for_resolved_symbols(holdings, resolve_missing())
    # 短追问（如「不扣税」「平均成本多少」）沿用上一轮提到的标的，避免丢掉上下文。
    if not referenced and context_hint and len((question or "").strip()) <= 40:
        referenced = collect_referenced_holdings(context_hint, holdings)
    open_holdings = [h for h in holdings if h.status == HoldingStatus.open]
    # 情景追问只给了目标价、没提标的（「230美元一股」「那你联网」）：
    # 账户里能测算的标的有且只有一个时直接用它，不因为少说一句标的就丢情景。
    if not referenced and (
        target_price is not None
        or any(term in (question or "") for term in HISTORIC_HIGH_TERMS)
    ):
        measurable = [
            h for h in open_holdings
            if (h.symbol or "").strip()
            and h.market != Market.NONE
            and h.manual_value is None
        ]
        keys = {(_enum_value(h.market), (h.symbol or "").upper()) for h in measurable}
        if len(keys) == 1:
            referenced = measurable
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
    if not scenario and target_price is None and any(
        term in (question or "") for term in HISTORIC_HIGH_TERMS
    ):
        # 「回到最高点」：用行情源返回的近 52 周最高价做情景测算；
        # 取不到时明确说明，避免模型编一个前高或含糊拒答。
        high_map = _high_52w_targets(referenced or open_holdings)
        if high_map:
            scenario = build_scenario_facts(
                referenced or open_holdings, None,
                target_map=high_map, price_label="近 52 周最高价",
            )
        else:
            scenario = (
                "## 情景测算（未能计算）\n\n"
                "- 取不到近 52 周最高价（行情源未返回或标的非美股/港股），"
                "无法据此测算；请给出目标价（例如「230 美元一股」或「230」）。\n"
                "- 不得自行估算「最高点」的价格。"
            )
    account = build_account_context(session, user, display_currency, compact=True)
    txn_md = ""
    # 短追问（「整体评价一下」「确认 11 月 1 日往后的」）沿用上一轮意图与窗口；
    # 追问里给了新时间词时，用新时间重查，避免沿用旧窗口。
    txn_question = question
    use_txn = is_transaction_question(question, referenced=len(referenced))
    if (
        not use_txn
        and context_hint
        and len((question or "").strip()) <= 40
        and is_transaction_question(context_hint)
    ):
        new_window = _match_txn_window(question or "", local_today())
        txn_question = question if new_window is not None else context_hint
        use_txn = True
    if use_txn:
        date_from, date_to, label = resolve_txn_window(txn_question)
        txn_md = build_transaction_facts(
            session, user, date_from, date_to, label, to_cny,
        )
    history_md = ""
    if portfolio_history.is_history_question(question):
        history_md = portfolio_history.build_history_facts(
            session, user, question, today=local_today(),
        )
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
        txn_md=txn_md,
        history_md=history_md,
    )