from math import isclose

import pytest

from scripts.forecast_audit import collect
from vrt.models import discounted, evaluate
from vrt.normalization import normalize
from vrt.outlook import cash, project
from vrt.projects import asset_flow, parent_sotp
from vrt.qualification import implied, qualify
from vrt.registry import selection
from vrt.store import ROOT, configure


def setup():
    cfg = configure(ROOT / "config")["valuation_models"]
    c = dict(type="growth", symbol="TEST", valuation_models=["forward_pe"])
    row = dict(
        period="2025-12-31",
        published="2026-03-01",
        currency="CNY",
        TOTAL_SHARE=10,
        TOTALOPERATEREVE=40,
        OPERATE_COST=10,
        SALE_EXPENSE=5,
        MANAGE_EXPENSE=4,
        OPERATE_TAX_ADD=1,
        PARENTNETPROFIT_ttm=20,
        KCFJCXSYJLR_ttm=19,
        NETCASH_OPERATE_ttm=23,
        current_share_eps_ttm=2,
    )
    normalize([row], [])
    quote = dict(period="2026-03-12", price=15, currency="CNY", shares=10)
    health = {
        k: dict(status="FRESH", period=row["period"])
        for k in (
            "financial_ratios",
            "income_statements",
            "balance_sheets",
            "cash_flow_statements",
            "earnings_forecasts",
        )
    }
    health["daily_prices"] = dict(status="FRESH")
    data = dict(
        financial_ratios=[row],
        daily_prices=[quote],
        metrics=[row],
        regime=dict(status="STRUCTURAL_CHANGE"),
        signal=dict(tags=["STATISTICAL_SHIFT"]),
        outlook=dict(reason="不足三季", cases={}),
    )
    return cfg, c, row, quote, health, data


def test_fallback_safety_and_preference():
    cfg, c, r, q, h, data = setup()

    def run():
        return evaluate(c, data, h, cfg, "2026-03-12")[0]

    m = run()
    fallback = m["pe_ttm"]
    assert (
        fallback["cases"]["BASE_CASE"]["value"] == 32
        and "不足三季" in fallback["fallback_reason"]
    )
    assert fallback["earnings_basis"] and fallback["readiness"]["confidence"] == "LOW"
    qualify(m, {}, "v", "2026-03-12", {})
    assert fallback["grade"] == "C" and selection(c, m)["primary"] == "pe_ttm"
    assert not selection(c, m)["rank_eligible"]
    r.update(adjusted_earnings_ttm=19, adjustments_ttm=["approved"])
    assert run()["pe_ttm"]["cases"]["BASE_CASE"]["value"] == 30.4
    r["recurring_earnings_ttm"] = 3
    assert not run()["pe_ttm"]["cases"]
    r["recurring_earnings_ttm"] = 19
    data["signal"]["tags"] = ["NEGATIVE_SHIFT"]
    assert not run()["pe_ttm"]["cases"]
    data["signal"]["tags"] = ["STABLE"]
    data["regime"]["status"] = "NORMAL"
    assert run()["forward_pe"]["cases"] and run()["pe_ttm"]["cases"]
    assert selection(c, run())["primary"] == "forward_pe"
    data["regime"]["status"] = "STRUCTURAL_CHANGE"
    h["cash_flow_statements"]["status"] = "FAILED"
    assert not run()["pe_ttm"]["cases"]


def test_no_imputation_and_market_independence():
    cfg, c, r, q, h, data = setup()
    assert r["core_profit"] is None
    r.update(RESEARCH_EXPENSE=2, INVEST_INCOME=100)
    normalize([r], [])
    assert r["core_profit"] == 18 and cash([r], "growth")["conversion_3y"] is None
    v = implied(q, cfg, h, c)["BASE_CASE"]
    assert isclose(
        v["fcfe_per_share"]
        * discounted(1, v["ke"], v["g"], [v["growth"]] * 5)["total"],
        q["price"],
    )
    assert isclose(v["eps"] * v["pe"], q["price"])
    assert not project([r], dict(tags=["NEGATIVE_SHIFT"]), [])["cases"]


