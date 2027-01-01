"""Daily sync only for new disclosures and official releases. No training here."""

import gzip
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts.dynamic_fetch import segments
from scripts.industry_nbs import sync
from vrt.store import ROOT, configure, now


def latest(root, code):
    return max(root.glob(f"business-{code}-*.json.gz"), default=None)


def refresh(data):
    root = data / "dynamic"
    root.mkdir(exist_ok=True)
    pending = []
    cfg = configure(ROOT / "config")
    active = cfg["stocks"].keys() | cfg["candidates"].keys()
    with sqlite3.connect((data / "vrt.sqlite").as_uri() + "?mode=ro", uri=True) as db:
        for stock, published in db.execute(
            """select symbol,max(published) from records where dataset='income_statements'
            and substr(period,6) in ('06-30','12-31') and published<=? group by symbol""",
            (now()[:10],),
        ):
            if stock not in active:
                continue
            code = stock[-6:]
            file = latest(root, code)
            if not file or file.name[16:26] < published:
                pending.append(code)
    with ThreadPoolExecutor(2) as pool:
        job = pool.submit(sync, root, 1)
        segments(root, pending)
        job.result()


def sources(root, code):
    path = latest(root, code)
    if not path:
        return {}
    with gzip.open(path) as f:
        return {"date": path.name[16:26], "rows": json.load(f)}


if __name__ == "__main__":
    refresh(Path(sys.argv[1]).resolve())
