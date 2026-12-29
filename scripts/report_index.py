"""Index official disclosure links independently of reviewed financial extracts."""

import re
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import requests

from vrt.providers import event
from vrt.store import CN, ROOT, configure, connect, now, rows, save

HOST = "https://www.cninfo.com.cn/new/"
CATEGORIES = (
    "category_ndbg_szsh;category_bndbg_szsh;category_yjdbg_szsh;category_sjdbg_szsh;"
)


def document(a, code, org):
    path = a["adjunctUrl"] or ""
    if (
        a["secCode"] != code
        or a["orgId"] != org
        or not re.fullmatch(r"finalpage/\d{4}-\d\d-\d\d/\d+\.(?:pdf|html?)", path, re.I)
        or path.split("/")[-1].split(".")[0] != str(a["announcementId"])
    ):
        raise ValueError(f"证券身份或文档编号不一致 {path}")
    day = datetime.fromtimestamp(a["announcementTime"] / 1000, CN).date().isoformat()
    title = a["announcementTitle"]
    kind, period = event(title)
    return dict(
        id=str(a["announcementId"]),
        title=title,
        kind=kind,
        report_period=period,
        notice_date=day,
        url="https://static.cninfo.com.cn/" + path,
        source="巨潮资讯",
    )


def index(db, s, org, http, deadline=None):
    code = s.split(":")[1]
    at = now()
    old = rows(db, s, "report_index", at)
    groups = defaultdict(dict)
    for row in old:
        groups[row["period"]].update({e["id"]: e for e in row["events"]})
    start = old[0]["period"] if old and old[0].get("indexed") else "1990-01-01"
    state = rows(db, s, "report_cursor", at)
    cursor = state[0] if state and state[0].get("page") else {}
    page = cursor.get("page", 1)
    end = cursor.get("end", at[:10])
    start = cursor.get("start", start)
    seen = set(cursor.get("seen", []))
    while True:
        if deadline is not None and time.monotonic() >= deadline:
            return False
        time.sleep(0.8)
        r = http.post(
            HOST + "hisAnnouncement/query",
            data=dict(
                stock=f"{code},{org}",
                column="sse" if s.startswith("SSE") else "szse",
                pageNum=page,
                pageSize=30,
                tabName="fulltext",
                category=CATEGORIES,
                seDate=start + "~" + end,
                sortName="",
                sortType="",
                isHLtitle="true",
                plate="",
                searchkey="",
                secid="",
                trade="",
            ),
            timeout=15,
        )
        r.raise_for_status()
        payload = r.json()
        batch = payload["announcements"] or []
        if not batch and not payload["totalAnnouncement"] and old:
            return True
        if not batch:
            raise ValueError("空页")
        changed = set()
        for a in batch:
            item = document(a, code, org)
            day = item["notice_date"]
            if not start <= day <= end:
                raise ValueError("披露时间超出请求范围")
            groups[day][item["id"]] = item
            seen.add(item["id"])
            changed.add(day)
        done = page * 30 >= payload["totalAnnouncement"]
        if done and len(seen) != payload["totalAnnouncement"]:
            raise ValueError("分页数量不一致")
        if done:
            changed.add(max(groups))
        with db:
            save(
                db,
                s,
                "report_cursor",
                "cninfo",
                [
                    dict(
                        period="1990-01-01",
                        published=at[:10],
                        start=start,
                        end=end,
                        page=0 if done else page + 1,
                        seen=[] if done else sorted(seen),
                    )
                ],
                now(),
            )
            save(
                db,
                s,
                "report_index",
                "cninfo",
                [
                    dict(
                        period=d,
                        published=d,
                        events=list(groups[d].values()),
                        indexed=done and d == max(groups),
                    )
                    for d in changed
                ],
                now(),
            )
        if done:
            return True
        page += 1


def main():
    deadline = time.monotonic() + int(sys.argv[2]) if len(sys.argv) > 2 else None
    cfg = configure(ROOT / "config")
    db = connect(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data", cfg)
    with requests.Session() as http:
        http.headers.update(
            {"User-Agent": "StockAnalysis/1.0", "Referer": "https://www.cninfo.com.cn/"}
        )
        r = http.get(HOST + "data/szse_stock.json", timeout=20)
        r.raise_for_status()
        orgs = {
            a["code"]: a["orgId"]
            for a in r.json()["stockList"]
            if a["category"] == "A股"
        }
        for s in sorted(cfg["candidates"].keys() | cfg["stocks"].keys()):
            existing = rows(db, s, "report_index", now())
            if (
                existing
                and existing[0].get("indexed")
                and existing[0]["retrieved"][:10] == now()[:10]
            ):
                continue
            try:
                if not index(db, s, orgs[s.split(":")[1]], http, deadline):
                    print("财报索引达到时间预算，下次从已提交页续抓", flush=True)
                    break
                print(s, "已核对目录", flush=True)
            except (requests.RequestException, KeyError, ValueError, TypeError) as e:
                print(s, "目录抓取不完整", str(e)[:140], flush=True)


if __name__ == "__main__":
    main()
