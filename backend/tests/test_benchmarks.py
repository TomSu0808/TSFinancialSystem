"""收益对比：指数日线对齐、归零换算与失败降级。"""
from datetime import datetime, timedelta

import index_provider
from models import Snapshot


def _seed(session, user_id, day, cny):
    session.add(Snapshot(user_id=user_id, day=day, total_cny=cny, total_usd=cny / 7.2))
    session.commit()


DAY = lambda n: (datetime.utcnow() - timedelta(days=n)).strftime("%Y-%m-%d")  # noqa: E731


def _fake_series(days_closes):
    return [{"day": d, "close": c} for d, c in days_closes]


def test_build_comparison_common_start_and_percent():
    assets = [
        {"day": "2026-01-05", "value": 100.0},
        {"day": "2026-01-06", "value": 110.0},
        {"day": "2026-01-07", "value": 120.0},
    ]
    idx = {"SPX": _fake_series([("2026-01-02", 1000.0), ("2026-01-05", 1050.0), ("2026-01-06", 1029.0)])}
    meta = {"SPX": {"name": "标普500", "currency": "USD"}}

    out = index_provider.build_comparison(assets, idx, meta)

    assert out["start_day"] == "2026-01-05"          # 资产首日与指数首日取较晚者
    mine = next(s for s in out["series"] if s["key"] == "mine")
    assert mine["points"] == [["2026-01-05", 0.0], ["2026-01-06", 10.0], ["2026-01-07", 20.0]]
    spx = next(s for s in out["series"] if s["key"] == "SPX")
    # 01-05 为基准（1050）；01-06、01-07 指数无新收盘，向前填充
    assert spx["points"] == [["2026-01-05", 0.0], ["2026-01-06", -2.0], ["2026-01-07", -2.0]]
    assert spx["name"] == "标普500"


def test_build_comparison_start_moves_when_index_later():
    assets = [
        {"day": "2026-01-01", "value": 100.0},
        {"day": "2026-01-10", "value": 150.0},
        {"day": "2026-01-15", "value": 180.0},
    ]
    idx = {"SSE": _fake_series([("2026-01-08", 3000.0), ("2026-01-12", 3300.0)])}
    out = index_provider.build_comparison(assets, idx, {"SSE": {"name": "上证指数"}})
    # 指数最早可用 01-08 晚于资产首日，起点后移；01-01 的资产点被裁掉
    assert out["start_day"] == "2026-01-08"
    mine = next(s for s in out["series"] if s["key"] == "mine")
    assert mine["points"] == [["2026-01-10", 0.0], ["2026-01-15", 20.0]]
    sse = next(s for s in out["series"] if s["key"] == "SSE")
    assert sse["points"] == [["2026-01-10", 0.0], ["2026-01-15", 10.0]]   # 01-12 收盘向前填充


def test_build_comparison_no_asset_points():
    assert index_provider.build_comparison([], {"SPX": []}, {})["series"] == []


def test_build_comparison_skips_index_without_base():
    assets = [{"day": "2026-01-05", "value": 100.0}, {"day": "2026-01-06", "value": 101.0}]
    # 指数数据全部晚于起点：起点被拉到 02-01，资产只剩 0 个点 → 不返回曲线并给出提示
    idx = {"SPX": _fake_series([("2026-02-01", 1000.0)])}
    out = index_provider.build_comparison(assets, idx, {"SPX": {"name": "标普500"}})
    assert out["series"] == []
    assert "不足 2 个" in out["message"]


def test_benchmarks_needs_two_points(client, session, user):
    _seed(session, user.id, DAY(3), 100.0)
    r = client.get("/api/snapshots/benchmarks", params={"range": "1m"})
    assert r.status_code == 200
    body = r.json()
    assert body["series"] == []
    assert "2 个净值点" in body["message"]


def test_benchmarks_degrades_when_index_fetch_fails(client, session, user, monkeypatch):
    for n in (10, 5, 1):
        _seed(session, user.id, DAY(n), 100.0 + n)

    def boom(key, count=400):
        raise RuntimeError("网络不可用")

    monkeypatch.setattr(index_provider, "fetch_index_history", boom)
    r = client.get("/api/snapshots/benchmarks", params={"range": "1m"})
    assert r.status_code == 200
    body = r.json()
    assert [s["key"] for s in body["series"]] == ["mine"]        # 失败不影响自己的曲线
    assert len(body["warnings"]) == len(index_provider.INDEX_SPECS)


def test_benchmarks_includes_indices_and_hides_other_users(client, session, user, monkeypatch):
    from models import User

    for n in (10, 5, 1):
        _seed(session, user.id, DAY(n), 100.0 + n)

    other = User(username="other", email="other@example.com", password_hash="x")
    session.add(other)
    session.commit()
    session.refresh(other)
    _seed(session, other.id, DAY(1), 999999.0)
    _seed(session, other.id, DAY(9), 1.0)

    days = [DAY(12), DAY(5), DAY(1)]

    def fake(key, count=400):
        return _fake_series([(d, 100.0 + i * 10) for i, d in enumerate(days)])

    monkeypatch.setattr(index_provider, "fetch_index_history", fake)
    body = client.get("/api/snapshots/benchmarks", params={"range": "1m"}).json()

    keys = [s["key"] for s in body["series"]]
    # 起点取资产首日（DAY(10)）与指数首日（DAY(12)）的较晚者 → DAY(10)
    assert keys == ["mine", *index_provider.INDEX_SPECS.keys()]
    mine = next(s for s in body["series"] if s["key"] == "mine")
    assert mine["points"] == [
        [DAY(10), 0.0], [DAY(5), -4.55], [DAY(1), -8.18],
    ]
    # 不混入其他用户净值：其他用户 DAY(9)=1、DAY(1)=999999 若泄漏会得到离谱涨跌幅
    assert all(abs(v) < 50 for _, v in mine["points"])
    spx = next(s for s in body["series"] if s["key"] == "SPX")
    assert spx["points"] == [[DAY(10), 0.0], [DAY(5), 10.0], [DAY(1), 20.0]]
    assert body["warnings"] == []


def test_benchmarks_rejects_bad_range(client):
    assert client.get("/api/snapshots/benchmarks", params={"range": "bad"}).status_code == 400
