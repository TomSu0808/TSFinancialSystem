"""区间历史盈亏事实块：按 UTC 日聚合，缺口日可用当时收盘价重算。

口径：
- 优先使用已记录的每日盈亏检查点（DailyPnl 的 details_json 逐仓位累计收益）。
- 没有记录或记录不可用的日期，按「交易流水重放到当日 + 当日收盘价 + 当日汇率」
  重算，并标注为「重算」；缺价格/成本/汇率的日期标「缺失」，不补 0。
- 金额按 CNY 展示（记录时汇率或当日 USD/CNY 历史汇率），不含入出金与汇兑变动。
"""
import json
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

from sqlmodel import Session, select

from models import (
    Currency, DailyPnl, Holding, HoldingStatus, Transaction, TxnAction, User,
    cost_basis, has_valuation, market_value,
)
from portfolio_context import HKD_PEG, get_to_cny_rates
from position import replay_transactions
import fx_provider
import price_provider

HISTORY_TERMS = ("赚", "亏", "盈利", "收益", "盈亏", "最高", "峰值", "表现")
_PEAK_TERMS = ("最高", "峰值", "最多", "顶")
_CN_MONTH = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
    "七": 7, "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12,
}


def _month_number(token: str) -> Optional[int]:
    token = (token or "").strip()
    if token.isdigit():
        m = int(token)
        return m if 1 <= m <= 12 else None
    return _CN_MONTH.get(token)


def _month_end(year: int, month: int) -> date:
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def _month_in_year(month: int, today: date) -> int:
    """月份早于等于今天所在月就用今年，否则视为去年（如 1 月问「12 月」）。"""
    return today.year if month <= today.month else today.year - 1


def _has_period(question: str) -> bool:
    q = question or ""
    if re.search(r"\d{1,2}\s*月|[一二三四五六七八九十]{1,2}\s*月", q):
        return True
    if re.search(r"\d{4}-\d{1,2}(-\d{1,2})?", q):
        return True
    if any(t in q for t in ("至今", "到现在", "到今天", "以来", "往后", "本月", "上月", "今年", "去年", "最近", "近")):
        return True
    return False


def is_history_question(question: str) -> bool:
    """问「某段时间赚/亏/最高盈利」的收益类问题（不是问买了多少股）。"""
    q = question or ""
    if not any(term in q for term in HISTORY_TERMS):
        return False
    return _has_period(q) or any(term in q for term in _PEAK_TERMS)


def parse_periods(question: str, today: date) -> List[Tuple[date, date, str]]:
    """把问题解析成 [(起始日, 结束日, 标签), ...]；解析不到返回空列表。

    支持：11月、11月到现在、11月和12月、11月1日往后、2026-11-01、本月、上月。
    """
    q = question or ""
    # 明确 ISO 日期
    iso = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", q)
    if iso:
        try:
            start = date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        except ValueError:
            start = None
        if start:
            end = today if any(t in q for t in ("到", "至今", "往后", "以来", "起")) else start
            return [(start, end, f"{start.isoformat()} 至 {end.isoformat()}")]

    if "上月" in q and "个" not in q:
        start = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
        return [(start, _month_end(start.year, start.month), f"{start.year}-{start.month:02d}")]
    if "本月" in q or "这个月" in q or "这月" in q:
        return [(today.replace(day=1), today, f"{today.year}-{today.month:02d}")]
    if "今年" in q or "年初至今" in q:
        return [(today.replace(month=1, day=1), today, f"{today.year} 年至今")]
    if "去年" in q:
        y = today.year - 1
        return [(date(y, 1, 1), date(y, 12, 31), f"{y} 年")]

    # 「11月」「11月和12月」「11月1日往后」「11月到现在」
    tokens = list(re.finditer(r"(\d{1,2}|[一二三四五六七八九十]{1,2})\s*月(?:\s*(\d{1,2})\s*[日号])?", q))
    months: List[Tuple[int, Optional[int], int]] = []
    for m in tokens:
        month = _month_number(m.group(1))
        if month is None:
            continue
        day = int(m.group(2)) if m.group(2) else None
        if day is not None and not (1 <= day <= 31):
            day = None
        months.append((month, day, m.start()))
    if not months:
        return []

    to_now = any(t in q for t in ("到现在", "到今天", "至今", "以来", "往后", "起", "开始"))
    multi = any(t in q for t in ("和", "各", "分别", "以及")) and len(months) > 1
    if multi:
        out = []
        for month, day, _ in months:
            year = _month_in_year(month, today)
            start = date(year, month, day or 1)
            end = _month_end(year, month)
            if end > today:
                end = today
            out.append((start, end, f"{year}-{month:02d}"))
        return out

    month, day, _ = months[0]
    year = _month_in_year(month, today)
    start = date(year, month, day or 1)
    if to_now:
        end = today
        if end < start:
            start = start.replace(year=year - 1)
        label = f"{start.isoformat()} 至今"
    else:
        end = min(_month_end(year, month), today) if start <= today else _month_end(year, month)
        label = f"{year}-{month:02d}"
    return [(start, end, label)]


