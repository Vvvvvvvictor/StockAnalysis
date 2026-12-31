"""Incremental CNInfo full reports. Use a private directory next to vrt.sqlite."""

import argparse
import json
import sqlite3
import subprocess
import time
from pathlib import Path

import requests

from vrt.completeness import window
from vrt.disclosures import archive
from vrt.operating_filings import parse
from vrt.operating_history import update_history
from vrt.store import ROOT, atomic, configure, dump, now, rows, save


def collect(db, folder, symbol, http, since, cache=None, kind=None, events=()):
    code = symbol.split(":")[1]
    reports = archive(db, symbol, now())[1]
    if not since:
        latest = max(
            (a["period"] for a in reports if a["period"] and a["period"] <= now()[:10]),
            default=None,
        )
        if not latest:
            return 0
        since = window(latest)[-1]
    existing = {a["period"]: a for a in rows(db, symbol, "operating_filings", now())}
    changes = {}
    count = 0
    for doc in reports:
        period = doc["period"]
        if not (
            period
            and period >= since
            and doc["url"].startswith("https://static.cninfo.com.cn/")
            and doc["url"].lower().endswith(".pdf")
            and "报告" in doc["title"]
            and not any(
                t in doc["title"]
                for t in (
                    "摘要",
                    "英文",
                    "公告",
                    "意见",
                    "说明",
                    "外文",
                    "正文",
                    "已取消",
                )
            )
        ):
            continue
        path = folder / code / period / (doc["id"] + ".json")
        known = existing.get(period, {}).get("reports", {})
        if path.exists():
            cached = json.loads(path.read_text())
            if (cached["symbol"], cached["period"], cached["id"]) != (
                symbol,
                period,
                doc["id"],
            ):
                raise ValueError(path)
            local = cache / (doc["id"] + ".pdf") if cache else None
            if local and local.exists():
                parsed = parse(doc, local.read_bytes())
                if parsed["sha256"] != cached["sha256"]:
                    raise ValueError(f"PDF revision mismatch: {path}")
                seen = {a["field"] for a in cached["items"] if a["paired"]}
                extra = [
                    a
                    for a in parsed["items"]
                    if (
                        a["paired"]
                        or a["field"]
                        in {
                            "FIN_INTEREST_COST",
                            "FIN_FEE_COST",
                            "FX_RESULT",
                            "OTHER_FIN_RESULT",
                            "SPECIAL_GRANTS",
                            "VAT_CREDIT",
                        }
                    )
                    and a not in cached["items"]
                    and a["field"] not in seen
                    and a["field"]
                    in {
                        "FIN_INTEREST_COST",
                        "FIN_FEE_COST",
                        "COMBINED_DA",
                        "SUPPLEMENT_DA",
                        "LONG_ASSET_DA",
                        "OTHER_NONCURRENT_ASSET",
                        "NONCURRENT_DEPOSITS",
                        "MATURING_PRODUCTS",
                        "CURRENT_PRODUCTS",
                        "OTHER_CURRENT_ASSET",
                        "NONCURRENT_ASSET_1YEAR",
                        "MONETARYFUNDS",
                        "TOTAL_ASSETS",
                        "TRADE_DISPOSAL",
                        "TRADE_FAIR_VALUE",
                        "FX_RESULT",
                        "OTHER_FIN_RESULT",
                        "SPECIAL_GRANTS",
                        "VAT_CREDIT",
                    }
                ]
                if extra:
                    cached["items"].extend(extra)
                    atomic(path, dump(cached))
            previous = known.get(doc["id"])
            if previous and previous["sha256"] == cached["sha256"]:
                if (
                    len(previous["items"]) < len(cached["items"])
                    and cached["items"][: len(previous["items"])] == previous["items"]
                ):
                    changes.setdefault(period, dict(known))[doc["id"]] = cached
            else:
                group = changes.setdefault(period, dict(known))
                if previous:
                    if previous["retrieved"] >= cached["retrieved"]:
                        raise ValueError(f"conflicting cached revision: {path}")
                    group[previous["id"] + "-" + previous["sha256"]] = previous
                group[doc["id"]] = cached
            continue
        if doc["id"] in known:
            atomic(path, dump(known[doc["id"]]))
            continue
        try:
            local = cache / (doc["id"] + ".pdf") if cache else None
            if local and local.exists():
                blob = local.read_bytes()
            else:
                time.sleep(0.5)
                response = http.get(
                    doc["url"],
                    timeout=20,
                    headers={
                        "User-Agent": "StockAnalysis/1.0",
                        "Referer": "https://www.cninfo.com.cn/",
                    },
                )
                response.raise_for_status()
                blob = response.content
            record = parse(doc, blob)
            record.update(
                symbol=symbol, period=period, retrieved=now(), title=doc["title"]
            )
            atomic(path, dump(record))
            changes.setdefault(period, dict(known))[doc["id"]] = record
            count += 1
        except (
            requests.RequestException,
            ValueError,
            subprocess.SubprocessError,
        ) as exc:
            print(symbol, doc["id"], type(exc).__name__, flush=True)
    if changes:
        with db:
            save(
                db,
                symbol,
                "operating_filings",
                "cninfo",
                [
                    dict(
                        period=p,
                        published=max(d["published"] for d in group.values()),
                        reports=group,
                    )
                    for p, group in changes.items()
                ],
                now(),
            )
    if kind and (changes or existing):
        update_history(
            folder,
            symbol,
            kind,
            {p: a["reports"] for p, a in existing.items()} | changes,
            events,
            rows(db, symbol, "income_details", now()),
        )
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("--since", default=None)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--symbol", action="append")
    args = parser.parse_args()
    db = sqlite3.connect(f"file:{args.data}/vrt.sqlite?mode=rw", uri=True)
    db.row_factory = sqlite3.Row
    cfg = configure(ROOT / "config")
    symbols = cfg["providers"]["types"]
    with requests.Session() as http:
        for s in args.symbol or symbols:
            if s not in symbols:
                raise ValueError(s)
            print(
                s,
                collect(
                    db,
                    args.data / "operating",
                    s,
                    http,
                    args.since,
                    args.cache,
                    symbols[s],
                    cfg["reviewed_adjustments"],
                ),
                flush=True,
            )


if __name__ == "__main__":
    main()
