from types import SimpleNamespace

import pytest

from vrt.bank import enrich
from vrt.completeness import window
from vrt.filings import normalize
from vrt.pipeline import bank_upgrade
from vrt.providers import FIELDS, Provider, due
from vrt.screen import bank_grade
from vrt.store import ROOT, configure, now


def test_period_scope_and_units():
    report = dict(
        period="2024-09-30",
        published="2024-10-25",
        url="https://example.org/t.pdf",
        sha256="a" * 64,
        multiplier=100000000,
        parent={},
        consolidated={
            "loans": [1, 12345.67],
            "nim_pct": [1, 2.2, 1],
            "npl_pct": [1, 1.1, 1],
        },
    )
    f = normalize(report, True)
    f.update(reconciliation={"conflicts": []}, revision="mock")
    old = dict(period="2023-09-30", NON_PERFORMING_LOAN=85000000)
    r = dict(
        period=report["period"],
        NON_PERFORMING_LOAN=90000000,
        NONPERLOAN=1.2,
        TOTALOPERATEREVE=100,
        INTEREST_NI=76,
        TOTAL_PARENT_EQUITY=200,
        OTHER_EQUITY_TOOL=60,
    )
    enrich([r, old], [f])
    assert r["bank"]["loans"] == 1234567000000
    assert r["bank"]["ordinary_equity"] == 140
    assert r["bank"]["non_interest"] == 24
    assert r["bank_evidence"]["differences"]["npl_pct"] == {"api": 1.2, "filing": 1.1}
    assert r["NONPERLOAN"] == 1.2 and old["bank"]["npl_pct"] is None
    assert old["bank"]["nim_pct"] is None and old["bank"]["ordinary_profit"] is None
    grade = bank_grade([r, old], configure(ROOT / "config")["screen"], [])
    assert grade["status"] == "UNCALIBRATED" and grade["score"] is None
    assert grade["inputs"]["npl_pct"] == 1.1 and "conversion" not in grade["checks"]
    with pytest.raises(ValueError):
        normalize(dict(report, pillar=dict(report, published="2024-11-01")), True)


def test_bank_columns_and_upgrade(monkeypatch):
    cfg = configure(ROOT / "config")
    p = Provider(cfg["providers"])
    day = due(now())
    p.targets = {day: []}

    def get(url, **params):
        assert "NONPERLOAN" in params["columns"] and "GROSSLOANS" in params["columns"]
        raw = dict(
            SECUCODE="600036.SH",
            CURRENCY="CNY",
            REPORT_DATE=day,
            NOTICE_DATE=day,
            NON_PERFORMING_LOAN=22000000,
            NONPERLOAN=1.3,
        )
        return SimpleNamespace(json=lambda: {"result": {"data": [raw]}})

    monkeypatch.setattr(p, "get", get)
    k = "financial_ratios"
    row = p.fetch("datacenter", k, "SSE:600036", [], False)[0]
    assert row["NONPERLOAN"] == 1.3
    assert bank_upgrade(k, [row, {"period": "2022-12-31"}]) == {"2022-12-31"}


def test_only_core_batch_fallback(monkeypatch):
    p = Provider(configure(ROOT / "config")["providers"])
    k = "income_details"
    dates = window(due(now()))
    batch = [
        dict.fromkeys(FIELDS[k].split(), 1)
        | dict(
            SECUCODE=code, NOTICE_DATE=d, REPORT_DATE=d, CURRENCY="CNY", ORG_TYPE="通用"
        )
        for code in ("000333.SZ", "600690.SH")
        for d in dates
    ]
    batch[39]["RESEARCH_EXPENSE"] = None
    batch[-1]["NETPROFIT"] = None
    monkeypatch.setattr(
        p,
        "get",
        lambda *a, **kw: SimpleNamespace(
            json=lambda: {"result": {"pages": 1, "data": batch}}
        ),
    )
    p.prefetch(k, ["SZSE:000333", "SSE:600690"])
    assert p.partial == {"SSE:600690"} and p.counts["batch_fallbacks"] == 1
    assert p.batch["SZSE:000333"][-1]["RESEARCH_EXPENSE"] is None
