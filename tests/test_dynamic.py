import gzip
import json

import numpy as np
import pytest

from scripts.dynamic_fit import panel, solve
from vrt.dynamic import allocate, breakdown, dcf, multiple


def test_dcf_constant_growth_and_terminal_limits():
    assert dcf(100, 0.2, 0.1, 0.02, 0.02, 0.8, 6) == pytest.approx(
        100 * 1.02 * 0.9 / 0.08
    )
    assert dcf(100, 0.2, 0.02, 0.02, 0.03, 0.8, 6) is None
    assert dcf(100, 0.01, 0.1, 0.02, 0.03, 0.8, 6) is None


def test_growth_attribution_is_not_added_twice():
    cfg = {"boards": {"a": "b"}, "parameters": {"a": [9, 12, 18, 0, 0, 0, 0, 0, 10]}}
    f = {
        "params": {"huber": [2, 0.4, 0.7]},
        "roe": 0.1,
        "growth": 0.06,
        "trend": {"3": 0.04},
    }
    v = multiple(cfg, "a", {"b": f}, 0.2, 0.12)
    assert v["pe"] == pytest.approx(np.exp(2 + 0.4 * 0.2 + 0.7 * 0.12))
    assert v["pe"] == pytest.approx(v["normal"] + v["trend"] + v["individual"])
    assert multiple(cfg, "a", {}, None, None)["ev"] == 10


def test_signed_elimination_and_one_breakdown():
    items = [
        {
            "ITEM_NAME": k,
            "MAIN_BUSINESS_INCOME": r,
            "MAIN_BUSINESS_COST": r - g,
            "MAIN_BUSINESS_RPOFIT": g,
            "MAINOP_TYPE": "2",
            "REPORT_DATE": "2023-12-31",
        }
        for k, r, g in [
            ("A", 80, 30),
            ("B", 30, 8),
            ("抵销", -10, -2),
            ("其中:分项", 40, 20),
        ]
    ]
    _, gap, rows, prior = breakdown(items, {"2023-12-31": {"TOTALOPERATEREVE": 100}})
    assert gap == 0 and len(rows) == 3
    parts = list(allocate(rows, prior, 21))
    assert sum(r["profit"] for r in parts) == pytest.approx(21)
    assert parts[-1]["profit"] < 0
    items[1]["MAIN_BUSINESS_RPOFIT"] = None
    assert next(iter(allocate(rows, prior, 20)))["profit"] == 16


def test_asof_excludes_future_and_same_day_revision(tmp_path):
    def store(name, rows):
        with gzip.open(tmp_path / name, "wt") as fp:
            json.dump(rows, fp)

    store(
        "datacenter-web-sample.json.gz",
        [
            {"SECUCODE": "A", "TRADE_DATE": d, "PE_TTM": 12}
            for d in ["2023-04-30", "2023-05-31", "2023-06-30"]
        ],
    )
    store(
        "datacenter-2023.json.gz",
        [
            {
                "SECUCODE": "A",
                "REPORTDATE": "2023-03-31",
                "NOTICE_DATE": "2023-04-20",
                "UPDATE_DATE": "2023-05-31",
                "WEIGHTAVG_ROE": 5,
                "XSMLL": 50,
                "YSTZ": 10,
                "PARENT_NETPROFIT": 4,
                "TOTAL_OPERATE_INCOME": 40,
                "MGJYXJJE": 1,
                "BASIC_EPS": 2,
            }
        ],
    )
    a = panel(tmp_path)
    assert a.roe.isna().tolist() == [True, True, False]
    assert a.roe.iloc[-1] == pytest.approx(0.2)


def test_regression_estimators():
    x = np.ones((100, 1))
    y = np.arange(100, dtype=float)
    assert solve(x, y, "ridge")[0] == pytest.approx(49.5)
    assert solve(x, y, "q10")[0] < solve(x, y, "q50")[0] < solve(x, y, "q90")[0]
    y[-1] = 10000
    assert solve(x, y, "huber")[0] < solve(x, y, "ridge")[0]


def test_no_circular_pe_to_ev_scaling():
    cfg = {"boards": {"家电": "白色家电"}, "parameters": {"家电": [9, 12, 17, 1, 0.09, 0.08, 0.02, 5, 10, 8]}}
    f = {
        "params": {"huber": [3.5, -1.0, 0.1]},
        "params_unshrunk": {"huber": [3.0, -1.0, 0.1]},
        "roe": 0.15,
        "growth": 0.05,
        "trend": {"3": 0.02},
        "pe_mcap_w": 8.6,
        "pe_earn_w": 8.1,
        "pe_agg_incl_loss": 9.7,
        "ev_ebit_obs": 11.2,
        "ev_ebit_obs_n": 45,
    }
    m = multiple(cfg, "家电", {"白色家电": f}, 0.15, 0.05)
    assert m["ev"] == 10
    assert m["ev_legacy_proxy"] > 10
    assert m["pe_unshrunk"] < m["pe_shrunk"]


