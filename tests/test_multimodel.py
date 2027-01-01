import gzip
import json

import pytest

from scripts.archive import archive, tables
from vrt.models import FORMULA, evaluate
from vrt.registry import selection, validate_pool
from vrt.snapshot import history
from vrt.store import ROOT, configure, connect, dump


@pytest.fixture
def cfg():
    return configure(ROOT / "config")


def sample(cfg, kind="equipment"):
    c = dict(type=kind, symbol="SZSE:000001", valuation_models=["fcff", "forward_pe"])
    r = dict(
        period="2025-12-31",
        published="2026-03-01",
        TOTAL_SHARE=10,
        currency="CNY",
        EPSJB=2,
    )
    q = dict(period="2026-03-12", shares=10, currency="CNY", price=20)
    data = dict(
        daily_prices=[q],
        financial_ratios=[r],
        metrics=[dict(r, current_share_eps_ttm=2, PARENTNETPROFIT_ttm=20)],
    )
    health = {k: dict(status="FRESH") for k in (*data, "earnings_forecasts")}
    return (
        c,
        data,
        lambda: evaluate(c, data, health, cfg["valuation_models"], "2026-03-12")[0],
    )


def test_mapping_and_default(cfg):
    validate_pool(cfg, FORMULA)
    c, _, run = sample(cfg)
    models = run()
    assert models.keys() == FORMULA.keys()
    assert models["fcfe"]["status"] == "INSUFFICIENT_DATA"
    result = selection(c, models)
    assert result["primary"] == result["fallback_model"] == "forward_pe"
    assert result["fallback_reason"] == models["fcff"]["reason"]
    assert result == selection(c, json.loads(dump(models)))
    c["preferred_model"] = "forward_pe"
    assert selection(c, models)["primary"] == "forward_pe"
    b = models["forward_pe"]["cases"]["BASE_CASE"]
    assert b["mos"] == 1 - 20 / b["value"] and b["upside"] == b["value"] / 20 - 1
    c["type"] = "broker"
    models = run()
    assert not models["fcff"]["recommended"] and models["pb_roe"]["recommended"]
    assert "金融负债" in models["fcff"]["reason"]
    c["type"] = "unknown"
    assert run()["forward_pe"]["cases"]
    c["valuation_models"] = ["bad_model"]
    cfg["stocks"][c["symbol"]] = c
    with pytest.raises(ValueError, match="CONFIG_ERROR"):
        validate_pool(cfg, FORMULA)


def test_forecasts_after_disclosure_only(cfg):
    _, data, run = sample(cfg)
    data["regime"] = dict(status="STRUCTURAL_CHANGE")
    assert "结构变化" in run()["forward_pe"]["reason"]
    data["earnings_forecasts"] = [
        dict(
            published=d,
            forecasts=[
                dict(org=d, id=d, next_eps=eps, target_year=2027, expires="2026-04-30")
            ],
        )
        for d, eps in [("2026-02-20", 20), ("2026-03-03", 3)]
    ]
    assert not run()["forward_pe"]["cases"]
    cfg["valuation_models"]["post_change_reports"]["SZSE:000001"] = {
        d: dict(
            period="2025-12-31",
            report_date=d,
            published=d,
            org=d,
            target_year=2027,
            next_eps=eps,
            source="fixture",
            sha256="a" * 64,
        )
        for d, eps in [("2026-02-20", 20), ("2026-03-03", 3)]
    }
    result = run()
    assert result["forward_pe"]["cases"]["BASE_CASE"]["forward_eps"] == 3
    assert "结构变化" in result["fcff"]["reason"]


def test_share_bridge_requires_exact_endpoints(cfg):
    c, data, run = sample(cfg)
    event = cfg["valuation_models"]["share_events"][c["symbol"]] = dict(
        before=10, after=9, delta=-1, published="2026-03-05", effective="2026-03-12"
    )
    data["daily_prices"][0]["shares"] = 9
    assert run()["forward_pe"]["cases"]["BASE_CASE"]["inputs"]["eps"] == 20 / 9
    for key, value in [
        ("effective", "2026-03-13"),
        ("published", "2026-03-13"),
        ("delta", -2),
        ("after", 8),
    ]:
        old = event[key]
        event[key] = value
        assert "股本变动待复核" in run()["forward_pe"]["reason"]
        event[key] = old


def test_archive_and_legacy_history(cfg, tmp_path):
    db = connect(tmp_path / "db", cfg)
    folder = tmp_path / "archive"
    folder.mkdir()
    batch = {k: [] for k in tables if k != "candidate_history"}
    h = dict(date="2025-01-01", data_snapshot_id="one", model="forward_pe")
    old = dict(
        valuation_history=[h],
        valuation_models={
            "fcff": dict(status="REFERENCE_ONLY", cases={"BASE_CASE": dict(value=5)})
        },
    )
    batch["valuation_results"] = [["X", h["date"], "one", dump(old)]]
    batch["counts"] = {k: len(v) for k, v in batch.items()}
    with gzip.open(folder / "batch-0000000.json.gz", "wt") as f:
        json.dump(batch, f)
    archive(db, folder, True)
    with db:
        db.execute(
            "insert into candidate_history values(?,?,?,?)",
            (
                "X",
                "2026-01-01",
                "two",
                dump(dict(date="2026-01-01", data_snapshot_id="two", models={})),
            ),
        )
    archive(db, folder, False)
    target = connect(tmp_path / "target", cfg)
    archive(target, folder, True)
    rows = history(target, "X", "2026-02-01")
    assert len(rows) == 2 and list(rows[0]["models"]) == ["fcff"]
    assert rows[0]["models"]["fcff"]["base_value"] == 5 and rows[1]["models"] == {}
    assert target.execute("select snapshot from valuation_results").fetchone()[
        0
    ] == dump(old)