def _to_cny(currency: str, usdcny: float) -> float:
    if currency == "CNY":
        return 1.0
    if currency == "HKD":
        return usdcny / HKD_PEG
    return usdcny


def _cumulative_from_details(row: DailyPnl) -> Tuple[Optional[float], int]:
    """从逐仓位明细算当日全组合累计盈亏（CNY）；明细缺失返回 (None, 0)。"""
    try:
        details = json.loads(row.details_json or "[]")
    except ValueError:
        details = []
    if not details:
        return None, 0
    total = 0.0
    excluded = 0
    for d in details:
        if d.get("excluded"):
            excluded += 1
            continue
        if d.get("asset_type") == "cash":
            continue
        cum = d.get("cumulative")
        if cum is None:
            excluded += 1
            continue
        usdcny = d.get("fx_rate") or 7.2
        total += float(cum) * _to_cny(str(d.get("currency") or "CNY"), float(usdcny))
    return total, excluded


def _bars_lookup(bars: Optional[List[dict]]) -> List[Tuple[str, float]]:
    if not bars:
        return []
    return [(b["day"], float(b["close"])) for b in bars if b.get("day") and b.get("close")]


def _price_on(series: List[Tuple[str, float]], day: str) -> Optional[float]:
    price = None
    for d, close in series:
        if d <= day:
            price = close
        else:
            break
    return price


def _reconstruct_cumulative(
    session: Session,
    user: User,
    days: List[date],
    fx_cache: Dict[str, Optional[float]],
) -> Dict[str, Tuple[Optional[float], str]]:
    """按流水重放 + 当日收盘价重算每日累计盈亏（CNY）。返回 {day: (value|None, 说明)}。"""
    holdings = [
        h for h in session.exec(select(Holding).where(Holding.user_id == user.id)).all()
        if h.status != HoldingStatus.closed or (h.realized_pnl or 0) or (h.realized_income or 0)
    ]
    txns = list(session.exec(select(Transaction).where(Transaction.user_id == user.id)).all())
    txns_by_holding: Dict[Optional[int], List[Transaction]] = {}
    for t in txns:
        txns_by_holding.setdefault(t.holding_id, []).append(t)

    # 预取历史日线（按 (market, symbol) 一次取够覆盖整个区间的根数）
    need_days = len(days) + 15
    bars: Dict[tuple, List[Tuple[str, float]]] = {}
    for h in holdings:
        if h.asset_type == "cash":
            continue
        sym = (h.symbol or "").strip()
        if not sym or h.market.value == "NONE" or h.manual_value is not None:
            continue
        key = (h.market.value, sym.upper())
        if key in bars:
            continue
        try:
            raw = price_provider.fetch_daily_bars(key[0], sym, count=need_days)
        except Exception:  # noqa: BLE001 — 取不到标缺口
            raw = None
        bars[key] = _bars_lookup(raw)

    out: Dict[str, Tuple[Optional[float], str]] = {}
    for day in days:
        ds = day.isoformat()
        usdcny = fx_cache.get(ds)
        if usdcny is None:
            usdcny = fx_provider.fetch_historical_usdcny(ds)
            fx_cache[ds] = usdcny
        total = 0.0
        valued = 0
        problems: List[str] = []
        for h in holdings:
            if h.asset_type == "cash":
                continue
            label = h.symbol or h.name or f"#{h.id}"
            if h.manual_value is not None:
                problems.append(f"{label} 为手填市值")
                continue
            sym = (h.symbol or "").strip()
            if not sym or h.market.value == "NONE":
                problems.append(f"{label} 缺代码/市场")
                continue
            series = bars.get((h.market.value, sym.upper()), [])
            price = _price_on(series, ds)
            if price is None:
                problems.append(f"{label} 缺当日收盘价")
                continue
            hist = [t for t in txns_by_holding.get(h.id, []) if (t.date or "") <= ds]
            if not hist:
                # 没有流水就还原不出当时持仓，不能拿现在的股数冒充历史。
                problems.append(f"{label} 无历史交易流水")
                continue
            st = replay_transactions(hist)
            qty, avg = st.quantity, st.avg_cost
            realized, income = st.realized_pnl, st.realized_income
            if qty > 0 and avg is None:
                problems.append(f"{label} 缺成本")
                continue
            unrealized = (price - avg) * qty if qty > 0 else 0.0
            cum_native = unrealized + realized + income
            if usdcny is None and h.currency != Currency.CNY:
                problems.append("缺当日汇率")
                continue
            total += cum_native * _to_cny(h.currency.value, usdcny or 7.2)
            valued += 1
        if not problems and valued == 0:
            problems.append("没有可重算的持仓")
        if problems:
            out[ds] = (None, "；".join(sorted(set(problems))[:3]))
        else:
            out[ds] = (round(total, 2), "按流水+当日收盘价重算")
    return out


