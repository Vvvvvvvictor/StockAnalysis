"""Opt-in acceptance against independently built real sites, without data fixtures."""

import json
import os
from pathlib import Path

import pytest

from vrt.coverage import check_models, ledger
from vrt.store import ROOT, configure


def test_frozen_valuation():
    root = os.environ.get("VRT_FROZEN_SITES")
    if not root:
        pytest.skip("set VRT_FROZEN_SITES to the four replay directories")

    def read(version):
        return {
            x["company"]["symbol"]: x
            for path in (Path(root) / version / "site/stocks").glob("*/research.json")
            for x in [json.loads(path.read_text())]
        }

    fixed = read("fixed")
    site = Path(root) / "fixed/site"
    cfg = configure(ROOT / "config")
    assert set(fixed) == cfg["stocks"].keys() | cfg["candidates"].keys()
    check_models(
        site,
        configure(ROOT / "config"),
        fixed.values(),
        (site / "index.html").read_text(),
    )
    home = (site / "index.html").read_text()
    with pytest.raises(ValueError, match="homepage mismatch"):
        check_models(
            site,
            configure(ROOT / "config"),
            fixed.values(),
            home.replace(" · C", " · D"),
        )
    report = ledger(fixed.values())
    assert report["core"] == report["required"] == 1084
    counts = report["counts"]
    assert counts["默认可算"] >= 36 and counts["默认成功"] >= 37
    assert counts["成功"] >= 74 and counts["严格排名"] == 0
    for version in ("8815070", "f6d6470", "8bbda3d"):
        old = read(version)
        assert old.keys() == fixed.keys()
        for symbol, x in old.items():
            new = fixed[symbol]
            assert x["market_price"] == new["market_price"]
            assert x["financial_statements"] == new["financial_statements"]
            for m, v in x["valuation_models"].items():
                if v.get("cases"):
                    for key, case in v["cases"].items():
                        assert (
                            case["value"]
                            == new["valuation_models"][m]["cases"][key]["value"]
                        ), (version, symbol, m, key)
    repaired = 0
    for x in fixed.values():
        for h in x["valuation_history"]:
            if h.get("repair_source"):
                repaired += 1
                for field in (
                    "bear_value",
                    "base_value",
                    "bull_value",
                    "margin_of_safety",
                ):
                    assert h[field] == h["models"][h["model"]][field]
    assert repaired == 74
