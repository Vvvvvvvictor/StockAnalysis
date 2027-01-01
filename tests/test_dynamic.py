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
