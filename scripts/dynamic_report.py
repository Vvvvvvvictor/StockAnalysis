"""Join published filing evidence to monthly prices for diagnostics only."""

import json
import sys
from pathlib import Path

import pandas as pd

from vrt.operating_history import statement
from vrt.store import ROOT


def company(root, symbol, events):
    visible = {}
    for event in sorted(events, key=lambda e: e["asof"]):
        period = event["period"]
        path = (
            root / symbol / event["report_period"] / (event["announcement"] + ".json")
        )
        if not path.exists():
            continue
        doc = json.loads(path.read_text())
        if doc["published"] > event["asof"] or doc["sha256"] != event["revisions"].get(
            doc["period"]
        ):
            continue
        visible[doc["period"]] = statement(doc)
        if period not in visible:
            continue
        row = visible[period]
        claims = [row.get("MINORITY_EQUITY"), event.get("net")]
        bridge = None
        if None not in claims:
            bridge = (
                claims[0]
                - claims[1]
                + sum(
                    row[k] for k in ("PREFERRED_SHARES", "PERPETUAL_BOND") if k in row
                )
            )
        yield {
            **{
                k: event.get(k)
                for k in (
                    "asof",
                    "period",
                    "core",
                    "core_da",
                    "core_da_period",
                    "nopat",
                    "roic",
                    "nwc",
                    "conversion",
                    "fcf",
                )
            },
            "bridge": bridge,
            "capex_ytd": row.get("CONSTRUCT_LONG_ASSET"),
        }


def export(data, site, out):
    monthly = pd.read_csv(
        data / "dynamic/panel.csv.gz", usecols=["SECUCODE", "day", "TOTAL_MARKET_CAP"]
    )
    monthly["code"] = monthly.SECUCODE.str[:6]
    segments = []
    counts = []
    panels = []
    for path in sorted((site / "operating").glob("*.json")):
        code = path.stem[-6:]
        op = json.loads(path.read_text())
        x = json.loads((site / "stocks" / path.stem / "research.json").read_text())
        d = x["sotp"]
        segments.append(
            [
                code,
                x["company"]["name"],
                d["period"],
                d["path"],
                len(d["parts"]),
                sum(p["mapped"] for p in d["parts"]),
                sum(p["growth"] is not None for p in d["parts"]),
                d["gap"],
                d["intrinsic"],
                *d["values"],
                d["reason"],
            ]
        )
        if op["bank"]:
            continue
        rows = pd.DataFrame(company(data / "operating", code, op["filing_history"]))
        prices = monthly[monthly.code == code].sort_values("day").copy()
        prices["stamp"] = pd.to_datetime(prices.day)
        rows["stamp"] = pd.to_datetime(rows["asof"])
        f = pd.merge_asof(
            prices,
            rows,
            on="stamp",
            allow_exact_matches=False,
            tolerance=pd.Timedelta(days=215),
        )
        f["ev"] = f.TOTAL_MARKET_CAP + f.bridge
        f["ev_ebit"] = f.ev / f.core.where(f.core > 0)
        f["ev_ebitda"] = f.ev / f.core_da.where(
            (f.core_da > 0) & (f.core_da_period == f.period)
        )
        panels.append(f)
        counts.append(
            {
                "code": code,
                "months": len(f),
                **f[
                    [
                        "ev_ebit",
                        "ev_ebitda",
                        "nopat",
                        "roic",
                        "nwc",
                        "conversion",
                        "capex_ytd",
                    ]
                ]
                .count()
                .to_dict(),
            }
        )
    pd.concat(panels).to_csv(data / "dynamic/operating.csv.gz", index=False)
    coverage = pd.DataFrame(counts)
    coverage.to_csv(out / "monthly.csv", index=False)
    pd.DataFrame(
        segments,
        columns=[
            "代码",
            "公司",
            "期间",
            "路径",
            "业务行",
            "专项映射",
            "有同比",
            "营收差额率",
            "基本面",
            "悲观",
            "市场参考",
            "乐观",
            "原因",
        ],
    ).to_csv(out / "segments.csv", index=False)
    print(coverage.sum(numeric_only=True))


if __name__ == "__main__":
    export(Path(sys.argv[1]), Path(sys.argv[2]), ROOT / "docs/dynamic")
