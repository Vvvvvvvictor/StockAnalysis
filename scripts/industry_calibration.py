"""Incremental industry series. Never use a watchlist as the market universe."""

import sqlite3
import sys
import time
from datetime import date
from pathlib import Path
from statistics import median

import requests
import yaml

from vrt.store import ROOT, atomic, dump

URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
REPORT = "RPT_VALUEINDUSTRY_DET"


def sync(db, end):
    db.execute("""create table if not exists boards(
        day text, code text, name text, pe real, pb real, members int, losses int,
        collected text, primary key(day,code,collected))""")
    start = db.execute("select max(day) from boards").fetchone()[0] or "2016-12-31"
    if start >= end:
        return
    http = requests.Session()
    page = 1
    with db:
        while True:
            params = dict(
                reportName=REPORT,
                columns="BOARD_NAME,BOARD_CODE,TRADE_DATE,PE_TTM,PB_MRQ,NUM,LOSS_COUNT",
                pageSize=5000,
                pageNumber=page,
                source="WEB",
                client="WEB",
                sortColumns="TRADE_DATE,BOARD_CODE",
                sortTypes="1,1",
                filter=f"(TRADE_DATE>'{start}')(TRADE_DATE<='{end}')",
            )
            for attempt in range(3):
                try:
                    r = http.get(URL, params=params, timeout=35)
                    r.raise_for_status()
                    obj = r.json()
                    if not obj.get("result"):
                        raise ValueError(obj.get("message"))
                    break
                except (requests.RequestException, ValueError):
                    if attempt == 2:
                        raise
                    time.sleep(2**attempt)
            result = obj["result"]
            rows = [
                (
                    a["TRADE_DATE"][:10],
                    a["BOARD_CODE"],
                    a["BOARD_NAME"],
                    a["PE_TTM"],
                    a["PB_MRQ"],
                    a["NUM"],
                    a["LOSS_COUNT"],
                    date.today().isoformat(),
                )
                for a in result["data"]
            ]
            if not all(start < v[0] <= end for v in rows):
                raise ValueError("date filter ignored")
            db.executemany("insert into boards values(?,?,?,?,?,?,?,?)", rows)
            print(page, result["pages"], rows[-1][0], flush=True)
            if page >= result["pages"]:
                break
            page += 1
            time.sleep(0.45)


def summary(series, day, years):
    start = f"{int(day[:4]) - years}{day[4:]}"
    rows = [(d, v) for d, v in series if start < d <= day]
    values = sorted(v for _, v in rows if v is not None and v > 0)
    if not values:
        return None
    current = rows[-1][1]
    return dict(
        n=len(values),
        excluded=len(rows) - len(values),
        start=rows[0][0],
        end=rows[-1][0],
        p10=values[int(0.1 * (len(values) - 1))],
        p50=median(values),
        p90=values[int(0.9 * (len(values) - 1))],
        current=current,
        rank=sum(v <= current for v in values) / len(values)
        if current and current > 0
        else None,
    )


def report(db, day):
    policy = yaml.safe_load((ROOT / "config/industry_valuation.yaml").read_text())
    market = {}
    for d, name, pe, pb, n, loss in db.execute(
        "select day,name,pe,pb,members,losses from boards where day<=? order by day",
        (day,),
    ):
        market.setdefault(name, []).append((d, pe, pb, n, loss))
    boards = {}
    for name, rows in market.items():
        boards[name] = dict(
            board=name,
            members=rows[-1][3],
            losses=rows[-1][4],
            windows={
                metric: {
                    str(y): summary([(r[0], r[i]) for r in rows], day, y)
                    for y in (3, 5, 10)
                }
                for i, metric in [(1, "PE"), (2, "PB")]
            },
        )
    return dict(
        source=REPORT,
        version="em-1",
        asof=day,
        count=sum(map(len, market.values())),
        boards=boards,
        industries={k: boards[v] for k, v in policy["boards"].items() if v in boards},
    )


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    day = date.fromisoformat(sys.argv[2]).isoformat()
    with sqlite3.connect(folder / "industry.sqlite") as db:
        sync(db, day)
        atomic(folder / "industry_stats.json", dump(report(db, day)))