def test_negative_growth_coef_guard():
    cfg = {"boards": {"光伏": "光伏设备"}, "parameters": {"光伏": [9, 16, 24, 1.4, 0.12, 0.105, 0.02, 6, 13, 10]}}
    f = {
        "params": {"huber": [3.6, -1.5, -0.35]},
        "params_unshrunk": {"huber": [3.6, -1.5, -0.35]},
        "roe": 0.08,
        "growth": -0.05,
        "trend": {"3": -0.40},
    }
    m = multiple(cfg, "光伏", {"光伏设备": f}, 0.08, -0.45)
    assert m["trend_guarded"] is True
    assert m["trend"] == 0.0
    assert m["pe"] == pytest.approx(m["normal"])


def test_sotp_closure_homogeneous_split_and_attribution():
    from vrt.dynamic import research

    cfg = {
        "boards": {"白色家电": "白色家电"},
        "parameters": {"白色家电": [9, 12, 17, 1, 0.09, 0.08, 0.02, 5, 10, 8, 0.07, 0.18]},
    }
    fit = {
        "asof": "2026-12-31",
        "fits": {
            "白色家电": {
                "params": {"huber": [3.58, -2.82, 0.16]},
                "params_unshrunk": {"huber": [2.95, -1.08, 0.12]},
                "roe": 0.15,
                "growth": 0.05,
                "trend": {"3": -0.02},
                "decay": 0.5,
                "pe_mcap_w": 8.6,
                "pe_earn_w": 8.1,
                "pe_agg_incl_loss": 9.7,
            }
        },
    }
    x = {
        "generated_at": "2027-01-01T00:00:00",
        "market_price": {"price": 23.5, "shares": 100.0, "period": "2026-12-31"},
        "financial_metrics": [{"period": "2026-06-30", "published": "2026-08-30", "TOTALOPERATEREVE": 1000.0, "ROEJQ": 10.0, "TOTALOPERATEREVE_yoy": 0.05}],
        "valuation_models": {"pe_ttm": {"cases": {"BASE_CASE": {"value": 22.0}}}},
        "industry_research": {
            "sector": "白色家电",
            "eps": 2.0,
            "factor": 0.9,
            "models": {
                "白色家电": {
                    "wacc": 0.08,
                    "cases": {
                        "行业调整 PE": {"values": [16.2, 21.6, 30.6]},
                        "基本面 PE": {"values": [None, 26.0, None]},
                        "核心 EBIT 倍数": {"values": [None, 23.0, None]},
                        "核心 EBITDA 倍数": {"values": [None, 25.0, None]},
                    },
                }
            },
        },
    }
    op = {
        "bank": False,
        "latest": {
            "period": "2026-06-30",
            "core": 220.0,
            "nopat": 180.0,
            "roic": 0.20,
            "sales_growth": 0.05,
            "market": 2350.0,
            "ev": 2250.0,
            "net": 150.0,
            "debt": 50.0,
            "minority": 30.0,
            "preferred": 20.0,
        },
    }
    # Split into 2 equal homogeneous parts vs 4 unequal parts: must yield IDENTICAL EV & equity value.
    src2 = {
        "date": "2027-01-01",
        "rows": [
            {"REPORT_DATE": "2026-06-30", "MAINOP_TYPE": "2", "ITEM_NAME": "A", "MAIN_BUSINESS_INCOME": 500.0, "MAIN_BUSINESS_COST": 350.0, "MAIN_BUSINESS_RPOFIT": 150.0},
            {"REPORT_DATE": "2026-06-30", "MAINOP_TYPE": "2", "ITEM_NAME": "B", "MAIN_BUSINESS_INCOME": 500.0, "MAIN_BUSINESS_COST": 350.0, "MAIN_BUSINESS_RPOFIT": 150.0},
        ],
    }
    src4 = {
        "date": "2027-01-01",
        "rows": [
            {"REPORT_DATE": "2026-06-30", "MAINOP_TYPE": "2", "ITEM_NAME": f"S{i}", "MAIN_BUSINESS_INCOME": r, "MAIN_BUSINESS_COST": r * 0.7, "MAIN_BUSINESS_RPOFIT": r * 0.3}
            for i, r in enumerate([600.0, 250.0, 140.0, 10.0])
        ],
    }
    r2 = research(x, op, cfg, fit, src2)
    r4 = research(x, op, cfg, fit, src4)
    assert r2["closure"]["passed"] is True and r4["closure"]["passed"] is True
    assert r2["values"][1] == pytest.approx(r4["values"][1])
    assert r2["values"][1] == pytest.approx((220.0 * 10.0 + 100.0) / 100.0)
    assert r2["attribution"]["to_new"]["residual"] == pytest.approx(0.0, abs=1e-9)
    assert r2["attribution"]["to_legacy"]["residual"] == pytest.approx(0.0, abs=1e-9)
    assert r2["legacy_values"][1] > r2["values"][1]

    # Fallback when segments missing
    r_empty = research(x, op, cfg, fit, {"date": "2027-01-01", "rows": []})
    assert r_empty["path"] == "原行业调整 PE"
    assert r_empty["values"][1] == pytest.approx(21.6)


