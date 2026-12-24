import pytest

from vrt.models import metrics
from vrt.providers import Provider
from vrt.store import ROOT, configure


def test_quarters():
    def flow(d, cfo, capex):
        return dict(
            period=d, published=d, NETCASH_OPERATE=cfo, CONSTRUCT_LONG_ASSET=capex
        )

    data = dict(
        cash_flow_statements=[
            flow("2025-03-31", 30, 6),
            flow("2025-06-30", 45, 10),
            flow("2024-06-30", 50, 15),
            flow("2024-12-31", 100, 24),
        ]
    )
    q2, q1, fy, old = metrics(data)
    assert q1["fcf_quarter"] == 24
    assert q2["fcf_quarter"] == 11
    assert q2["fcf_ttm"] == 76 + 35 - 35
    assert "fcf_quarter" not in fy and "fcf_quarter" not in old
    assert "fcf_ttm" not in q1


def test_route(monkeypatch):
    cfg = configure(ROOT / "config")
    p = Provider(cfg["providers"])
    params = {}
    record = dict(
        SECUCODE="600036.SH",
        CURRENCY="CNY",
        ORG_TYPE="银行",
        REPORT_DATE="2025-12-31",
        NOTICE_DATE="2026-03-28",
        MINORITY_EQUITY=20,
    )

    class Mock:
        def json(self):
            return {"result": {"data": [record]}}

    def get(url, **kw):
        params.update(kw)
        return Mock()

    monkeypatch.setattr(p, "get", get)

    def fetch():
        return p.fetch("datacenter", "balance_details", "SSE:600036", [{}], False)

    item = fetch()[0]
    assert item["unit"] == "元" and item["MINORITY_EQUITY"] == 20
    assert item["GOODWILL"] is None
    assert (
        params["pageSize"] == 2 and params["reportName"] == "RPT_F10_FINANCE_BBALANCE"
    )
    record["ORG_TYPE"] = "通用"
    with pytest.raises(ValueError):
        fetch()
