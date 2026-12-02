"""指数历史日线抓取：供「收益对比」图使用。

数据源沿用 price_provider 的腾讯行情，但走「历史 K 线」接口：
- A 股 / 港股： https://web.ifzq.gtimg.cn/appstock/app/fqkline/get
- 美股：        https://web.ifzq.gtimg.cn/appstock/app/usfqkline/get
  （美股指数在 fqkline 上只返回当日一根，必须用 usfqkline）

口径说明：指数按本币计价（美股美元 / 港股港币 / A 股人民币），不做历史汇率折算。
"""
import bisect
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Dict, List, Optional

import requests

logger = logging.getLogger(__name__)

_KLINE_BASE = "https://web.ifzq.gtimg.cn/appstock/app"
_CACHE_TTL = 3600          # 秒；历史日线一天内几乎不变
_MAX_BARS = 1200           # 腾讯接口单次上限（美股约 5 年，A 股/港股更长）

# key 是对外暴露的稳定标识，不随数据源代码变化。
INDEX_SPECS: Dict[str, dict] = {
    "SPX": {"code": "usINX", "family": "us", "name": "标普500", "currency": "USD"},
    "IXIC": {"code": "usIXIC", "family": "us", "name": "纳斯达克", "currency": "USD"},
    "HSTECH": {"code": "hkHSTECH", "family": "hk", "name": "恒生科技", "currency": "HKD"},
    "SSE": {"code": "sh000001", "family": "cn", "name": "上证指数", "currency": "CNY"},
}

_cache: Dict[str, tuple] = {}
_lock = threading.Lock()


def _parse_rows(payload: dict, code: str) -> List[dict]:
    data = (payload or {}).get("data") or {}
    node = data.get(code) or {}
    rows = node.get("day") or []
    out = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 3:
            continue
        try:
            out.append({"day": str(row[0]), "close": float(row[2])})
        except (TypeError, ValueError):
            continue
    out.sort(key=lambda p: p["day"])
    return out


def _fetch_kline(spec: dict, count: int) -> List[dict]:
    """拉取单只指数最近 count 根日线（升序）。失败抛异常，由调用方收敛。"""
    path = "usfqkline" if spec["family"] == "us" else "fqkline"
    url = f"{_KLINE_BASE}/{path}/get"
    resp = requests.get(
        url, params={"param": f"{spec['code']},day,,,{count},qfq"}, timeout=15
    )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("code") not in (0, "0"):
        raise RuntimeError(f"腾讯 K 线返回异常：{payload.get('msg')}")
    rows = _parse_rows(payload, spec["code"])
    if not rows:
        raise RuntimeError(f"{spec['code']} 无日线数据")
    return rows


def fetch_index_history(key: str, count: int = 400) -> List[dict]:
    """返回 [{"day": "YYYY-MM-DD", "close": float}, ...]（升序）。

    进程内缓存 1 小时，并按「已缓存条数是否够用」复用，避免切换时间范围反复抓取。
    """
    spec = INDEX_SPECS.get(key)
    if not spec:
        raise KeyError(f"未知指数：{key}")
    count = max(1, min(int(count), _MAX_BARS))

    with _lock:
        cached = _cache.get(key)
        if cached and time.time() - cached[0] < _CACHE_TTL and cached[1] >= count:
            return cached[2]

    rows = _fetch_kline(spec, count)
    with _lock:
        _cache[key] = (time.time(), count, rows)
    return rows


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def fetch_many(keys: List[str], count: int = 400) -> tuple:
    """并行抓取多条指数，返回 (series_by_key, warnings)。

    四条指数各自 15s 超时，串行最坏要等 60s；并行后整体只受最慢一条约束。
    单条失败只写 warnings，不影响其余曲线。
    """
    series: Dict[str, List[dict]] = {}
    warnings: List[str] = []

    def _one(key):
        try:
            return key, fetch_index_history(key, count), None
        except Exception as exc:  # noqa: BLE001 — 单条失败只降级
            return key, None, exc

    with ThreadPoolExecutor(max_workers=len(keys) or 1) as pool:
        for key, rows, exc in pool.map(_one, keys):
            if exc is not None or not rows:
                name = INDEX_SPECS.get(key, {}).get("name", key)
                logger.warning("指数日线抓取失败 key=%s: %s", key, exc)
                warnings.append(f"{name}数据暂不可用")
                continue
            series[key] = rows
    return series, warnings


def index_meta() -> Dict[str, dict]:
    return {
        key: {"name": spec["name"], "currency": spec["currency"]}
        for key, spec in INDEX_SPECS.items()
    }


def _sample_forward_fill(series_days: List[str], series: List[dict], day: str) -> Optional[float]:
    """取 day 当日或之前最后一个收盘价；没有则返回 None（series 与 series_days 一一对应）。"""
    i = bisect.bisect_right(series_days, day) - 1
    return series[i]["close"] if i >= 0 else None


def build_comparison(
    asset_points: List[dict],
    index_series: Dict[str, List[dict]],
    index_meta: Dict[str, dict],
) -> dict:
    """把资产净值与指数收盘价统一换算成「相对起点涨跌幅 %」。

    - asset_points: [{"day": str, "value": float}]，已按日期升序
    - 共同起点取「资产首个净值日」与「各指数最早可用日」的最大值，保证所有曲线同时可比；
      这样起点不随勾选哪条指数而变。
    - 指数按交易日向前填充到每个净值日；只有一条净值点时无法算涨跌幅，返回空。
    """
    if not asset_points:
        return {"start_day": None, "series": [], "message": "暂无净值记录"}

    starts = [asset_points[0]["day"]]
    for key in index_series:
        if index_series[key]:
            starts.append(index_series[key][0]["day"])
    start_day = max(starts)

    points = [p for p in asset_points if p["day"] >= start_day and p["value"]]
    if len(points) < 2:
        return {
            "start_day": start_day,
            "series": [],
            "message": "对齐到指数可用历史后净值点不足 2 个（指数历史约 5 年）",
        }

    first_day = points[0]["day"]
    usable: Dict[str, List[str]] = {}
    for key, series in index_series.items():
        if not series:
            continue
        series_days = [p["day"] for p in series]
        if _sample_forward_fill(series_days, series, first_day) is None:
            continue          # 起点之后才有数据，无法提供基准
        usable[key] = series_days

    base_asset = points[0]["value"]
    series_out = [{
        "key": "mine",
        "name": "我的资产",
        "currency": None,
        "base_day": first_day,
        "points": [
            [p["day"], round((p["value"] / base_asset - 1) * 100, 2)] for p in points
        ],
    }]

    for key, series_days in usable.items():
        series = index_series[key]
        base = _sample_forward_fill(series_days, series, first_day)
        meta = index_meta.get(key, {})
        line = []
        for point in points:
            close = _sample_forward_fill(series_days, series, point["day"])
            if close is None:
                continue
            line.append([point["day"], round((close / base - 1) * 100, 2)])
        if not line:
            continue
        series_out.append({
            "key": key,
            "name": meta.get("name", key),
            "currency": meta.get("currency"),
            "base_day": first_day,
            "points": line,
        })

    return {"start_day": start_day, "series": series_out, "message": None}


def bars_needed(start_day: Optional[str]) -> int:
    """按起始日估算要拉多少根日线（含周末/休市余量）。"""
    if not start_day:
        return _MAX_BARS
    try:
        days = (date.today() - date.fromisoformat(start_day)).days
    except (ValueError, TypeError):
        return _MAX_BARS
    return max(30, min(_MAX_BARS, int(days * 1.6) + 10))
