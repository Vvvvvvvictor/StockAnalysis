from vrt.history import sessions, summarize
from vrt.models import metrics
from vrt.providers import event, freshness
from vrt.store import ROOT, configure

POLICY = configure(ROOT / "config")["data_quality"]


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
    assert r["eps_ttm"] == r["normalized_eps_ttm"] == 4.5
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
