from vrt.operating_beta import merge, depreciation
from vrt.operating_filings import extract, evidence
from vrt.operating import DA
from vrt.store import atomic, dump

P = "2025-12-31"


def test_scope_units_and_prior():
    items = extract(
        """合并资产负债表
单位：千元
交易性金融资产  2,100.00  1,000.00
应收票据         50.00
母公司资产负债表
交易性金融资产  8,000.00  1,500.00
合并利润表
单位：元
其中：利息费用  0.00  22.00
母公司利润表
其中：利息费用  40.00  42.00
现金流量表补充资料
单位：元
投资性房地产折旧及摊销  51.00  19.00
长期股权投资减值损失  -100.00
""",
        P,
    )
    assert [i["value"] for i in items] == [2100000, 50000, 0, 51, -100]
    assert not items[1]["paired"]
    assert extract("合并利润表\n单位：元\n利息费用  9.00  1.00", "2025-09-30") == []


def test_correction_cutoff_and_merge(tmp_path):
    raw = {
        "published": "2026-01-10",
        "TRADE_FINASSET": None,
        "TRADE_FINASSET_NOTFVTPL": 22,
        "INVENTORY": 0,
        "MONETARYFUNDS": 50,
    }
    for i in (1, 2):
        doc = dict(
            id=str(i),
            symbol="SZSE:000001",
            period=P,
            published=f"2026-01-1{i}",
            retrieved=f"2026-01-2{i}",
            items=extract(
                "合并资产负债表\n单位：元\n存货 0.00 1.00\n货币资金 50.00 3.00\n合同资产 3.00 2.00\n应付票据 8.00",
                P,
            ),
        )
        atomic(tmp_path / "000001" / P / f"{i}.json", dump(doc))

    def get(day):
        return evidence(tmp_path, "SZSE:000001", P, "2026-01-" + day, raw)

    assert get("20") is None and get("21")["id"] == "1" and get("22")["id"] == "2"
    v = merge(raw, get("21"))
    assert v["TRADE_FINASSET"] == 22 and raw["TRADE_FINASSET"] is None
    assert v["CONTRACT_ASSET"] == 3 and "NOTE_PAYABLE" not in v and v["INVENTORY"] == 0
    raw["MONETARYFUNDS"] = 51
    assert "CONTRACT_ASSET" not in merge(raw, get("21"))


def test_combined_reference_and_conflicting_alias():
    raw = {"TRADE_FINASSET": 1, "TRADE_FINASSET_NOTFVTPL": 2}
    assert "TRADE_FINASSET" not in merge(raw, None)
    assert raw["sources"]["TRADE_FINASSET"] == "CONFLICT"
    row = dict(period=P, kind="年度", ebit=31, fcf=10, status={"ebit": "PARTIAL"})
    doc = {"document": {"items": [{"field": "COMBINED_DA", "status": "MATCHED"}]}}
    a = {"FA_IR_DEPR": 11}
    assert depreciation(a, doc, DA) == 11
    a["IA_AMORTIZE"] = 1
    assert depreciation(a, doc, DA) is None
    assert depreciation(a, {}, DA) == 12


def test_noncurrent_note_only():
    from vrt.operating_filings import deposit_lines

    t = "30、 其他非流动资产\n单位：元 账面价值\n定期存款及\n10.00 10.00 8.00 8.00\n大额存单\n合计 11.00 11.00 9.00 9.00"
    assert list(deposit_lines(t))[0]["value"] == 10
    assert not list(deposit_lines(t.replace("其他非流动资产", "货币资金")))


def test_replay_same_day_and_correction():
    from vrt.operating_history import replay

    def doc(p, day, uid, value):
        items = extract(
            f"合并利润表\n单位：元\n利润总额 {value}.00 10.00\n利息费用 2.00 1.00", p
        )
        return dict(
            symbol="X", period=p, published=day, id=uid, sha256=uid, items=items
        )

    docs = [
        doc("2026-03-31", "2026-04-25", "1", 5),
        doc(P, "2026-04-25", "2", 10),
        doc(P, "2026-05-02", "3", 20),
    ]
    rows = list(replay("X", docs))
    assert rows[0]["period"] == P and rows[0]["ebit"] == 12
    assert rows[1]["revisions"][P] == "2" and rows[2]["revisions"][P] == "3"


def test_comparative_and_tax_evidence():
    from vrt.operating_beta import comparative_da

    items = [
        dict(field=k, status="MATCHED", comparison_printed="10.00", scale=1) for k in DA
    ]
    assert comparative_da({"document": {"items": items}}, dict.fromkeys(DA, 10), DA)
    items[0]["comparison_printed"] = "9.00"
    assert not comparative_da({"document": {"items": items}}, dict.fromkeys(DA, 10), DA)
    doc = {
        "id": "1",
        "items": extract(
            "合并财务报表项目\n单位：元\n当期所得税费用 12.00 3.00\n递延所得税费用 -2.00 3.00",
            P,
        ),
    }
    assert merge({"INCOME_TAX": 10}, doc)["DEFERRED_TAX"] == -2
    assert "DEFERRED_TAX" not in merge({"INCOME_TAX": 9}, doc)


def test_separate_lease_supplement_and_blank_rows():
    block = """现金流量表补充资料
单位：千元
使用权资产摊销         1,100     1,200
长期资产的折旧与摊销    3,400     3,000
无形资产摊销             -         -
长期待摊费用摊销
股份支付的费用摊销     1,500     1,600
母公司财务报表附注"""
    items = extract(block, P)
    doc = {"document": {"items": items}}
    data = {"USERIGHT_ASSET_AMORTIZE": 1100000}
    assert depreciation(data, doc, DA) == 4500000
    assert depreciation(dict(data, USERIGHT_ASSET_AMORTIZE=1200000), doc, DA) is None
    assert depreciation(dict(data, IA_AMORTIZE=1), doc, DA) is None
    assert not any(i["field"] == "SUPPLEMENT_DA" for i in extract(block.replace(" -         -", " 2,000     3,000"), P))
    assert all(i["status"] == "PENDING_REVIEW" for i in items)
