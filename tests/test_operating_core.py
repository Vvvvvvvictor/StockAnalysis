from vrt.operating import history
from vrt.operating_core import adjustments, bridge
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
    assert r["core"] == 101 and "beta" not in r
    assert r["retained"]["CREDIT_IMPAIRMENT_INCOME"] == -8
    assert r["adjustments"][0]["status"] == "PENDING_REVIEW"
    assert r["nopat"] == 101 * 0.8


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
    row = {"period": P, "terms": {P: 1}, "ebit": 50}
    bridge(row, {P: {"normalized": {"FE_INTEREST_INCOME": 4}}}, {P: entries})
    assert row["core"] == 58


def test_matched_core_only():
    q, h = "2026-09-30", "2026-06-30"
    from vrt.operating import ratios

    r = dict(
        period=q,
        assumptions=[],
        core=100,
        FE_INTEREST_EXPENSE=1,
        fcf=11,
        average=10,
        TOTAL_OPERATE_INCOME=200,
    )
    matched = dict(
        period=h,
        terms={h: 1},
        ebit=21,
        core=20,
        da=9,
        da_parts={},
        core_da=29,
        ebitda=30,
        core_da_period=h,
        TOTAL_OPERATE_INCOME=100,
        NETCASH_OPERATE=33,
        CONSTRUCT_LONG_ASSET=3,
        debt=30,
        net=5,
        fcf=30,
    )
    ratios(r, {h: matched})
    assert r["core_da"] == 29 and r["core_da_margin"] == 0.29 and r["core"] == 100
    assert r["fcf_conversion"] == 1 and r["owner"] == 24
    prior = dict(period="2026-03-31", FE_INTEREST_EXPENSE=1, fcf=11, average=10)
    ratios(prior, {h: matched})
    assert "core_da" not in prior


def test_combined_financial_expenses():
    from vrt.operating_filings import finance_lines
    from vrt.operating_beta import merge

    text = """2025 年度合并及公司利润表
单位为人民币千元
合并 合并 公司 公司
一、营业总收入  10,000  9,000  50  60
利息支出  四(23)  (12)  (3)  -  -
手续费及佣金支出  (234)  (231)  -  -
三、营业利润  5,000  4,000  50  60"""
    doc = filing()
    doc["items"] = list(finance_lines(text, P))
    raw = dict(
        TOTAL_OPERATE_INCOME=10000000, OPERATE_PROFIT=5000000, published="2026-01-02"
    )
    result = merge(raw, doc)
    assert result["FIN_INTEREST_COST"] == -12000
    assert result["FIN_FEE_COST"] == -234000
    assert "FIN_FEE_COST" not in merge(dict(raw, OPERATE_PROFIT=1), doc)
    assert not list(finance_lines(text.replace("千元", "元"), P))


def test_ev_sign_and_inverse():
    from vrt.operating_core import enterprise_values

    for ev in (0, -1, None, 100):
        r = dict(ev=ev, core=10, core_da=20, nopat=8, fcff=-7)
        enterprise_values(r)
        if ev == 100:
            assert r["ebit_yield"] == 0.1 and r["ebitda_multiple"] == 5
            assert r["fcff_yield"] == -0.07 and r["fcff_multiple"] is None
        else:
            assert r["ebit_yield"] is None and r["ebit_multiple"] is None


def test_four_column_consolidated_and_current_maturities():
    from vrt.operating_filings import fixed_income_lines

    text = """合并及公司资产负债表
单位:人民币千元
合并 合并 公司 公司
其他非流动资产  40,000  30,000  15,000  10,000
(11) 一年内到期的非流动资产
一年内到期的其他非流动资产  60,000  50,000
合 计 61,000 55,000
(20) 其他非流动资产
固定收益类产品  90,000  70,000
减：一年内到期的固定收益类产品  (60,000)  (50,000)
小 计 30,000 20,000
合 计 40,000 30,000"""
    values = {i["field"]: i["value"] for i in fixed_income_lines(text)}
    assert values == {
        "OTHER_NONCURRENT_ASSET": 40000000,
        "MATURING_PRODUCTS": 60000000,
        "NONCURRENT_DEPOSITS": 30000000,
    }
    assert not list(fixed_income_lines(text.replace("人民币千元", "美元")))


def test_trading_income_adjusted_once_and_future_notes_ignored():
    from vrt.operating_filings import trading_lines

    doc = filing()
    doc["items"] = list(
        trading_lines("""70、 公允价值变动收益
单位：元
交易性金融资产  11.00  4.00
远期外汇合约  3.00  2.00""")
    )
    raw = {P: dict(document=doc, normalized={"FAIRVALUE_CHANGE_INCOME": 14})}
    for t, expected in [(P, 39), ("2025-09-30", 50)]:
        row = {"period": t, "terms": {t: 1}, "ebit": 50}
        bridge(row, raw, {})
        assert row["core"] == expected


def test_negative_gap_does_not_block_core():
    row = dict(
        period=P, terms={P: 1}, ebit=100, subtotal=110, INCOME_TAX=20, TOTAL_PROFIT=100
    )
    bridge(row, {}, {})
    assert row["gap"] == -10 and row["gap_ratio"] == -0.1
    assert row["core"] == 100 and row["nopat"] == 80