def test_project_and_sotp():
    p = dict(
        kind="nuclear",
        state="construction",
        mw=1,
        commission=1,
        life=2,
        schedule=[
            dict(expansion=30, closure=0),
            dict(
                hours=10,
                grid_fraction=0.9,
                price=1,
                variable_cost=0.5,
                fixed_cost=20,
                depreciation=80,
                tax=0.25,
                maintenance=50,
                expansion=100,
                delta_wc=10,
            ),
        ],
    )
    assert asset_flow(p, 0) == -30
    assert asset_flow(p, 1) == 4400 * 0.75 + 80 - 50 - 100 - 10
    with pytest.raises(ValueError):
        asset_flow(dict(p, state="planned"), 1)
    assert (
        parent_sotp([dict(stake=0.6, equity=100, source="filing")], 20, 10, 5, 7) == 78
    )


def test_revision_not_visible():
    row = dict(
        period="2024-12-31",
        published="2025-03-01",
        updated="2026-03-01",
        retrieved="2026-04-01",
    )
    data = dict(financial_ratios=[row])
    assert collect(data, "2025-05-01", False) == []
    assert collect(data, "2026-03-31", True) == []


def test_seasonal_change_uses_distinct_quarters():
    from vrt.outlook import classify

    fin = []
    for i in range(24):
        margin = 0.12 if i < 4 else 0.1
        fin.append(
            dict(
                period=str(2025 - i // 4)
                + "-"
                + ("12-31", "09-30", "06-30", "03-31")[i % 4],
                TOTALOPERATEREVE_ttm=400,
                TOTALOPERATEREVE_ttm_yoy=0,
                TOTALOPERATEREVE_quarter=100,
                TOTALOPERATEREVE_quarter_yoy=0,
                core_margin_quarter=margin,
                core_margin_ttm=margin,
                core_profit_ttm=400 * margin,
                recurring_earnings_quarter=8,
                recurring_earnings_ttm=32,
                reported_earnings_ttm=32,
                NETCASH_OPERATE_ttm=40,
            )
        )
    signal = classify(fin, dict(status="STRUCTURAL_CHANGE"), [], False)
    assert signal["tags"] == ["POSITIVE_SHIFT"] and isclose(
        signal["margin_change_pp"], 2
    )
    forecast = project(fin, signal, [])
    assert forecast["forward_earnings"] == 32 and len(forecast["cases"]) == 3
    assert not project(fin, classify(fin, dict(status="NORMAL"), [], True), [])["cases"]
    del fin[1]
    assert not project(fin, signal, [])["cases"]


def test_model_preference_independent_of_recommendations():
    cfg, c, row, q, h, data = setup()
    data["regime"]["status"] = "NORMAL"
    c["type"] = "unclassified"
    c["preferred_model"] = "pe_ttm"
    models = evaluate(c, data, h, cfg, "2026-03-12")[0]
    assert not models["pe_ttm"]["recommended"]
    assert models["forward_pe"]["cases"] and models["pe_ttm"]["cases"]
    assert selection(c, models)["primary"] == "pe_ttm"


def test_pe_independent_inputs_and_revision_boundaries():
    from vrt.revisions import review

    cfg, c, row, quote, health, data = setup()
    health["balance_sheets"]["status"] = "MISSING"
    health["earnings_forecasts"]["status"] = "FAILED"
    health["balance_details"] = dict(status="FRESH", period=row["period"])

    def run():
        return evaluate(c, data, health, cfg, "2026-03-12")[0]["pe_ttm"]

    assert run()["cases"]
    event = dict(
        title="2025年度报告净利润重述",
        report_period=row["period"],
        notice_date="2026-03-10",
    )
    issue = review(
        event,
        dict(row, updated=None, retrieved="2026-03-12"),
        ["PARENTNETPROFIT"],
        "2026-03-12",
    )
    assert issue and not issue["updated"]
    health["financial_ratios"]["revision_reviews"] = [issue]
    assert "修订待核" in run()["reason"]
    issue["period"] = "2001-12-31"
    assert run()["cases"]
    row["source_discrepancy"] = True
    assert not run()["cases"]
    row.pop("source_discrepancy")
    row["reported_earnings_ttm"] = -1
    assert not run()["cases"]
    row["reported_earnings_ttm"] = 20
    quote["shares"] = 12
    assert not run()["cases"]
