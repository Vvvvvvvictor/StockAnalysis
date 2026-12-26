from types import SimpleNamespace

import pytest

from vrt.models import evaluate
from vrt.providers import Provider, quality
from vrt.store import ROOT, configure, connect, now, rows, save


@pytest.fixture
def cfg():
    return configure(ROOT / "config")


def test_forecast_independent_of_unused_columns(cfg):
    period = "2026-09-30"
    at = "2026-12-25"
    c = dict(
        symbol="SZSE:000001", type="growth", valuation_models=["forward_pe", "fcff"]
    )
    ratio = dict(period=period, TOTAL_SHARE=10, currency="CNY", BPS=None, ROEJQ=None)
    data = dict(
        daily_prices=[dict(price=15, shares=10, currency="CNY")],
        financial_ratios=[ratio],
        metrics=[dict(period=period)],
        earnings_forecasts=[
            dict(
                published="2026-12-01",
                forecasts=[
                    dict(
                        org="A",
                        id="F",
                        next_eps=2,
                        target_year=2027,
                        expires="2027-02-28",
                    )
                ],
            )
        ],
    )
    health = {k: dict(status="FRESH") for k in data}
    config = cfg["valuation_models"]

    def run():
        return evaluate(c, data, health, config, at)[0]

    original = run()["forward_pe"]["cases"]
    assert original["BASE_CASE"]["value"] == 32
    health["financial_ratios"].update(
        status="FIELD_MISSING", freshness="FRESH", schema_gap=True
    )
    health["cash_details"] = dict(status="INVALID")
    result = run()
    assert result["forward_pe"]["cases"] == original
    assert "ROEJQ" in result["forward_pe"]["readiness"]["missing_optional_fields"]
    assert (
        "fcff_filings.approval"
        in result["fcff"]["readiness"]["missing_required_fields"]
    )
    assert not result["fcff"]["cases"]
    ratio["TOTAL_SHARE"] = 11
    assert run()["forward_pe"]["readiness"]["evidence"] == "CONFLICT"
    ratio["TOTAL_SHARE"] = 10
    health["financial_ratios"]["freshness"] = "STALE"
    assert not run()["forward_pe"]["cases"]
    health["financial_ratios"]["freshness"] = "FRESH"
    data["metrics"][0]["period"] = "2026-06-30"
    assert not run()["forward_pe"]["cases"]


def test_prelisting_zero_mapped_row(cfg, monkeypatch, tmp_path):
    p = Provider(cfg["providers"])
    symbol = "SZSE:300760"
    day = "2017-06-30"

    def item(d):
        return dict(
            SECUCODE="300760.SZ",
            CURRENCY="CNY",
            ORG_TYPE="通用",
            REPORT_DATE=d,
            NOTICE_DATE=d,
            TOTAL_OPERATE_INCOME=10,
        )

    k = "income_details"
    bad = item(day)
    valid = dict(item("2025-12-31"), NETPROFIT=7)
    monkeypatch.setattr(
        p,
        "get",
        lambda *a, **kw: SimpleNamespace(
            json=lambda: {"result": {"data": [valid, bad]}}
        ),
    )
    assert len(p.fetch("datacenter", k, symbol, [], True)) == 1
    db = connect(tmp_path, cfg)
    with db:
        save(
            db,
            symbol,
            k,
            "datacenter",
            [
                dict(
                    period=valid["REPORT_DATE"],
                    published=valid["NOTICE_DATE"],
                    NETPROFIT=7,
                )
            ],
            "2026-01-01",
        )
    bad["REPORT_DATE"] = "2024-06-30"
    assert p.update(db, symbol, k, True) == "INVALID"
    q = quality(db, symbol, k, now(), cfg["data_quality"], listed="2018-10-16")
    assert "2024-06-30 no numeric mapped fields" in q["error"]
    assert q["schema_status"] == "INVALID" and q["retained"]
    assert day not in q["period_gaps"]
    assert rows(db, symbol, k, now())[0]["NETPROFIT"] == 7


def test_reviewed_module_is_local(cfg, tmp_path):
    db = connect(tmp_path, cfg)
    symbol = "SZSE:300760"
    p = Provider(cfg["providers"])
    p.cfg["filings"] = {}
    assert p.update(db, symbol, "annual_filings") == "MISSING"
    q = quality(db, symbol, "annual_filings", now(), cfg["data_quality"])
    assert q["review_status"] == "NOT_REVIEWED"
    assert q["network_status"] == "LOCAL"
    assert "API_EMPTY" not in q["error"]


def test_report_candidates_are_never_approved(tmp_path, monkeypatch):
    from scripts.filing_candidates import inspect_pdf

    period = "2025-09-30"
    event = dict(
        kind="FORMAL",
        report_period=period,
        title="测试第三季度报告",
        url="https://data.eastmoney.com/notices/detail/000001/AN123.html",
    )
    snapshot = dict(
        company=dict(symbol="SZSE:000001"),
        announcements=[dict(events=[event, dict(event, title="报告摘要")])],
        financial_metrics=[dict(period=period, TOTALOPERATEREVE=1234)],
    )
    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(b"placeholder")
    monkeypatch.setattr(
        "scripts.filing_candidates.subprocess.run",
        lambda *a, **kw: SimpleNamespace(
            stdout="000001 2025年第三季度报告\n营业收入 1,234.00\f1,234.00".encode()
        ),
    )
    result = inspect_pdf(snapshot, period, pdf)
    assert result["status"] == "PENDING_REVIEW" and len(result["announcements"]) == 1
    assert [hit["page"] for hit in result["fields"]["revenue"]["hits"]] == [1, 2]