def _daily_series(
    session: Session,
    user: User,
    start: date,
    end: date,
    today: Optional[date] = None,
) -> Tuple[List[dict], dict]:
    """返回区间内每个日历日的累计盈亏/当日盈亏，并汇总覆盖情况。"""
    today = today or date.today()
    if end > today:
        end = today
    rows = list(session.exec(select(DailyPnl).where(
        DailyPnl.user_id == user.id,
        DailyPnl.day >= start.isoformat(),
        DailyPnl.day <= end.isoformat(),
    ).order_by(DailyPnl.day.asc())).all())
    by_day = {r.day: r for r in rows}

    days: List[date] = []
    d = start
    while d <= end:
        days.append(d)
        d += timedelta(days=1)

    # 累计盈亏优先取已记录明细；缺失的日期再按流水+历史行情重算
    cum: Dict[str, Tuple[Optional[float], str]] = {}
    missing_days: List[date] = []
    for day in days:
        row = by_day.get(day.isoformat())
        if row is not None:
            value, excluded = _cumulative_from_details(row)
            if value is not None:
                note = "已记录"
                if excluded:
                    note += f"（{excluded} 项未计入）"
                cum[day.isoformat()] = (round(value, 2), note)
                continue
        missing_days.append(day)

    if missing_days:
        # 多取前一日，便于算区间首日盈亏；多取几天补齐停牌/节假日
        recon = _reconstruct_cumulative(
            session, user, missing_days, {},
        )
        cum.update(recon)

    series: List[dict] = []
    prev_val: Optional[float] = None
    # 首日的前一日基准：尽量用前一日累计
    if days:
        prev_day = days[0] - timedelta(days=1)
        row = session.exec(select(DailyPnl).where(
            DailyPnl.user_id == user.id, DailyPnl.day == prev_day.isoformat(),
        )).first()
        if row is not None:
            prev_val, _ = _cumulative_from_details(row)
        if prev_val is None:
            recon = _reconstruct_cumulative(session, user, [prev_day], {})
            prev_val = recon.get(prev_day.isoformat(), (None, ""))[0]

    for day in days:
        ds = day.isoformat()
        value, note = cum.get(ds, (None, "无记录且无法重算"))
        row = by_day.get(ds)
        daily: Optional[float] = None
        source = note
        if row is not None and row.pnl_cny is not None:
            daily = round(float(row.pnl_cny), 2)
            source = "已记录"
        elif value is not None and prev_val is not None:
            daily = round(value - prev_val, 2)
            source = "重算"
        elif row is not None and row.pnl_cny is None:
            source = row.note or note
        series.append({
            "day": ds,
            "cumulative": value,
            "daily": daily,
            "source": source,
        })
        if value is not None:
            prev_val = value

    coverage = {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "days": len(days),
        "recorded": sum(1 for x in series if x["source"] == "已记录"),
        "recomputed": sum(1 for x in series if x["source"] == "重算"),
        "missing": [x["day"] for x in series if x["daily"] is None],
    }
    return series, coverage


