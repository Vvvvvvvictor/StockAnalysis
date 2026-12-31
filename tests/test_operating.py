from copy import deepcopy

import pytest

from vrt.operating import (
    capital,
    cumulative,
    history,
    period,
    score,
)
from vrt.store import ROOT, configure

DATE = "2025-12-31"


def test_reconciliation_is_a_diagnostic():
    r = cumulative(
        dict(TOTAL_PROFIT=90, NETPROFIT=80, INCOME_TAX=20, FE_INTEREST_EXPENSE=5)
    )
    row = period({DATE: r}, DATE, "TTM")
    assert row["ebit"] == 95 and row["difference"] == 10
    assert cumulative(dict(NETPROFIT=80, INCOME_TAX=20))["TOTAL_PROFIT"] == 100
    assert cumulative({})["FE_INTEREST_EXPENSE"] is None


def test_financial_assets_and_current_maturities():
    raw = {
        DATE: {
            "document": {
                "items": [
                    dict(field="NONCURRENT_DEPOSITS", value=18, total=20, page=2)
                ],
                "url": "url",
            }
        }
    }
    d = cumulative(
        dict(
            MONETARYFUNDS=20,
            END_CCE=10,
            SHORT_LOAN=5,
            NONCURRENT_LIAB_1YEAR=3,
            LEASE_LIAB=2,
            TRADE_FINASSET=6,
            MINORITY_EQUITY=1,
        )
    )
    capital(d, raw, DATE, 100)
    assert d["debt"] == 10 and d["nonop"] == 44 and d["ev"] == 67
    d["OTHER_NONCURRENT_ASSET"] = 10
    capital(d, raw, "2026-03-31", 100)
    assert d["ev"] == 76
    capital(d, raw, "2025-09-30", 100)
    assert d["ev"] == 85


def test_period_and_revision():
    rows = [
        {
            "period": p,
            "published": p,
            "currency": "CNY",
            "scope": "consolidated",
            "revision": "a",
            "TOTAL_PROFIT": v,
            "FE_INTEREST_EXPENSE": v / 10,
            "ACCOUNTS_RECE": v,
        }
        for p, v in [
            ("2026-06-30", 200),
            ("2025-06-30", 60),
            ("2025-03-31", 20),
            ("2024-12-31", 100),
            ("2024-06-30", 50),
        ]
    ]
    x = {
        "generated_at": DATE,
        "company": {"symbol": "demo"},
        "financial_statements": {"income_details": rows},
        "analysis": {},
        "market_cap": 10,
    }
    original = deepcopy(x)
    result, raw, _, _ = history(x, {})
    t, q = result[:2]
    assert x == original and t["period"] == "2025-06-30"
    assert t["ebit"] == 121 and q["ebit"] == 44 and t["ACCOUNTS_RECE"] == 60
    assert "beta" not in t and result[-1]["ebit"] is None
    assert raw[t["period"]]["revisions"] == {"income_details": "a"}


@pytest.mark.parametrize("heavy", [True, False])
def test_no_standard_profit_score(heavy):
    c = configure(ROOT / "config")["operating"]
    item = {
        "heavy": heavy,
        "bank": False,
        "latest": {"ebit": 1e9, "ebitda": 1e10},
        "rows": [],
        "alerts": [],
    }
    score(item, [], c)
    assert item["coverage"] == 0 and item["total"] is None and not item["eligible"]
    item["latest"].update({k: v[1] for k, v in c["ranges"].items()})
    score(item, [], c)
    assert item["details"]["ebitda_yield"]["weight"] == (1 if heavy else 2)
    assert item["total"] is not None


def test_estimates_are_scored_independently_of_risk():
    c = configure(ROOT / "config")["operating"]
    item = dict(
        bank=False,
        heavy=False,
        rows=[],
        latest=dict(ebit_yield=0.12, status={"core": "PARTIAL"}),
        alerts=["risk"],
    )
    score(item, [], c)
    assert (
        item["total"] == 100
        and item["risks"] == ["risk"]
        and item["risk_capped"] == c["risk_cap"]
        and item["details"]["ebit_yield"]["score"] == 100
    )
