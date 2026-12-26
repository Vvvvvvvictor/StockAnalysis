from copy import deepcopy

import pytest

from vrt.attribution import attribution
from vrt.backtest import walk_forward
from vrt.bank import project
from vrt.calibration import resolve
from vrt.forecast import fit
from vrt.models import metrics
from vrt.normalization import events, normalize
from vrt.regime import detect


def event(**extra):
    row = dict(
        symbol="TEST",
        event_id="test",
        report_period="2024-12-31",
        publication_date="2025-03-01",
        reviewed_at="2025-03-02",
        reviewed_by="analyst",
        accounting_item="disposal_loss",
        affected_asset="factory",
        pretax_amount=-100,
        tax_effect=20,
        minority_effect=-10,
        attributable_amount=-70,
        cash_or_noncash="noncash",
        operating_or_nonoperating="nonoperating",
        included_in_reported_profit=True,
        included_in_statutory_adjusted_profit=False,
        recurrence_probability=0,
        expected_recurring_amount=0,
        source_url="https://example.org/report",
        source_page=2,
        document_hash="a" * 64,
        review_status="APPROVED",
        justification="annual note",
    )
    return dict(row, **extra)


def approved(*entries):
    return list(
        events(
            "TEST",
            entries,
            dict(
                eligible=["disposal_loss", "disposal_gain", "investment_impairment"],
                protected=["credit_loss"],
            ),
            "2025-04-01",
        )
    )


def test_event_window():
    rows = [
        dict(
            period=d,
            PARENTNETPROFIT=1,
            PARENTNETPROFIT_ttm=1,
            PARENTNETPROFIT_quarter=1,
            KCFJCXSYJLR=2,
        )
        for d in ("2024-12-31", "2025-09-30", "2025-12-31")
    ]
    normalize(rows, approved(event()))
    assert [r["normalized_operating_earnings_ttm"] for r in rows] == [71, 71, 1]
    assert (
        rows[1]["normalized_operating_earnings"] == 1
        and rows[0]["statutory_adjusted_earnings"] == 2
    )
    gain = event(
        event_id="gain",
        accounting_item="disposal_gain",
        pretax_amount=100,
        tax_effect=-20,
        minority_effect=10,
        attributable_amount=70,
    )
    normalize(rows, approved(event(), gain))
    assert rows[0]["normalized_operating_earnings"] == 1
    for state in ("REJECTED", "PENDING_REVIEW", "DETECTED"):
        normalize(rows, approved(event(review_status=state)))
        assert rows[0]["normalized_operating_earnings"] == 1
    assert not approved(event(reviewed_at="2026-01-01"))
    with pytest.raises(ValueError):
        approved(event(), event(event_id="other"))


@pytest.mark.parametrize(
    "change",
    [
        dict(tax_effect=None),
        dict(minority_effect=0),
        dict(accounting_item="credit_loss"),
        dict(accounting_item="investment_impairment"),
    ],
)
def test_protected(change):
    with pytest.raises(ValueError):
        approved(event(**change))


def test_flow_and_residual():
    f = metrics(
        dict(
            income_details=[
                dict(
                    period=d,
                    published=d,
                    SALE_EXPENSE=i * 2,
                    CONTRACT_LIAB=i,
                    TOTALOPERATEREVE=10 * i,
                    PARENTNETPROFIT=i,
                    NETCASH_OPERATE=i,
                    SALES_SERVICES=2 * i,
                )
                for i, d in enumerate(("2024-03-31", "2024-12-31", "2025-03-31"), 1)
            ]
        )
    )
    assert f[0]["SALE_EXPENSE_ttm"] == 8 and "CONTRACT_LIAB_ttm" not in f[0]
    a = attribution(f)["quarter"]
    assert a["profit"]["residual"] == -14 and a["direct"]["residual"] == -2
    assert a["profit"]["parts"]["SALE_EXPENSE"] == -4


def test_structural():
    assert (
        detect(
            [
                dict(
                    period="2025-03-31",
                    TOTALOPERATEREVE_quarter_yoy=-0.7,
                    TOTALOPERATEREVE_ttm_yoy=-0.35,
                )
            ]
        )["status"]
        == "STRUCTURAL_CHANGE"
    )
    result = fit([(x, 10 + 0.3 * x, "Q1") for x in range(20)] + [(4, 999, "Q1")])
    assert result["fixed"] == pytest.approx(10) and result["rate"] == pytest.approx(0.3)
    with pytest.raises(ValueError):
        fit([(1, 10, "Q1")] * 20)


def test_hierarchy():
    p = dict(
        value=1,
        estimated_at="2020",
        data_sources=["test"],
        uncertainty=0.02,
        validation_status="VALIDATED",
        model_version="v",
        sample_period=["2018", "2019"],
        estimation_method="test",
    )
    assert (
        resolve("k", {"k": dict(p, estimated_at="2030")}, {"k": p}, {}, None, "2026")[
            "scope"
        ]
        == "industry"
    )


def test_capital():
    r = dict(
        TOTAL_SHARE=10,
        TOTALOPERATEREVE=60,
        INTEREST_NI=40,
        PARENTNETPROFIT=12,
        TOTAL_PROFIT=15,
    )
    f = dict(
        annual_roe_pct=12,
        parent_equity=110,
        hybrid=10,
        ordinary_bvps=10,
        cet1=80,
        earning_assets=900,
        fees=10,
        pref_paid=1,
        perpetual_paid=1,
    )
    b = dict(
        preferred_redeemed=True,
        perpetual_ttm=1,
        cet1_ratio=0.10,
        tier1=100,
        capital=130,
        leverage_exposure=1100,
        loans=600,
        base_growth=0.04,
        nim=0.03,
        credit_cost=0.01,
        cost_income=0.4,
        npl=0.01,
        coverage=2,
        cet1_min=0.095,
        tier1_min=0.10,
        total_min=0.13,
        leverage_min=0.04,
    )
    case = dict(ke=0.09, g=0.02, growth=0.20)
    a = project(r, f, b, case, 0.11, 0.9, [0.15])
    assert a["rim"] == pytest.approx(a["capital_ddm"])
    assert all(t["cet1_ratio"] >= 0.095 - 1e-9 for t in a["schedule"])
    assert a["opening_common_equity"] == 100
    assert a["schedule"][0]["hybrid_distribution"] == 1
    with pytest.raises(ValueError):
        project(r, f, b, case, 0.01, 0.9, [0.15])


def test_frozen():
    v = dict(
        symbol="TEST",
        target="2025-12-31",
        as_of="2024-12-31",
        universe_at_origin=True,
        parameters_at="2024",
        retrieved_at="2024",
        review_at="2024",
        public_at="2024",
        parameters={"k": 1},
        forecast={"profit": [2, 3, 4]},
    )
    y = {
        ("TEST", v["target"]): dict(
            first_release=True, published="2026-03-01", profit=4
        )
    }
    assert walk_forward([v, deepcopy(v)], y)["n"] == 1
    assert walk_forward([dict(v, review_at="2025")], y)["status"] == "INSUFFICIENT_DATA"
    assert (
        walk_forward([dict(v, universe_at_origin=False)], y)["status"]
        == "INSUFFICIENT_DATA"
    )
