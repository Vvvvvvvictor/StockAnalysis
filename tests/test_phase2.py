from vrt.history import sessions, summarize
from vrt.models import evaluate, metrics
from vrt.providers import Provider, event, freshness, quality
from vrt.screen import grade, trends
from vrt.store import ROOT, configure, connect, save

CFG = configure(ROOT / "config")
POLICY = CFG["data_quality"]
SCREEN_CFG = CFG["screen"]


def test_flow_and_shares():
    data = [
        dict(
            period=d,
            published=d,
            TOTAL_SHARE=10,
            EPSJB=x / 10,
            PARENTNETPROFIT=x,
            KCFJCXSYJLR=x,
            NETPROFIT=x,
            FE_INTEREST_EXPENSE=x,
            TOTAL_PARENT_EQUITY=x,
        )
        for d, x in zip(
            ["2025-03-31", "2024-12-31", "2024-09-30", "2024-06-30", "2024-03-31"],
            [15, 40, 30, 20, 10],
        )
    ]

    def run():
        return metrics({"financial_ratios": data})[0]

    r = run()
    assert r["eps_ttm"] == r["current_share_eps_ttm"] == r["normalized_eps_ttm"] == 4.5
    assert r["NETPROFIT_ttm"] == r["FE_INTEREST_EXPENSE_ttm"] == 45
    assert r["roe_ttm"] == 45 / 12.5 and "TOTAL_PARENT_EQUITY_ttm" not in r
    data[0]["TOTAL_SHARE"] = 20
    assert "eps_ttm" not in run() and run()["normalized_eps_ttm"] == 2.25
    data.pop()
    assert "normalized_eps_ttm" not in run()


def test_due_and_event():
    assert event("2025年度业绩快报")[0] == "FLASH"
    assert event("2025年一季度业绩预告")[0] == "GUIDANCE"
    assert event("2025年第三季度报告（修订版）") == ("REVISION", "2025-09-30")
    assert (
        freshness(
            "financial_ratios",
            dict(period="2025-06-30", published="2025-10-31"),
            "2025-11-01",
            POLICY,
        )
        == "STALE"
    )


def test_percentiles():
    end = "2025-12-31"
    records = [
        dict(
            period=d,
            provider="baostock",
            listed="2024-01-02",
            close=10,
            trading=True,
            peTTM=10,
            pbMRQ=-1,
        )
        for d in sorted(sessions("2024-01-02", end), reverse=True)
    ]

    def run(r):
        return summarize(r, dict(period=end, price=10), POLICY)

    assert not run(records[:2])["windows"]
    records[1]["peTTM"] = -2
    records[2]["trading"] = False
    records[3]["peTTM"] = None
    records[4]["peTTM"] = 1e6
    windows = run(records)["windows"]
    assert [a["window"] for a in windows] == ["1Y", "IPO"]
    assert all(a["percentile"] == 0.5 and a["n"] == a["expected"] - 4 for a in windows)
    records[0]["close"] = 11
    assert "冲突" in run(records)["reason"]
    records[0]["close"] = 10
    records[1]["provider"] = "other"
    assert not run(records)["windows"]


def test_short_listing_history():
    end = "2025-12-31"
    listed = "2022-06-01"
    records = [
        dict(
            period=d,
            provider="baostock",
            listed=listed,
            close=10,
            trading=True,
            peTTM=15 + (i % 5),
            pbMRQ=2.0,
        )
        for i, d in enumerate(sorted(sessions(listed, end), reverse=True))
    ]
    res = summarize(records, dict(period=end, price=10), POLICY)
    got_windows = {a["window"] for a in res["windows"] if a["metric"] == "peTTM"}
    assert {"1Y", "3Y", "IPO"} <= got_windows
    assert "5Y" not in got_windows and "10Y" not in got_windows
    excluded_windows = {a["window"] for a in res["excluded"]}
    assert {"5Y", "10Y"} <= excluded_windows


