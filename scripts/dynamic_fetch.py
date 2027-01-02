"""Offline historical panels and incremental F10 business breakdowns."""

import gzip
import json
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import requests
import yaml

from vrt.store import ROOT

MONTH = "SECUCODE,TRADE_DATE,BOARD_CODE,BOARD_NAME,PE_TTM,PB_MRQ,PS_TTM,TOTAL_MARKET_CAP,CLOSE_PRICE,TOTAL_SHARES"
QUARTER = "SECUCODE,REPORTDATE,NOTICE_DATE,UPDATE_DATE,BOARD_NAME,WEIGHTAVG_ROE,XSMLL,YSTZ,PARENT_NETPROFIT,TOTAL_OPERATE_INCOME,MGJYXJJE,BASIC_EPS"


def cached(path, load):
    if path.exists():
        return
    for attempt in range(3):
        try:
            rows = load()
            if not rows:
                raise ValueError("empty")
            with gzip.open(path.with_suffix(".tmp"), "wt") as f:
                json.dump(rows, f, ensure_ascii=False)
            path.with_suffix(".tmp").replace(path)
            return
        except (requests.RequestException, ValueError) as e:
            print(path.name, str(e)[:130], flush=True)
            if "返回数据为空" in str(e):
                return
            time.sleep(2**attempt)


def panel(root, dates, monthly):
    http = requests.Session()
    host = "datacenter-web" if monthly else "datacenter"
    report = "RPT_VALUEANALYSIS_DET" if monthly else "RPT_LICO_FN_CPD"
    key = "TRADE_DATE" if monthly else "REPORTDATE"

    def get(day):
        data = []
        for page in range(1, 60):
            time.sleep(0.26)
            resp = http.get(
                "https://datacenter.eastmoney.com/api/data/v1/get",
                params=dict(
                    reportName=report,
                    columns=MONTH if monthly else QUARTER,
                    filter=f"({key}='{day}')"
                    + (
                        ""
                        if monthly
                        else '(SECURITY_TYPE_CODE in ("058001001","058001008"))'
                    ),
                    **(
                        {} if monthly else {"sortColumns": "SECUCODE", "sortTypes": "1"}
                    ),
                    source="WEB",
                    client="WEB",
                    pageSize=6000 if monthly else 500,
                    pageNumber=page,
                ),
                timeout=8,
            )
            resp.raise_for_status()
            obj = resp.json()
            if not obj.get("result"):
                raise ValueError(obj.get("message"))
            result = obj["result"]
            data.extend(result["data"])
            if page == result["pages"]:
                if (
                    len({r["SECUCODE"] for r in data if r[key][:10] == day})
                    != result["count"]
                ):
                    raise ValueError("invalid panel")
                return data

    for day in sorted(dates, reverse=True):
        cached(root / f"{host}-{day}.json.gz", lambda day=day: get(day))


def segments(root, companies):
    http = requests.Session()
    for code in companies:

        def get(code=code):
            time.sleep(0.5)
            s = ("SH" if code.startswith("6") else "SZ") + code
            resp = http.get(
                "https://emweb.securities.eastmoney.com/PC_HSF10/BusinessAnalysis/PageAjax",
                params={"code": s},
                timeout=20,
            )
            resp.raise_for_status()
            return [
                r
                for r in resp.json().get("zygcfx", [])
                if r["SECURITY_CODE"] == code
                and r["REPORT_DATE"][5:10] in ("06-30", "12-31")
            ]

        cached(root / f"business-{code}-{date.today()}.json.gz", get)


def us_annual(root, end):
    folder = root / "us"
    folder.mkdir(exist_ok=True)
    for year in range(2006, end.year - 1):
        path = folder / f"pedata{year%100:02d}.xls"
        if path.exists():
            continue
        time.sleep(.5)
        response = requests.get(
            "https://pages.stern.nyu.edu/~adamodar/pc/archives/" + path.name, timeout=25
        )
        if response.status_code == 404:
            continue
        response.raise_for_status()
        if not response.content.startswith(bytes.fromhex("d0cf11e0")):
            raise ValueError(path.name)
        path.write_bytes(response.content)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    root.mkdir(exist_ok=True, parents=True)
    cfg = yaml.safe_load((ROOT / "config/industry_valuation.yaml").read_text())
    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(segments, root, cfg["companies"])]
        if len(sys.argv) > 2:
            db = sqlite3.connect(sys.argv[2])
            days = [
                d
                for (d,) in db.execute(
                    "select max(day) from boards where day>='2017-01-01' group by substr(day,1,7) order by 1 desc"
                )
            ]
            # Only request complete reporting seasons. Exclude the ongoing month.
            end = date.today()
            days = [d for d in days if d[:7] < end.isoformat()[:7]]
            quarters = [
                f"{y}-{q}"
                for y in range(end.year, 2015, -1)
                for q in ("12-31", "09-30", "06-30", "03-31")
                if date(
                    y + int(q == "12-31"),
                    {"03-31": 5, "06-30": 9, "09-30": 11, "12-31": 5}[q],
                    1,
                )
                <= end
            ]
            jobs.append(pool.submit(us_annual, root, end))
            quarters.extend(f"{y}-12-31" for y in range(2006,2016))
            panel(root, days, True)
            panel(root, quarters, False)
        for job in jobs:
            job.result()
