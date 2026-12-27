"""Read-only official exchange directory comparison. Never replace a filing automatically."""

import json
import sys
import time
from pathlib import Path

import requests

from vrt.store import ROOT, atomic, configure, connect, dump, now, rows, save


def collect(folder):
    cfg = configure(ROOT / "config")
    with requests.Session() as http:
        for symbol in sorted(cfg["providers"]["types"]):
            code = symbol.split(":")[1]
            sh = symbol.startswith("SSE")
            base = (
                "https://www.sse.com.cn/disclosure/listedinfo/announcement/"
                if sh
                else "https://www.szse.cn/disclosure/listed/notice/index.html"
            )
            target = folder / f"{code}-exchange.json"
            item = dict(at=now(), source=base)
            try:
                time.sleep(1)
                if sh:
                    r = http.get(
                        "https://query.sse.com.cn/security/stock/queryCompanyBulletinNew.do",
                        params={
                            "SECURITY_CODE": code,
                            "isPagination": "true",
                            "pageHelp.pageNo": 1,
                            "pageHelp.pageSize": 100,
                            "START_DATE": "2026-09-30",
                            "END_DATE": now()[:10],
                        },
                        headers={"Referer": base},
                        timeout=15,
                    )
                else:
                    r = http.post(
                        "https://www.szse.cn/api/disc/announcement/annList",
                        json=dict(
                            seDate=["2026-09-30", now()[:10]],
                            stock=[code],
                            channelCode=["listedNotice_disc"],
                            pageSize=100,
                            pageNum=1,
                        ),
                        headers={"Referer": base},
                        timeout=15,
                    )
                item.update(status=r.status_code)
                item.update(data=r.json())
            except (requests.RequestException, ValueError) as exc:
                item.update(error=type(exc).__name__)
            atomic(target, dump(item))
            print(code, item.get("status"), item.get("error"), flush=True)


def import_links(folder, target):
    cfg = configure(ROOT / "config")
    db = connect(target, cfg)
    for symbol in cfg["providers"]["types"]:
        code = symbol.split(":")[1]
        sh = symbol.startswith("SSE")
        doc = json.loads((folder / f"{code}-exchange.json").read_text())
        if doc.get("status") != 200 or "data" not in doc:
            continue
        raw = doc["data"]
        groups = {
            r["period"]: {a["url"]: a for a in r["events"]}
            for r in rows(db, symbol, "exchange_index", now())
        }
        for batch in raw["result"] if sh else [raw["data"]]:
            for a in batch:
                if sh:
                    if a["SECURITY_CODE"] != code:
                        continue
                    day = a["SSEDATE"]
                    title = a["TITLE"]
                    url = "https://www.sse.com.cn" + a["URL"]
                else:
                    if code not in a["secCode"]:
                        continue
                    day = a["publishTime"][:10]
                    title = a["title"]
                    url = "https://disc.static.szse.cn" + a["attachPath"]
                if day <= doc["at"][:10] and url.lower().endswith(".pdf"):
                    groups.setdefault(day, {})[url] = dict(
                        date=day, title=title, url=url
                    )
        with db:
            save(
                db,
                symbol,
                "exchange_index",
                "exchange",
                [
                    dict(period=d, published=d, events=list(v.values()))
                    for d, v in groups.items()
                ],
                now(),
            )


if __name__ == "__main__":
    if len(sys.argv) == 2:
        collect(Path(sys.argv[1]))
    else:
        import_links(Path(sys.argv[1]), Path(sys.argv[2]))
