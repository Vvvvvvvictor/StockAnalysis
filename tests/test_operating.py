from copy import deepcopy

import pytest

from vrt.operating import (
    CHECK,
    DA,
    capital,
    cumulative,
    history,
    period,
    reviewed,
    score,
)
from vrt.store import ROOT, configure

DATE = "2025-12-31"


def example():
    raw = {
        "NETPROFIT": 80,
        "PARENT_NETPROFIT": 55,
        "INCOME_TAX": 20,
        "TOTAL_PROFIT": 100,
        "FE_INTEREST_EXPENSE": 5,
        "FINANCE_EXPENSE": 40,
        "OPERATE_PROFIT": 89,
        "TOTAL_OPERATE_INCOME": 200,
        "OPERATE_COST": 65,
        "SALE_EXPENSE": 10,
        "MANAGE_EXPENSE": 10,
        "RESEARCH_EXPENSE": 5,
        "OPERATE_TAX_ADD": 2,
        "NETCASH_OPERATE": 70,
        "CONSTRUCT_LONG_ASSET": 30,
        "INVEST_INCOME": 10,
        "ASSET_IMPAIRMENT_INCOME": -12,
        "LEASE_LIAB": 12,
        "NONCURRENT_LIAB_1YEAR": 4,
        "SHORT_LOAN": 5,
        "LONG_LOAN": 9,
        "BOND_PAYABLE": 0,
        "MINORITY_EQUITY": 20,
        "END_CCE": 50,
    }
    r = {
        "status": "VERIFIED",
        "scope": "group",
        "interest_checked": True,
        "complete": True,
        "disjoint_expensed": True,
        "da": dict(zip(DA, [5, 3, 2, 10])),
        "core_da": dict(zip(DA, [3, 3, 2, 10])),
        "adjustments": [
            {
                "id": "sale",
                "field": "INVEST_INCOME",
                "effect": 10,
                "reason": "投资",
                "asset": "fund",
                "kind": "非经营",
                "source": "附注1",
                "status": "APPROVED",
            },
            {
                "id": "loss",
                "field": "ASSET_IMPAIRMENT_INCOME",
                "effect": -8,
                "reason": "投资减值",
                "asset": "fund",
                "kind": "非经营",
                "source": "附注2",
                "status": "APPROVED",
            },
        ],
        "other_cost": 5,
        "recurring": 0,
        "capital_checked": True,
        "other_debt": 0,
        "preferred_value": 0,
        "free_cash": 20,
        "reserve": 5,
        "liquid_outside_cash": 0,
        "cash_disjoint": True,
        "excluded_assets": {"fund": 15},
        "lease_principal": 7,
        "lease_interest": 3,
        "cash_normalization": 0,
        "after_tax_interest": 4,
        "net_borrowing": 1,
        "tax_rate": 0.2,
    }
    r["classification"] = dict.fromkeys(CHECK, "已逐项核对附注")
    return raw, r


def test_bridge_and_scope():
    raw, r = example()
    d = cumulative(raw, r, [])
    capital(d, r, 200)
    t = period({DATE: d}, DATE, "TTM", r)
    assert [t[k] for k in ["ebit", "ebitda", "core", "core_da"]] == [105, 125, 103, 121]
    assert t["gap"] == 0 and t["operating_da"] == t["core_da"] - t["core"]
    assert t["debt"] == 30 and t["ev"] == 220 and t["book_proxy"]
    assert t["ebitda_yield"] == 121 / 220 and t["ebit_yield"] == 103 / 220
    assert (t["lease_cash_fcf"], t["fcff"], t["fcfe"]) == (30, 40, 30)
    d = cumulative(raw, r, [])
    capital(d, dict(r, excluded_assets={}), 200)
    assert "ev" not in d


def test_signed_duplicate_pending_and_one_time():
    raw, r = example()
    a = r["adjustments"][0]
    assert "core" not in cumulative(raw, dict(r, adjustments=[a, a]), [])
    assert "core" not in cumulative(
        raw, r, [{"event_id": "loss", "review_status": "PENDING_REVIEW"}]
    )
    a["kind"] = "一次性经营"
    assert "core" not in cumulative(raw, r, [])
    a["independent_review"] = "人工复核记录"
    assert cumulative(raw, r, [])["core"] == 103


def test_missing_and_overlap():
    raw, r = example()
    raw.update(dict.fromkeys(DA, 10))
    assert cumulative(raw, {}, [])["ebitda"] is None
    assert cumulative(raw, dict(r, disjoint_expensed=False), [])["ebitda"] is None
    assert cumulative(raw, dict(r, da={"FA_IR_DEPR": 40}), [])["ebitda"] is None
    assert cumulative(dict(raw, FE_INTEREST_EXPENSE=None), r, [])["ebit"] is None
    assert "ebit" not in cumulative(dict(raw, TOTAL_PROFIT=90), r, [])
    assert cumulative(dict(raw, TOTAL_PROFIT=None), r, [])["ebit"] == 105
    d = cumulative(raw, dict(r, other_cost=3), [])
    capital(d, r, 200)
    t = period({DATE: d}, DATE, "TTM", r)
    assert t["gap"] == -2 and t["status"]["core"] == "PARTIAL" and "ebit_yield" not in t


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
    assert t["status"]["ebit"] == "PARTIAL" and result[-1]["ebit"] is None
    r = {
        "status": "ESTIMATED",
        "document_hash": "a" * 64,
        "hash_checked": True,
        "scope": "group",
        "date": DATE,
        "reviewer": "人工",
        "evidence": "年报",
        "assumption": "区间",
        "revisions": {"income_details": "a"},
    }
    assert reviewed(raw[t["period"]], r, DATE) == r
    assert not reviewed(raw[t["period"]], dict(r, revisions={}), DATE)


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


def test_combined_expense_note_and_verified_zero():
    raw, r = example()
    raw.update(
        FA_IR_DEPR=10, IA_AMORTIZE=None, LPE_AMORTIZE=None, USERIGHT_ASSET_AMORTIZE=7
    )
    amounts = {"combined_ex_rou": 10, "USERIGHT_ASSET_AMORTIZE": 7}
    r.update(combined_ex_rou=True, da=amounts, core_da=amounts)
    assert cumulative(raw, r, [])["ebitda"] == 122
    r["da"] = dict(amounts, IA_AMORTIZE=1)
    assert cumulative(raw, r, [])["ebitda"] is None
    raw["FE_INTEREST_EXPENSE"] = None
    assert (
        cumulative(raw, dict(r, confirmed_zero={"FE_INTEREST_EXPENSE": "附注3"}), [])[
            "ebit"
        ]
        == 100
    )
    raw["INVEST_INCOME"] = None
    assert "core" not in cumulative(raw, r, [])


def test_ttm_core_and_operating_da():
    raw, r = example()
    data = {}
    for p in ["2025-06-30", "2024-12-31", "2024-06-30"]:
        data[p] = cumulative(raw, r, [])
        capital(data[p], r, 200)
    t = period(data, "2025-06-30", "TTM", r)
    assert t["core_da"] - t["core"] == t["operating_da"] == 18
    data["2024-06-30"]["scope"] = "changed"
    assert period(data, "2025-06-30", "TTM", r)["core"] is None
