"""Retrieve macro and same-industry data used to check parameter coverage."""

import json
import sys
import time
from pathlib import Path

import requests

from vrt.store import ROOT, atomic, configure, dump, now


def query(folder, site):
    cfg = configure(ROOT / "config")["providers"]
    http = requests.Session()
    targets = {
        "macro": dict(
            reportName=cfg["reports"]["macro_data"],
            columns="ALL",
            sortColumns="SOLAR_DATE",
            sortTypes=-1,
            pageSize=1,
        )
    }
    for s in cfg["types"]:
        x = json.loads(
            (site / "stocks" / s.replace(":", "-") / "research.json").read_text()
        )
        item = x["financial_statements"]["income_statements"][0]
        industry = str(item["INDUSTRY_CODE"])
        if not industry.isdigit():
            continue
        day = item["period"]
        targets[industry] = dict(
            reportName=cfg["reports"]["income_statements"],
            columns="SECURITY_CODE,NOTICE_DATE,REPORT_DATE,INDUSTRY_CODE,TOI_RATIO,PARENT_NETPROFIT_RATIO",
            pageSize=500,
            sortColumns="SECURITY_CODE",
            sortTypes=-1,
            filter=f"""(INDUSTRY_CODE="{industry}")(REPORT_DATE='{day}')""",
        )
    for key, params in targets.items():
        path = folder / f"context-{key}.json"
        if path.exists() and json.loads(path.read_text())["status"] == 200:
            continue
        time.sleep(0.8)
        doc = dict(at=now(), params=params)
        try:
            r = http.get(cfg["providers"]["datacenter"], params=params, timeout=12)
            r.raise_for_status()
            doc.update(status=r.status_code, data=r.json())
        except (requests.RequestException, ValueError) as e:
            doc.update(status=type(e).__name__)
        atomic(path, dump(doc))
        print(key, doc["status"], flush=True)


if __name__ == "__main__":
    query(*map(Path, sys.argv[1:]))
