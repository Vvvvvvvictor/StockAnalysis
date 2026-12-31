"""Cache market-wide annual data separately from daily valuations and point-in-time replays."""

import gzip
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median, pstdev

import requests
import yaml

from vrt.operating import percentile
from vrt.store import ROOT, atomic, dump

URL = "https://datacenter.eastmoney.com/api/data/v1/get"

REPORTS = {
    "RPT_LICO_FN_CPD": "REPORTDATE,UPDATE_DATE,BOARD_NAME,WEIGHTAVG_ROE,XSMLL,YSTZ,PARENT_NETPROFIT,TOTAL_OPERATE_INCOME",
    "RPT_DMSK_FN_BALANCE": "REPORT_DATE,TOTAL_ASSETS,TOTAL_LIABILITIES",
    "RPT_DMSK_FN_CASHFLOW": "REPORT_DATE,NETCASH_OPERATE,CONSTRUCT_LONG_ASSET",
}


def fetch(root, year, report):
    path = root / f"{report}-{year}.json.gz"
    if path.exists():
        with gzip.open(path, "rt") as f:
            return json.load(f)
    cols = REPORTS[report]
    key = cols.split(",")[0]
    params = dict(
        reportName=report,
        columns="SECUCODE,NOTICE_DATE,SECURITY_TYPE_CODE," + cols,
        pageSize=350 if report == "RPT_LICO_FN_CPD" else 500,
        source="WEB",
        client="WEB",
        sortColumns="SECUCODE",
        sortTypes="1",
        filter=f'({key}=\'{year}-12-31\')(SECURITY_TYPE_CODE in ("058001001","058001008"))',
    )
    items = []
    page = 1
    while True:
        checkpoint = root / f"{report}-{year}-{page}.part"
        for attempt in range(6):
            if checkpoint.exists():
                obj = json.loads(checkpoint.read_text())
                break
            try:
                resp = requests.get(
                    URL, params={"pageNumber": page, **params}, timeout=10
                )
                resp.raise_for_status()
                obj = resp.json()
                if not obj.get("result"):
                    raise ValueError(obj.get("message"))
                break
            except (requests.RequestException, ValueError):
                print("retry", year, report, page, attempt, flush=True)
                if attempt == 5:
                    raise
                time.sleep(2**attempt)
        if not checkpoint.exists():
            atomic(checkpoint, dump(obj))
        result = obj["result"]
        items.extend(result["data"])
        time.sleep(0.35)
        if page == result["pages"]:
            break
        page += 1
    if len(items) != result["count"] or any(
        r[key][:10] != f"{year}-12-31" for r in items
    ):
        raise ValueError("incomplete annual report")
    with gzip.open(path.with_suffix(".tmp"), "wt") as f:
        json.dump(items, f)
    path.with_suffix(".tmp").replace(path)
    for n in range(1, page + 1):
        (root / f"{report}-{year}-{n}.part").unlink()
    return items


def ratio(a, b):
    if a is not None and b and b > 0:
        return a / b


def summarize(rows):
    result = {}
    for k in (
        "gross",
        "net",
        "roe",
        "growth",
        "cash_conversion",
        "capex_sales",
        "liabilities",
        "volatility",
    ):
        values = sorted(r[k] for r in rows if r[k] is not None)
        if values:
            result[k] = dict(
                n=len(values),
                missing=len(rows) - len(values),
                p10=values[int(0.1 * (len(values) - 1))],
                p50=median(values),
                p90=values[int(0.9 * (len(values) - 1))],
            )
    return result


def listing_dates(path):
    if not path.exists():
        import baostock

        from vrt.bao import results

        dates = {}
        if baostock.login().error_code != "0":
            raise ValueError("BaoStock login failed")
        try:
            for r in results(baostock.query_stock_basic()):
                if r["type"] == "1":
                    market, code = r["code"].split(".")
                    dates[code + "." + market.upper()] = [r["ipoDate"], r["outDate"]]
        finally:
            baostock.logout()
        if not dates:
            raise ValueError("No listing dates")
        atomic(path, dump(dates))
    return json.loads(path.read_text())


def listed(dates, symbol, period):
    start, end = dates.get(symbol, ("", ""))
    return bool(start and start <= period and (not end or period < end))