def _fmt_money(value: Optional[float], digits: int = 2) -> str:
    if value is None:
        return "未知"
    return f"{value:,.{digits}f} CNY"


def _fmt_pct(value: Optional[float]) -> str:
    return "未知" if value is None else f"{value:+.2f}%"


def _period_summary(series: List[dict], label: str) -> List[str]:
    vals = [x for x in series if x["daily"] is not None]
    net = round(sum(x["daily"] for x in vals), 2) if vals else None
    gains = round(sum(x["daily"] for x in vals if x["daily"] > 0), 2) if vals else None
    losses = round(sum(x["daily"] for x in vals if x["daily"] < 0), 2) if vals else None
    best = max(vals, key=lambda x: x["daily"]) if vals else None
    worst = min(vals, key=lambda x: x["daily"]) if vals else None
    cum_days = [x for x in series if x["cumulative"] is not None]
    peak = max(cum_days, key=lambda x: x["cumulative"]) if cum_days else None
    end_cum = cum_days[-1] if cum_days else None
    start_cum = cum_days[0] if cum_days else None
    lines = [
        f"### {label}（{series[0]['day']} 至 {series[-1]['day']}）" if series else f"### {label}",
        f"- 区间净盈亏：{_fmt_money(net)}；盈利日合计 {_fmt_money(gains)}；"
        f"亏损日合计 {_fmt_money(losses)}",
        f"- 单日最高 {_fmt_money(best['daily'] if best else None)}"
        f"（{best['day'] if best else '无'}）；单日最低 "
        f"{_fmt_money(worst['daily'] if worst else None)}（{worst['day'] if worst else '无'}）",
        f"- 期末累计盈亏：{_fmt_money(end_cum['cumulative'] if end_cum else None)}；"
        f"期初累计盈亏：{_fmt_money(start_cum['cumulative'] if start_cum else None)}",
    ]
    if peak:
        lines.append(
            f"- 区间内累计盈亏最高：{_fmt_money(peak['cumulative'])}（{peak['day']}）"
        )
    return lines


def build_history_facts(
    session: Session,
    user: User,
    question: str,
    today: Optional[date] = None,
) -> str:
    """生成「历史盈亏」事实块（Markdown）。"""
    today = today or date.today()
    periods = parse_periods(question, today)
    if not periods:
        return (
            "## 历史盈亏（未能计算）\n\n"
            "- 没有识别出时间范围，无法确定要统计哪段区间；请给出月份或起止日期"
            "（例如「11 月」「11 月到现在」「11 月和 12 月」）。"
        )
    lines = [
        "## 历史盈亏（后端按 UTC 日精确汇总，勿重算）",
        "",
        "- 口径：每日盈亏=相邻记录日累计持仓盈亏之差，含已实现盈亏与分红/利息，"
        "排除入金出金与汇兑变动；优先用已记录的每日盈亏，缺失日期按当时收盘价与当日汇率重算。",
    ]
    for start, end, label in periods:
        if end < start:
            lines.append(f"\n### {label}\n- 区间无效：结束日期早于开始日期。")
            continue
        series, cov = _daily_series(session, user, start, end, today=today)
        lines.append("")
        lines.extend(_period_summary(series, label))
        lines.append(
            f"- 覆盖：共 {cov['days']} 天，已记录 {cov['recorded']} 天，"
            f"按当时收盘价重算 {cov['recomputed']} 天，缺失 {len(cov['missing'])} 天"
            + (f"（缺失日期：{', '.join(cov['missing'][:10])}"
               + (" 等" if len(cov["missing"]) > 10 else "") + "）" if cov["missing"] else "")
        )
    if any(term in (question or "") for term in _PEAK_TERMS):
        lines.append(
            "- 说明：「最高盈利」按区间内全组合累计盈亏最高值口径给出，"
            "不是把各只股票在不同日子的最高点相加。"
        )
    lines.append("- 以上金额为 CNY；引用时必须带日期口径与缺失说明，不得自行估算或补 0。")
    return "\n".join(lines)
