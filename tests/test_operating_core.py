from vrt.operating import history
from vrt.operating_core import adjustments, bridge, derived
from vrt.operating_filings import extract
from vrt.store import atomic, dump

P = "2025-12-31"


def filing():
    return {
        "symbol": "SZSE:000001",
        "id": "1",
        "published": "2026-01-02",
        "retrieved": "2026-01-03",
        "period": P,
        "url": "https://example.org/a.pdf",
        "sha256": "a" * 64,
        "unit": "CNY",
        "scope": "合并报表及附注候选",
        "items": extract(
            """合并利润表
单位：元
利润总额  100.00  90.00
净利润  80.00  70.00
利息费用  5.00  3.00
利息收入  4.00  2.00
信用减值损失  -8.00  -2.00
现金流量表补充资料
单位：元
长期股权投资减值损失  -12.00
""",
            P,
        ),
    }


def test_pdf_fills_api_and_bridge(tmp_path):
    d = filing()
    atomic(tmp_path / "000001" / P / "1.json", dump(d))
    record = {
        "period": P,
        "published": d["published"],
        "currency": "CNY",
        "scope": "consolidated",
        "NETPROFIT": 80,
        "TOTAL_PROFIT": 100,
        "INCOME_TAX": 20,
        "FE_INTEREST_EXPENSE": None,
    }
    x = {
        "generated_at": "2026-02-01",
        "company": {"symbol": d["symbol"]},
        "financial_statements": {"income_details": [record]},
        "analysis": {},
        "market_cap": None,
    }
    rows, raw, _, _ = history(x, {"filing_dir": tmp_path})
    r = rows[0]
    assert r["ebit"] == 105 and raw[P]["FE_INTEREST_EXPENSE"] is None
    assert r["beta"]["core"] == 101 and r["core"] is None
    assert r["beta"]["retained"]["CREDIT_IMPAIRMENT_INCOME"] == -8
    assert r["beta"]["status"]["core"] == "PARTIAL"
    assert r["beta"]["core_nopat"] == 101 * 0.8


def test_event_hash_sign_and_deduplication():
    d = filing()
    e = {
        "symbol": d["symbol"],
        "publication_date": d["published"],
        "document_hash": d["sha256"],
        "source_url": d["url"],
        "source_page": 1,
        "accounting_item": "investment_impairment",
        "affected_asset": "associate",
        "review_status": "PENDING_REVIEW",
        "included_in_reported_profit": True,
        "operating_or_nonoperating": "nonoperating",
        "pretax_amount": -12,
        "justification": "note",
        "report_period": P,
    }
    entries = list(adjustments(d, [e, e]))
    assert len(list(adjustments(d, [dict(e, document_hash="b" * 64)]))) == 1
    row = {"period": P, "terms": {P: 1}, "beta": {"ebit": 50, "status": {}}}
    bridge(row, {P: {"normalized": {"FE_INTEREST_INCOME": 4}}}, {P: entries})
    assert row["beta"]["core"] == 58


def test_matched_core_only():
    q, h = "2026-09-30", "2026-06-30"
    r = {"period": q, "beta": {"core": 100, "ebitda_period": h, "status": {}}}
    matched = {"beta": {"core_da": 29, "core_da_period": h, "core_da_margin": 0.29}}
    derived(r, {h: matched})
    assert r["beta"]["core_da"] == 29 and r["beta"]["core_da_margin"] == 0.29
    assert r["beta"]["core"] == 100
