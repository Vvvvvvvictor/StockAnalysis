"""Append verified, previously absent observations in a separate database."""

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from vrt.completeness import CORE
from vrt.providers import Provider, statement_fields
from vrt.store import ROOT, configure, connect, now, rows, save


def payload(folder, code, key):
    file = folder / f"{code}-{key}.json"
    return json.loads(file.read_text()) if file.exists() else {"status": "未请求"}


def append(db, s, ds, source, items, at):
    before = {r["period"]: r for r in rows(db, s, ds, now())}
    added = [r for r in items if r["period"] not in before]
    if not added:
        return 0
    dates = [r["period"] for r in added]
    if len(set(dates)) != len(dates) or any(
        not r["period"] <= r["published"] <= at[:10] for r in added
    ):
        raise ValueError("期间重复或披露日期异常")
    with db:
        save(db, s, ds, source, added, at)
        db.execute(
            "insert into attempts values(?,?,?,?,?,?,?,?)",
            (s, ds, at, source, "SUCCESS", "", None, at),
        )
    return len(added)


def repair(folder, db, cfg):
    settings = cfg["providers"]
    provider = Provider(settings)
    for s, kind in sorted(settings["types"].items()):
        code = s.split(":")[1]
        quote = rows(db, s, "daily_prices", now())[0]
        reports = payload(folder, code, "reports")
        if reports["status"] == 200 and reports["data"]["TotalPage"] <= 1:
            groups = defaultdict(list)
            for a in reports["data"]["data"]:
                day = a["publishDate"][:10]
                if (
                    a["stockCode"] == code
                    and re.fullmatch(r"AP[0-9]+", a["infoCode"])
                    and a.get("predictNextYearEps")
                    and day <= reports["at"][:10]
                ):
                    groups[day].append(
                        dict(
                            id=a["infoCode"],
                            org=a["orgName"],
                            next_eps=float(a["predictNextYearEps"]),
                            year=int(day[:4]) + 1,
                            status="PENDING_REVIEW",
                        )
                    )
            append(
                db,
                s,
                "forecast_candidates",
                "reports",
                [
                    dict(period=d, published=d, forecasts=items)
                    for d, items in groups.items()
                ],
                reports["at"],
            )
        for ds in ["historical_valuation", "dividends", *CORE]:
            raw = payload(
                folder, code, "baostock" if ds == "historical_valuation" else ds
            )
            if raw["status"] != 200:
                continue
            try:
                if raw.get("code", code) != code:
                    raise ValueError("响应缓存证券不一致")
                if ds == "historical_valuation":
                    source = "baostock"
                    items = raw["data"]
                    if (
                        not items
                        or items[0]["period"] != quote["period"]
                        or items[0]["close"] != quote["price"]
                        or quote["currency"] != "CNY"
                    ):
                        raise ValueError("跨源收盘价或交易日冲突")
                    if (
                        s in settings["listed"]
                        and settings["listed"][s] != items[0]["listed"]
                    ):
                        raise ValueError("上市日冲突")
                else:
                    source = "datacenter"
                    if not raw["data"].get("result"):
                        continue
                    data = raw["data"]["result"]["data"]
                    if not data:
                        continue
                    expected = code + (".SH" if s.startswith("SSE") else ".SZ")
                    if any(
                        a["SECUCODE"] != expected or a.get("CURRENCY", "CNY") != "CNY"
                        for a in data
                    ):
                        raise ValueError("证券身份或币种冲突")
                    if ds in CORE:
                        existing = {r["period"]: r for r in rows(db, s, ds, now())}
                        keys = statement_fields(ds, kind)
                        if ds == "balance_details":
                            # Only extend the exact same disclosure. Keep every old revision.
                            extra = "TRADE_FINASSET_NOTFVTPL"
                            provider.batch = {
                                s: [
                                    a
                                    for a in data
                                    if a.get(extra) is not None
                                    and a["REPORT_DATE"][:10] in existing
                                ]
                            }
                            if provider.batch[s]:
                                changes = []
                                for item in provider.fetch(source, ds, s, [], True):
                                    prev = existing[item["period"]]
                                    if extra in prev or prev["retrieved"] >= raw["at"]:
                                        continue
                                    if all(
                                        item.get(k) == v
                                        for k, v in prev.items()
                                        if k
                                        not in {
                                            "retrieved",
                                            "provider",
                                            "revision",
                                            "absent_fields",
                                        }
                                    ):
                                        changes.append(item)
                                    else:
                                        print(s, ds, item["period"], "原版本差异，隔离")
                                with db:
                                    save(db, s, ds, source, changes, raw["at"])
                                print(s, ds, "同版增列", len(changes), flush=True)
                        data = [
                            a
                            for a in data
                            if a["REPORT_DATE"][:10] not in existing
                            and a["REPORT_DATE"][:10] >= settings["listed"].get(s, "")
                            and any(type(a.get(k)) in (int, float) for k in keys)
                        ]
                        if not data:
                            continue
                    else:
                        if rows(db, s, ds, now()):
                            continue

                    provider.batch = {s: data}
                    items = provider.fetch(source, ds, s, [], True)
                n = append(db, s, ds, source, items, raw["at"])
                if n:
                    print(s, ds, n, flush=True)
            except (ValueError, KeyError, TypeError, IndexError) as error:
                print(s, ds, "隔离", str(error)[:100], flush=True)


if __name__ == "__main__":
    cfg = configure(ROOT / "config")
    repair(Path(sys.argv[1]), connect(Path(sys.argv[2]), cfg), cfg)