def test_screener_grades_and_warnings():
    full_pass = dict(
        gross=0.45,
        net=0.20,
        roic=0.22,
        roe=0.20,
        capex_sales=0.04,
        capex_cfo=0.20,
        conversion=1.05,
        fcf_years=5,
        leverage=0.3,
        goodwill=0.05,
        profitable_years=5,
        positive_quarters=4,
    )
    ok = grade(full_pass, dict(business_type="consumer", risk_tags=[]), SCREEN_CFG, [])
    assert ok["status"] == "PASS" and ok["score"] == 100 and ok["coverage"] == 1.0

    # One failure -> BORDERLINE
    one_fail = dict(full_pass, gross=0.25)
    b = grade(one_fail, dict(business_type="consumer", risk_tags=[]), SCREEN_CFG, [])
    assert b["status"] == "BORDERLINE" and b["failed"] == ["gross"] and b["score"] == 92

    # Cyclical tag -> FAIL even with 100 points
    cyc = grade(
        full_pass, dict(business_type="consumer", risk_tags=["cyclical"]), SCREEN_CFG, []
    )
    assert cyc["status"] == "FAIL"

    # Missing indicator -> UNKNOWN, INSUFFICIENT_DATA, no score renormalization
    missing = dict(full_pass, roic=None)
    ins = grade(missing, dict(business_type="consumer", risk_tags=[]), SCREEN_CFG, [])
    assert (
        ins["status"] == "INSUFFICIENT_DATA"
        and ins["unknown"] == ["roic"]
        and ins["score"] is None
        and ins["points"] == 85
        and ins["coverage"] == 0.85
    )

    # Bank / utility -> SPECIAL_CATEGORY
    sp = grade(full_pass, dict(business_type="utility", risk_tags=["heavy"]), SCREEN_CFG, [])
    assert sp["status"] == "SPECIAL_CATEGORY" and sp["score"] is None

    # TTM trend warning detection
    fin = [
        dict(
            period="2026-09-30",
            TOTALOPERATEREVE_ttm=90,
            KCFJCXSYJLR_ttm=8,
            gross_ttm=0.30,
            roic_ttm=0.12,
            fcf_ttm=5,
            net_debt=20,
            INVENTORY_yoy=0.30,
            ACCOUNTS_RECE_yoy=0.05,
            TOTALOPERATEREVE_ttm_yoy=0.05,
        ),
        dict(
            period="2025-09-30",
            TOTALOPERATEREVE_ttm=100,
            KCFJCXSYJLR_ttm=10,
            gross_ttm=0.35,
            roic_ttm=0.16,
            fcf_ttm=8,
            net_debt=10,
        ),
    ]
    flags = trends(fin, SCREEN_CFG["excess_growth"])
    assert all(
        flags[k] is True
        for k in [
            "TOTALOPERATEREVE_ttm",
            "KCFJCXSYJLR_ttm",
            "gross_ttm",
            "roic_ttm",
            "fcf_ttm",
            "net_debt",
            "INVENTORY",
        ]
    )
    assert flags["ACCOUNTS_RECE"] is False