def test_reference_dividends_do_not_approve_ddm(cfg):
    _, data, _ = sample(cfg)
    data["financial_ratios"] = [
        dict(data["financial_ratios"][0], period=f"{year}-12-31")
        for year in (2025, 2024, 2023)
    ]
    data["dividends"] = [
        dict(
            period=r["period"],
            currency="CNY",
            EX_DIVIDEND_DATE=r["period"],
            TOTAL_SHARES=10,
            PRETAX_BONUS_RMB=10,
            published=r["period"],
        )
        for r in data["financial_ratios"]
    ]
    c = dict(symbol="SZSE:000001", type="consumer", valuation_models=["ddm"])

    def run(at="2026-03-12"):
        return evaluate(
            c,
            data,
            {k: dict(status="FRESH") for k in data},
            cfg["valuation_models"],
            at,
        )[0]

    assert run("2027-01-01")["dividend_reference"]["cases"]
    assert not run("2027-05-01")["dividend_reference"]["cases"]
    models = run()
    assert models["dividend_reference"]["cases"] and not models["ddm"]["cases"]
    data["dividends"][0]["TOTAL_SHARES"] = 9
    assert not run()["dividend_reference"]["cases"]


def test_unvalidated_display_and_coverage(cfg):
    from vrt.coverage import check_coverage
    from vrt.qualification import qualify

    c, _, run = sample(cfg)
    models = run()
    qualify(models, {}, "test", "2026-12-26", {})
    c["preferred_model"] = "forward_pe"
    choice = selection(c, models)
    assert choice["grade"] == "C" and not choice["rank_eligible"]
    assert choice["primary"] == "forward_pe" and not choice["fallback_model"]
    base = models[choice["primary"]]["cases"]["BASE_CASE"]
    assert base["value"] > 0 and base["mos"] == 1 - 20 / base["value"]
    report = dict(
        core=1,
        required=1,
        successful={"X": ["forward_pe"]},
        displayed={"X": "forward_pe"},
        counts={"核心齐全": 1, "默认成功": 1, "默认可算": 1, "至少一个成功": 1},
    )
    check_coverage(report, report)
    with pytest.raises(ValueError, match="coverage regression"):
        check_coverage(dict(report, displayed={}), report)
    with pytest.raises(ValueError, match="coverage regression"):
        check_coverage(report, {"counts": {"默认成功": 2}})
    with pytest.raises(ValueError, match="incomplete"):
        check_coverage(dict(report, core=0), report)


def test_recover_only_frozen_results(cfg, tmp_path):
    db = connect(tmp_path, cfg)
    h = dict(
        date="2026-01-01",
        model=None,
        model_version="3.2",
        compact=True,
        data_snapshot_id="frozen",
        models={
            "forward_pe": dict(
                model_status="REFERENCE_ONLY",
                grade="C",
                base_value=10,
                bear_value=8,
                bull_value=12,
                margin_of_safety=0.2,
            )
        },
    )
    db.execute(
        "insert into candidate_history values(?,?,?,?)",
        ("X", h["date"], "frozen", dump(h)),
    )
    (row,) = history(db, "X", h["date"])
    assert row["repair_source"] == "frozen" and row["model"] == "forward_pe"
    assert row["base_value"] == 10 and row["margin_of_safety"] == 0.2
    assert db.execute("select summary from candidate_history").fetchone()[0] == dump(h)


def test_tax_adjusted_profit_does_not_require_invested_capital():
    from vrt.models import rolling

    row = dict(
        published="2026-04-01",
        TOTAL_PROFIT_ttm=100,
        INCOME_TAX_ttm=20,
        FE_INTEREST_EXPENSE_ttm=5,
    )
    rolling({"2025-12-31": row}, False)
    assert row["nopat"] == 84 and "roic_ttm" not in row


def test_h_share_cancellation_requires_matching_disclosures(cfg):
    from vrt.snapshot import reconcile_cancellation

    _, data, run = sample(cfg)
    event = dict(
        period="2025-12-31",
        effective="2026-03-12",
        published="2026-03-12",
        mainland=7,
        h_before=3,
        h_after=2,
        before=10,
        after=9,
        delta=-1,
        prior_source="https://example.com/previous",
        prior_sha256="a" * 64,
        source="https://example.com/change",
        sha256="b" * 64,
    )
    data["balance_details"] = [
        dict(period=event["period"], SHARE_CAPITAL=10, TOTAL_PARENT_EQUITY=30)
    ]
    data["financial_ratios"][0].update(TOTAL_SHARE=9, BPS=3, ROEJQ=12)
    original = data["daily_prices"][0]
    for change in (
        {"h_after": 1},
        {"published": "2026-03-13"},
        {"period": "2025-09-30"},
        {"delta": 1},
    ):
        reconcile_cancellation(data, event | change, "2026-03-12")
        assert data["daily_prices"][0] == original
        assert "股本变动待复核" in run()["forward_pe"]["reason"]
    reconcile_cancellation(data, event, "2026-03-12")
    assert original["shares"] == data["daily_prices"][0]["reported_shares"] == 10
    assert data["daily_prices"][0]["shares"] == 9
    assert run()["forward_pe"]["cases"]["BASE_CASE"]["inputs"]["eps"] == 20 / 9
    data["financial_ratios"][0]["BPS"] = 5
    assert "注销前归母权益" in run()["pb_roe"]["reason"]
