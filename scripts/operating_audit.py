"""Reproduce OP1 coverage and historical panels from an isolated site build."""

import csv
import gzip
import json
import sys
from pathlib import Path

from vrt.operating import FLOW, STOCK


def write(site, folder):
    folder.mkdir(parents=True, exist_ok=True)
    metrics = [
        "ebit",
        "ebitda",
        "core",
        "core_da",
        "nopat",
        "fcf",
        "fcff",
        "roic",
        "ccc",
        "nwc_ratio",
    ]
    scores = ["old", "quality", "price", "total", "grade", "coverage"]
    fields = FLOW + STOCK
    totals = {k: [0] * 4 for k in fields}
    with (
        (folder / "companies.csv").open("w", encoding="utf-8-sig", newline="") as f,
        gzip.open(
            folder / "history.csv.gz", "wt", encoding="utf-8-sig", newline=""
        ) as h,
    ):
        companies = csv.writer(f, lineterminator="\n")
        panel = csv.writer(h)
        companies.writerow(
            [
                "股票",
                "公司",
                "报告期",
                "期间",
                *metrics,
                *scores,
                "风险",
                "评分缺口",
                "原始期数",
                *fields,
            ]
        )
        panel.writerow(
            ["股票", "报告期", "期间", *metrics, "普通股ROE", "净息差百分点", "状态"]
        )
        for path in sorted((site / "operating").glob("*.json")):
            d = json.loads(path.read_text())
            t = d["latest"]
            counts = []
            for k in fields:
                count = [0] * 4
                for raw in d["raw"].values():
                    pos = (
                        0
                        if k not in raw["fields"]
                        else 1
                        if k in raw["absent"]
                        else 2
                        if raw[k] is None
                        else 3
                    )
                    count[pos] += 1
                    totals[k][pos] += 1
                counts.append(count[3] if d["raw"] else None)
            companies.writerow(
                [
                    d["symbol"],
                    d["name"],
                    t.get("period"),
                    t.get("kind"),
                    *[t.get(k) for k in metrics],
                    *[d[k] for k in scores],
                    "、".join(d["risks"]),
                    " ".join(d["missing"]),
                    len(d["raw"]) or None,
                    *counts,
                ]
            )
            for row in d["rows"]:
                panel.writerow(
                    [
                        d["symbol"],
                        row["period"],
                        row["kind"],
                        *[row.get(k) for k in metrics],
                        row.get("ordinary_roe"),
                        row.get("nim_pct"),
                        json.dumps(row.get("status", {})),
                    ]
                )
    with (folder / "fields.csv").open("w", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["字段", "未采集", "响应未列", "返回空值", "有值", "覆盖率"])
        for key, counts in totals.items():
            out.writerow(
                [
                    key,
                    *counts,
                    format(counts[3] / sum(counts), ".2%") if sum(counts) else None,
                ]
            )


if __name__ == "__main__":
    write(Path(sys.argv[1]), Path(sys.argv[2]))
