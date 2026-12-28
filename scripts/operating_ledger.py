"""Reconcile the private cache, historical replay and two real site builds."""

import csv
import gzip
import json
import sys
from collections import Counter
from pathlib import Path

from vrt.operating_filings import TABLES
from vrt.operating import STOCK, FLOW


def ledger(folder, before, site, out):
    out.mkdir(exist_ok=True, parents=True)
    fields = sorted(
        {k for group in TABLES.values() for k in group.values()} | set(STOCK + FLOW)
    )
    totals = Counter()
    with (
        (out / "reports.csv").open("w", newline="") as report,
        (out / "companies.csv").open("w", newline="") as issuer,
        gzip.open(out / "evidence.csv.gz", "wt", newline="") as field,
    ):
        reports, companies, evidence = [
            csv.writer(f, lineterminator="\n") for f in (report, issuer, field)
        ]
        reports.writerow("代码,期间,公告,披露日,版本,状态,候选行,URL,SHA256".split(","))
        companies.writerow(
            "代码,公司,报告期,年报,半年报,一季报,三季报,候选行,PDF勾稽补入,别名补入,回放次数,EBIT截止,参考EBITDA截止,严格覆盖,参考价值分,参考效率分".split(
                ","
            )
        )
        evidence.writerow(
            "代码,期间,公告,字段,科目,原数,倍率,金额,表,页,核对,披露日,URL,SHA256".split(
                ","
            )
        )
        for f in sorted((site / "operating").glob("*.json")):
            cur = json.loads(f.read_text())
            old = json.loads((before / "operating" / f.name).read_text())
            symbol = cur["symbol"]
            dates = {}
            cnt = Counter()
            for path in sorted((folder / symbol.split(":")[1]).glob("*/*.json")):
                doc = json.loads(path.read_text())
                assert (
                    doc["symbol"] == symbol
                    and doc["period"] == path.parent.name
                    and doc["id"] == path.stem
                )
                p = doc["period"]
                state = doc.get("excluded") or ("候选" if doc["items"] else "解析待查")
                reports.writerow(
                    [
                        symbol,
                        p,
                        doc["id"],
                        doc["published"],
                        doc["version"],
                        state,
                        len(doc["items"]),
                        doc["url"],
                        doc["sha256"],
                    ]
                )
                if doc.get("excluded"):
                    continue
                dates[doc["sha256"]] = doc["published"]
                cnt[p[5:]] += 1
                cnt["items"] += len(doc["items"])
                selected = cur["raw"].get(p, {}).get("document", {})
                items = (
                    selected["items"]
                    if selected.get("id") == doc["id"]
                    else doc["items"]
                )
                for k in fields:
                    entries = [i for i in items if i["field"] == k]
                    for item in entries or [{}]:
                        evidence.writerow(
                            [
                                symbol,
                                p,
                                doc["id"],
                                k,
                                *[
                                    item.get(j)
                                    for j in (
                                        "label",
                                        "printed",
                                        "scale",
                                        "value",
                                        "section",
                                        "page",
                                    )
                                ],
                                item.get("status", "未定位，披露待核"),
                                doc["published"],
                                doc["url"],
                                doc["sha256"],
                            ]
                        )
            events = cur["filing_history"]
            for event in events:
                assert event["period"] <= event["asof"]
                for sha in event.get("revisions", {}).values():
                    assert dates[sha] <= event["asof"]
            for r in cur["raw"].values():
                for k, v in r["sources"].items():
                    if v.startswith("PDF"):
                        cnt["supplement"] += 1
                    elif v == "TRADE_FINASSET_NOTFVTPL":
                        cnt["alias"] += 1
            b = cur["latest"].get("beta", {})
            scores = cur.get("standard_scores", {})
            companies.writerow(
                [
                    symbol,
                    cur["name"],
                    len({e.get("report_period", e["period"]) for e in events}),
                    *[
                        cnt[k]
                        for k in (
                            "12-31",
                            "06-30",
                            "03-31",
                            "09-30",
                            "items",
                            "supplement",
                            "alias",
                        )
                    ],
                    len(events),
                    cur["latest"]["period"] if b.get("ebit") is not None else None,
                    b.get("ebitda_period"),
                    cur["coverage"],
                    *[scores.get(k, {}).get("score") for k in ("价值", "效率")],
                ]
            )
            totals.update(cnt)
            totals["events"] += len(events)
            for name, x in [("前", old), ("后", cur)]:
                for key, score in x["scores"].items():
                    totals[name + key] += int(score["score"] is not None)
                for key in (
                    "ebit",
                    "ebitda",
                    "core",
                    "core_da",
                    "roic",
                    "ev",
                    "fcff",
                    "fcfe",
                    "owner",
                ):
                    totals[name + key] += int(x["latest"].get(key) is not None)
            for key, score in scores.items():
                totals["参考" + key] += int(score["score"] is not None)
            for key, status in b.get("status", {}).items():
                if b.get(key) is not None:
                    basis = "ebitda" if "ebitda" in key else key
                    totals["频率" + b.get("frequency", {}).get(basis, "季度")] += 1
    print(json.dumps(totals, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    ledger(*map(Path, sys.argv[1:]))
