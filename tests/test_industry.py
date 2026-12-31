from copy import deepcopy

from scripts.industry_calibration import summary
from vrt.industry import adjustment, study
from vrt.operating import score
from vrt.store import ROOT, configure

CFG = configure(ROOT / "config")
POLICY = CFG["industry_valuation"]


def test_industry_coverage():
    symbols = CFG["stocks"].keys() | CFG["candidates"].keys()
    for symbol in symbols:
        sector, business = POLICY["companies"][symbol.split(":")[1]]
        assert (
            business and sector in POLICY["parameters"] and sector in POLICY["boards"]
        )
        if sector not in ("银行", "券商"):
            assert sector in CFG["industry_quality"]["limits"]
    assert set(POLICY["parameters"]) == set(POLICY["boards"])
    for p in POLICY["parameters"].values():
        assert 0 < p[0] < p[1] < p[2] and p[4] > p[6] and p[11] > p[6]
    for code in ("002558", "603444", "002555"):
        assert POLICY["companies"][code][0] == "游戏"


def test_price_and_risk_do_not_gate_quality():
    item = dict(
        bank=False,
        heavy=False,
        rows=[],
        alerts=[],
        latest=dict(roic=0.12, core_margin=0.19, ebit_yield=-0.01),
    )
    score(item, [], CFG["operating"])
    other = deepcopy(item)
    other["latest"]["ebit_yield"] = 0.12
    other["alerts"] = ["review"]
    score(other, [], CFG["operating"])
    assert item["quality"] == other["quality"] and item["absolute"] == other["absolute"]
    assert item["price"] == 0 and other["total"] > item["total"]
    assert item["relative"] is None and other["risks"] == ["review"]


def test_game_normalization_and_denominators():
    rows = [
        dict(period=f"{year}-09-30", KCFJCXSYJLR_ttm=v, roe_ttm=0.01)
        for year, v in [(2025, 500), (2024, 20), (2023, -10)]
    ]
    x = dict(
        market_price=dict(shares=10, price=30),
        financial_metrics=rows,
        valuation_history=[dict(base_value=None)],
    )
    op = dict(
        industry="游戏",
        business_model="自研",
        bank=False,
        latest=dict(period=rows[0]["period"], roic=-1),
        details={"roic": {"score": 50}},
    )
    out = study(x, op, POLICY, {}, {})
    cases = out["models"]["游戏"]["cases"]
    assert out["eps"] == 2 and cases["行业调整 PE"]["values"] == [20, 30, 44]
    assert cases["行业调整 PE"]["mos"] == 0
    for k in ["基本面 PE", "经营价值"]:
        assert cases[k]["reason"] and cases[k]["values"][1] is None
    rows.pop()
    assert study(x, op, POLICY, {}, {})["models"]["游戏"]["cases"]["行业调整 PE"][
        "reason"
    ]
    for value, target in [(0, 0.6), (100, 1.6)]:
        op["details"]["roic"]["score"] = value
        assert adjustment(op)[0] == target


def test_history_window_no_leakage():
    s = [("2018-03-01", 8), ("2023-03-01", -10), ("2024-03-01", 16), ("2025-03-01", 99)]
    out = summary(s, "2024-12-31", 3)
    assert out["p50"] == 16 and out["n"] == 1 and out["excluded"] == 1


def test_membership_and_publication_time():
    from scripts.industry_financials import listed
    from scripts.industry_report import replay

    dates = {"sample": ["2019-01-01", "2023-03-01"]}
    assert listed(dates, "sample", "2021-12-31")
    assert not listed(dates, "sample", "2018-12-31")
    assert not listed(dates, "sample", "2023-03-01")
    events = [
        dict(
            asof=f"{y + 1}-04-20",
            period=f"{y}-12-31",
            report_period=f"{y}-12-31",
            core=y - 2015,
        )
        for y in range(2016, 2020)
    ]
    assert (
        list(replay(events + [dict(events[1], asof="2020-03-01", core=100)]))[0][4] == 2
    )
    events[0]["asof"] = "2020-04-01"
    assert not list(replay(events))


def test_financial_peers_exclude_self_and_unavailable_values():
    from scripts.industry_financials import peers

    def record(symbol, roe, growth, year=2025):
        return dict(symbol=symbol, year=year, roe=roe, growth=growth, volatility=None)

    records = [
        record("sample.SH", 0, -1),
        record("peer.SH", -1, 0),
        record("later.SH", 1, 1, 2026),
    ]
    result = peers({"group": records}, 2025, {"sample": ["银行", "测试"]})["sample"]
    assert result["details"]["roe"]["n"] == 1
    assert result["score"] == 75
    assert "volatility" not in result["details"]


def test_contribution_and_missing_dimension():
    item = dict(bank=False, heavy=False, rows=[], alerts=["风险提示"],
                latest=dict(core_margin=0.2, roic=0.21, ebit_yield=0.12))
    score(item, [], CFG["operating"])
    parts = item["scores"].values()
    assert sum(d["effective"] for d in parts) == 1
    assert sum(d["contribution"] or 0 for d in parts) == item["total"]
    assert item["before_normalization"] < item["total"]
    assert item["risk_capped"] == CFG["operating"]["risk_cap"] < item["total"]
