"""Page traversal shared by incremental updates and resumable history imports."""

import re
from datetime import date


def notices(get, url, code, event, start=1, since=""):
    page = start
    while True:
        data = get(
            url, stock_list=code, page_size=100, page_index=page, ann_type="A"
        ).json()["data"]
        batch = data["list"]
        total = int(data["total_hits"])
        if not batch and total:
            raise ValueError("公告分页为空")
        if len(batch) != min(100, max(0, total - (page - 1) * 100)):
            raise ValueError("公告分页数量异常")
        items = []
        for a in batch:
            uid = a["art_code"]
            if not any(c["stock_code"] == code for c in a["codes"]) or not re.fullmatch(
                "AN[0-9]+", uid
            ):
                raise ValueError("公告证券或编号不一致")
            day = (a["display_time"] or a["notice_date"])[:10]
            date.fromisoformat(day)
            kind, period = event(a["title"])
            items.append(
                (
                    day,
                    dict(
                        id=uid,
                        kind=kind,
                        report_period=period,
                        notice_date=a["notice_date"][:10],
                        display_time=a["display_time"],
                        title=a["title"],
                        category="、".join(c["column_name"] for c in a["columns"]),
                        source="东方财富",
                        url=f"https://data.eastmoney.com/notices/detail/{code}/{uid}.html",
                    ),
                )
            )
        done = page * 100 >= total or bool(
            since and batch and max(d for d, _ in items) < since
        )
        yield page, items, total, done
        if done:
            return
        page += 1


def version(title):
    if "更正" in title:
        return "更正"
    if re.search("修订|更新|修正|补充|修改", title):
        return "修订或补充"
    return "原披露"


def title_key(title):
    return re.sub(r"^.*?[:：]|\s", "", title)


def archive(db, s, at):
    from .providers import event
    from .store import rows

    buckets = [{}, {}]
    exchange = {}
    for row in rows(db, s, "exchange_index", at):
        for a in row["events"]:
            if re.fullmatch(
                r"https://disc\.static\.szse\.cn/disc/[A-Za-z0-9_./-]+\.pdf",
                a["url"],
                re.I,
            ):
                exchange.setdefault((a["date"], title_key(a["title"])), set()).add(
                    a["url"]
                )
    matched = {}
    for dataset in ("notice_index", "announcements", "report_index"):
        for day in rows(db, s, dataset, at):
            for a in day["events"]:
                title = a["title"]
                kind, period = event(title)
                official = dataset == "report_index"
                uid = a.get("id") or a["url"].rsplit("/", 1)[-1].split(".")[0]
                if a["url"].rsplit("/", 1)[-1].split(".")[0] != uid or not re.fullmatch(
                    r"https://(?:static\.cninfo\.com\.cn/finalpage/\d{4}-\d\d-\d\d/\d+\.(?:pdf|html?)|data\.eastmoney\.com/notices/detail/"
                    + s.split(":")[1]
                    + r"/AN\d+\.html)",
                    a["url"],
                    re.I,
                ):
                    raise ValueError("公告链接异常")
                stamp = (a.get("display_time") or a["notice_date"])[:19]
                report_type = {
                    "12-31": "年报",
                    "06-30": "半年报",
                    "03-31": "一季报",
                    "09-30": "三季报",
                }.get((period or "")[5:], "其他定期披露")
                row = dict(
                    id=uid,
                    date=stamp,
                    period=period,
                    category=a.get("category")
                    or (report_type if period else "其他公告"),
                    title=title,
                    source=a.get("source", "东方财富"),
                    url=a["url"],
                    version=version(title),
                )
                if not official:
                    if uid in buckets[0] and not a.get("category"):
                        continue
                    links = exchange.get((a["notice_date"], title_key(title)), set())
                    if len(links) == 1:
                        row["official"] = next(iter(links))
                        row["source"] = "交易所及东方财富"
                    buckets[0][uid] = row
                if official or kind in ("FORMAL", "REVISION"):
                    key = (period, title_key(title), a["notice_date"])
                    info = dict(
                        row, category=report_type + ("摘要" if "摘要" in title else "")
                    )
                    if official and key in matched:
                        other = matched.pop(key)
                        other["official"] = row["url"]
                        other["source"] = "巨潮资讯及东方财富"
                        info["extra"] = other["url"]
                        buckets[1].pop(other["id"], None)
                    if not official:
                        matched[key] = row
                    buckets[1][uid] = info
    return [
        sorted(b.values(), key=lambda a: (a["date"], a["id"]), reverse=True)
        for b in buckets
    ]