def test_drill_subsegments_and_partial_gross_profit():
    items = [
        {"ITEM_NAME": "智能家居", "MAIN_BUSINESS_INCOME": 700, "MAIN_BUSINESS_COST": 500, "MAIN_BUSINESS_RPOFIT": 200, "MAINOP_TYPE": "2", "REPORT_DATE": "2026-06-30"},
        {"ITEM_NAME": "商业及工业解决方案", "MAIN_BUSINESS_INCOME": 300, "MAIN_BUSINESS_COST": 220, "MAIN_BUSINESS_RPOFIT": 80, "MAINOP_TYPE": "2", "REPORT_DATE": "2026-06-30"},
        {"ITEM_NAME": "其中:商业及工业解决方案-楼宇科技", "MAIN_BUSINESS_INCOME": 200, "MAIN_BUSINESS_COST": 145, "MAIN_BUSINESS_RPOFIT": 55, "MAINOP_TYPE": "2", "REPORT_DATE": "2026-06-30"},
        {"ITEM_NAME": "其中:商业及工业解决方案-机器人与自动化", "MAIN_BUSINESS_INCOME": 100, "MAIN_BUSINESS_COST": 75, "MAIN_BUSINESS_RPOFIT": 25, "MAINOP_TYPE": "2", "REPORT_DATE": "2026-06-30"},
    ]
    _, gap, rows, _ = breakdown(items, {"2026-06-30": {"TOTALOPERATEREVE": 1000}})
    assert gap == 0 and len(rows) == 3
    names = [r["ITEM_NAME"] for r in rows]
    assert "商业及工业解决方案-机器人与自动化" in names and "商业及工业解决方案" not in names

    # Tiny missing gross profit (<5%) still allocates via gross margin without falling back to pure revenue
    tiny = [
        {"ITEM_NAME": "A", "MAIN_BUSINESS_INCOME": 600, "MAIN_BUSINESS_COST": 420, "MAIN_BUSINESS_RPOFIT": 180, "MAINOP_TYPE": "2", "REPORT_DATE": "2026-06-30"},
        {"ITEM_NAME": "B", "MAIN_BUSINESS_INCOME": 390, "MAIN_BUSINESS_COST": 350, "MAIN_BUSINESS_RPOFIT": 40, "MAINOP_TYPE": "2", "REPORT_DATE": "2026-06-30"},
        {"ITEM_NAME": "其他", "MAIN_BUSINESS_INCOME": 10, "MAIN_BUSINESS_COST": None, "MAIN_BUSINESS_RPOFIT": None, "MAINOP_TYPE": "2", "REPORT_DATE": "2026-06-30"},
    ]
    parts = list(allocate(tiny, {}, 100.0))
    assert sum(p["profit"] for p in parts) == pytest.approx(100.0)
    assert parts[0]["profit"] > 75  # A dominates gross profit (~81%), NOT 60% revenue!


def test_reverse_dcf_roundtrip():
    from vrt.dynamic import implied_growth_dcf

    ev = dcf(100, 0.25, 0.09, 0.02, 0.15, 0.7, 7)
    g_inv = implied_growth_dcf(ev, 100, 0.25, 0.09, 0.02, 0.7, 7)
    assert g_inv == pytest.approx(0.15, abs=1e-4)


def test_months_before_quote_only_and_untrimmed_tail():
    from vrt.fundamentals import distribution

    data = {"2025-01-31": 0, "2025-02-28": -1, "2025-03-31": float("inf"),
            "2025-04-30": 7, "2025-05-30": 8, "2025-06-30": 8,
            "2025-07-31": 20000, "2025-08-20": 1}
    w = distribution(data, "2025-08-29", 8, ["2025-05"])["1"]
    assert (w["rank"], w["n"], w["observed"]) == (0.5, 4, 7)
    assert w["bottom"] == 8 and w["q"]["95"] > 10000
    assert distribution(data, "2025-08-29", -1)["5"]["rank"] is None


def test_log_trend_zero_crossing_and_holdout():
    from vrt.fundamentals import slope, trend

    series = {year: 1.1 ** (year-2000) for year in range(2000, 2020)}
    assert slope(series, 20) == pytest.approx(.1)
    assert slope({**series, 2019: -2}, 5) is None
    assert trend(series)["gains"] == trend({**series, 2019: 500})["gains"]


def test_equity_decomposition_and_joint_scenarios():
    from vrt.fundamentals import value, scenarios

    start = value(.02, .13, .09, .5, .02)
    assert start["pe"] == pytest.approx(1.02*(1-.02/.13)/.07)
    assert start["half"] == 1
    assert value(-.01, .12, .08, .6, -.01)["pe"] > 0
    assert not value(.02, -.1, .1, .5, .02)
    states = {y: dict(growth=.01*y, roe=.1+.01*y) for y in range(7)}
    risk = scenarios(start, states, .02)
    assert risk["defensive"] <= start["pe"]
    assert risk["states"][2][1] == value(.02, .12, .09, .5, .02)["pe"]