def peers(obs, year, companies):
    scores = {}
    for board, records in obs.items():
        group = [r for r in records if r["year"] == year]
        for r in group:
            code = r["symbol"][:6]
            if code not in companies:
                continue
            financial = companies[code][0] in ("银行", "券商")
            fields = {"roe": 3, "growth": 1, "volatility": -1}
            if not financial:
                fields.update(gross=1, net=1, cash_conversion=2, liabilities=-1)
            marks = {}
            for key, w in fields.items():
                value = r[key]
                sample = [
                    t[key]
                    for t in group
                    if t["symbol"] != r["symbol"] and t[key] is not None
                ]
                if value is None or not sample:
                    continue
                rank = percentile(value, sample)
                marks[key] = dict(
                    n=len(sample),
                    score=100 * (rank if w > 0 else 1 - rank),
                    weight=abs(w),
                )
            if marks:
                score = sum(m["score"] * m["weight"] for m in marks.values()) / sum(
                    m["weight"] for m in marks.values()
                )
                scores[code] = dict(year=year, board=board, score=score, details=marks)
    return scores


def build(folder, asof):
    end = int(asof[:4]) - 1
    root = folder / "market-annual"
    root.mkdir(exist_ok=True)
    jobs = [(year, report) for year in range(end, end - 10, -1) for report in REPORTS]

    def cache(pair):
        year, report = pair
        print(year, report, len(fetch(root, year, report)), flush=True)

    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(cache, job) for job in jobs]
        for task in futures:
            task.result()
    dates = listing_dates(folder / "listings.json")
    excluded = {"unmapped": 0, "outside": 0, "no_board": 0}
    obs = {}
    past = {}
    for year in range(end - 9, end + 1):
        data = {}
        for report in REPORTS:
            records = fetch(root, year, report)
            for r in records:
                symbol = r["SECUCODE"]
                if (
                    not symbol
                    or not symbol.endswith((".SH", ".SZ", ".BJ"))
                    or r["SECURITY_TYPE_CODE"] not in ("058001001", "058001008")
                ):
                    continue
                if (
                    not r["NOTICE_DATE"]
                    or max(r["NOTICE_DATE"], r.get("UPDATE_DATE") or "")[:10] > asof
                ):
                    continue
                row = data.setdefault(symbol, {})
                if report in row:
                    raise ValueError((year, symbol, report))
                row[report] = r
        for symbol, parts in data.items():
            if "RPT_LICO_FN_CPD" not in parts:
                continue
            if not listed(dates, symbol, f"{year}-12-31"):
                excluded["outside" if symbol in dates else "unmapped"] += 1
                continue
            r = {k: v for p in parts.values() for k, v in p.items()}
            board = r["BOARD_NAME"]
            if not board:
                excluded["no_board"] += 1
                continue
            sales, earnings = r["TOTAL_OPERATE_INCOME"], r["PARENT_NETPROFIT"]
            net = ratio(earnings, sales)
            hist = past.setdefault(symbol, {})
            if net is not None:
                hist[year] = net
            margins = [hist[y] for y in range(year - 2, year + 1) if y in hist]
            obs.setdefault(board, []).append(
                dict(
                    year=year,
                    symbol=symbol,
                    gross=ratio(r["XSMLL"], 100),
                    net=net,
                    roe=ratio(r["WEIGHTAVG_ROE"], 100),
                    growth=ratio(r["YSTZ"], 100),
                    cash_conversion=ratio(r.get("NETCASH_OPERATE"), earnings),
                    capex_sales=ratio(r.get("CONSTRUCT_LONG_ASSET"), sales),
                    liabilities=ratio(
                        r.get("TOTAL_LIABILITIES"), r.get("TOTAL_ASSETS")
                    ),
                    volatility=pstdev(margins) if len(margins) == 3 else None,
                )
            )
    return dict(
        asof=asof,
        version="annual-1",
        peers=peers(
            obs,
            end,
            yaml.safe_load((ROOT / "config/industry_valuation.yaml").read_text())[
                "companies"
            ],
        ),
        excluded=excluded,
        source=[*REPORTS, "BaoStock query_stock_basic"],
        count=sum(map(len, obs.values())),
        boards={
            k: {
                str(y): summarize([r for r in rows if r["year"] > end - y])
                for y in (3, 5, 10)
            }
            for k, rows in obs.items()
        },
    )


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    atomic(folder / "industry_financials.json", dump(build(folder, sys.argv[2])))
