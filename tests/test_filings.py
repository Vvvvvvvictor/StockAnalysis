from copy import deepcopy

import pytest

from vrt.filings import assess, bridge, normalize
from vrt.models import calculate, reverse
from vrt.providers import Provider, freshness
from vrt.store import ROOT, configure, connect, digest, now, rows


def test_annual_bridge():
    c = dict(
        pretax=100,
        tax=25,
        cfo=150,
        capex=40,
        interest_expense=8,
        interest_income=4,
        cfo_interest_received=4,
        investment_income=4,
        minority=5,
        payable_dividends=2,
    )
    for prefix in ["", "opening_"]:
        for k, v in dict(
            equity=400,
            debt=200,
            cash=60,
            debt_investments=10,
            long_equity=10,
            other_equity=10,
            other_financial=10,
        ).items():
            c[prefix + k] = v
    b = bridge({"consolidated": c}, 0.1)
    assert b["fcff"] == 105
    assert b["net_debt"] == 140 and b["non_operating"] == 40
    assert b["roic"] == pytest.approx(0.15)
    assert b["roic_spread"] == pytest.approx(0.05)
    p = dict(b, shares=10, growth=0, g=0)
    expected = (1050 - 140 + 40 - 5 - 2) / 10
    assert calculate("fcff", p)["value"] == pytest.approx(expected)
    assert reverse("fcff", p, expected) == pytest.approx(0)
    del c["minority"]
    with pytest.raises(KeyError):
        bridge({"consolidated": c}, 0.1)


def test_scale_and_revision(tmp_path):
    cfg = configure(ROOT / "config")
    p = Provider(cfg["providers"])
    db = connect(tmp_path, cfg)
    s = "SSE:600036"
    assert p.update(db, s, "annual_filings") == "SUCCESS"
    old = rows(db, s, "annual_filings", now())[0]
    assert old["parent"]["cash"] == 634300000000
    assert old["consolidated"]["cash"] == 709822000000
    assert not rows(db, s, "annual_filings", "2026-03-27")
    cfg["filings"][s][0]["parent"]["cash"][1] = None
    assert p.update(db, s, "annual_filings") == "INVALID"
    assert rows(db, s, "annual_filings", now())[0] == old
    assert (
        freshness("annual_filings", old, "2027-06-01", cfg["data_quality"]) == "STALE"
    )


def test_approval_and_crosscheck():
    cfg = configure(ROOT / "config")
    s = "SSE:600900"
    f = normalize(cfg["filings"][s][0])
    f["revision"] = digest(f)
    assert f["revision"] == cfg["valuation_models"]["fcff_filings"][s]
    health = {k: {"status": "FRESH"} for k in cfg["providers"]["datasets"]}
    r = dict(
        period=f["period"],
        published="2026-10-31",
        TOTAL_ASSETS=559208340046.84,
        TOTAL_EQUITY=233360661317.65,
        PARENTNETPROFIT=34502809176.39,
        net_profit=34949270887.55,
        NETCASH_OPERATE=60562925570.41,
        CONSTRUCT_LONG_ASSET=18488466859.29,
        TOTAL_PROFIT=41739840157.92,
        INCOME_TAX=6790569270.37,
    )

    def run():
        return assess(
            dict(annual_filings=[deepcopy(f)]), [r], health, cfg["valuation_models"], s
        )[0]

    assert "bridge" in run()
    assert r["published"] == "2026-04-30"
    health["annual_filings"]["status"] = "FAILED"
    assert "bridge" not in run()
    health["annual_filings"]["status"] = "FRESH"
    r["TOTAL_ASSETS"] += 1
    assert run()["reconciliation"]["conflicts"] == ["TOTAL_ASSETS"]
    assert "bridge" not in run()
    r["TOTAL_ASSETS"] -= 1
    f["revision"] = "revised"
    assert "bridge" not in run()