def test_forward_pe_priority():
    at = "2026-12-24T16:00:00+08:00"
    company = dict(
        symbol="SZSE:000001", name="Test", industry="测试", type="growth", valuation_models=["forward_pe"]
    )
    health = {
        k: dict(status="FRESH", period="2026-09-30")
        for k in ["daily_prices", "financial_ratios", "earnings_forecasts"]
    }
    data = dict(
        daily_prices=[dict(period="2026-12-24", price=20.0, shares=100.0, currency="CNY")],
        financial_ratios=[
            dict(period="2026-09-30", published="2026-10-30", TOTAL_SHARE=100.0, currency="CNY", EPSJB=1.0),
            dict(period="2025-12-31", published="2026-04-20", TOTAL_SHARE=100.0, currency="CNY", EPSJB=1.0),
        ],
        metrics=[dict(period="2026-09-30", published="2026-10-30", normalized_eps_ttm=1.2)],
        earnings_forecasts=[
            dict(
                published="2026-12-01",
                forecasts=[
                    dict(org="OrgA", id="R1", target_year=2027, expires="2027-03-01", next_eps=1.5)
                ],
            )
        ],
    )
    # 1. Valid analyst forecast wins
    models, _, _ = evaluate(company, data, health, CFG["valuation_models"], at)
    assert models["forward_pe"]["cases"]["BASE_CASE"]["forward_eps"] == 1.5
    assert "机构" in models["forward_pe"]["basis"]
    assert len({case["forward_eps"] for case in models["forward_pe"]["cases"].values()}) == 3
    # 2. Missing forecast -> TTM extrapolation
    health["earnings_forecasts"]["status"] = "MISSING"
    models, _, _ = evaluate(company, data, health, CFG["valuation_models"], at)
    assert "滚动盈利外推" in models["forward_pe"]["basis"]
    assert abs(models["forward_pe"]["cases"]["BASE_CASE"]["forward_eps"] - 1.2 * 1.03) < 1e-9
    # 3. Missing TTM -> annual EPS fallback
    data["metrics"] = [dict(period="2026-09-30", published="2026-10-30")]
    models, _, _ = evaluate(company, data, health, CFG["valuation_models"], at)
    assert "年度 EPS 外推" in models["forward_pe"]["basis"]


def test_revision_announcement_scopes_model_blockers(tmp_path):
    db = connect(tmp_path, CFG)
    s = "SZSE:000915"
    at = "2026-11-12T16:00:00+08:00"
    period = "2026-09-30"
    row = dict(
        period=period,
        published="2026-10-30",
        updated="2026-10-30",
        TOTAL_SHARE=100,
        currency="CNY",
    )
    with db:
        save(db, s, "financial_ratios", "datacenter", [row], "2026-11-01")
    company = dict(
        symbol=s,
        name="Test",
        industry="测试",
        type="growth",
        valuation_models=["forward_pe"],
    )
    data = dict(
        daily_prices=[dict(period="2026-11-12", price=20, shares=100, currency="CNY")],
        financial_ratios=[row],
        metrics=[
            dict(period=period, published=row["published"], normalized_eps_ttm=1.2)
        ],
    )
    for hour, (title, affected, blocked) in enumerate(
        [
            ("2000年度报告净利润更正", "2000-12-31", False),
            ("2026年第三季度报告文字更正", None, False),
            ("2026年第三季度报告净利润更正", period, True),
        ],
        start=10,
    ):
        day = "2026-11-10"
        notice = dict(
            kind="REVISION",
            report_period=affected or period,
            notice_date=day,
            title=title,
        )
        with db:
            save(
                db,
                s,
                "announcements",
                "notices",
                [dict(period=day, published=day, events=[notice])],
                f"{day}T{hour}:00:00+08:00",
            )
        q = quality(db, s, "financial_ratios", at, POLICY)
        assert q["status"] == q["freshness"] == "FRESH"
        reviews = q["revision_reviews"]
        if affected:
            (issue,) = reviews
            assert issue["period"] == affected and issue["notice"] == day
            assert "PARENTNETPROFIT" in issue["fields"]
        else:
            assert not reviews
        health = dict(
            daily_prices=dict(status="FRESH"),
            financial_ratios=q,
            earnings_forecasts=dict(status="MISSING"),
        )
        model = evaluate(company, data, health, CFG["valuation_models"], at)[0][
            "forward_pe"
        ]
        assert bool(model["readiness"]["revision_blockers"]) is blocked
        assert bool(model["cases"]) is not blocked, model["reason"]


def test_prefetch_failure_falls_back(monkeypatch):
    p = Provider(CFG["providers"])

    class BadResp:
        def json(self):
            return {"result": {"pages": 2, "data": []}}

    monkeypatch.setattr(p, "get", lambda *a, **kw: BadResp())
    p.prefetch("balance_details", ["SSE:600519", "SZSE:000858"])
    assert p.batch == {}


def test_baostock_missing_is_not_supported(monkeypatch):
    import importlib.util

    import pytest

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    p = Provider(CFG["providers"])
    with pytest.raises(NotImplementedError):
        p.fetch("baostock", "historical_valuation", "SSE:600900", [], False)
