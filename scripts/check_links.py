"""Check source responses for one full report and one notice per issuer."""

import json
import sys
import time
from pathlib import Path

import requests

from vrt.disclosures import title_key
from vrt.store import ROOT, atomic, configure, connect, dump, now, rows


def verify(http, item):
    url = item["url"]
    try:
        time.sleep(0.75)
        with http.get(url, stream=True, timeout=15) as response:
            response.raise_for_status()
            if url.lower().endswith(".pdf"):
                return (
                    "PDF"
                    if next(response.iter_content(32), b"").startswith(b"%PDF-")
                    else "文件头异常"
                )
            body = response.content.decode("utf-8", errors="replace")
            return (
                "HTML"
                if item["id"] in body
                and url.split("/")[-2] in body
                and "公告正文" in body
                else "网页标题待核"
            )
    except requests.RequestException as exc:
        return type(exc).__name__


def main(folder):
    cfg = configure(ROOT / "config")
    db = connect(folder / "live", cfg)
    http = requests.Session()
    path = folder / "links.json"
    status = json.loads(path.read_text()) if path.exists() else {}
    exchange_file = folder / "ex-links.json"
    exchange = json.loads(exchange_file.read_text()) if exchange_file.exists() else {}
    for s in sorted(cfg["providers"]["types"]):
        code = s.split(":")[1]
        files = sorted((folder / "notices" / code).glob("2*-1-AN*.json"))
        reports = [
            a
            for row in rows(db, s, "report_index", now())
            for a in row["events"]
            if a["kind"] == "FORMAL"
            and "摘要" not in a["title"]
            and a["url"].lower().endswith(".pdf")
        ]
        items = reports[:1] + (
            [json.loads(files[-1].read_text())[0][1]] if files else []
        )
        for item in items:
            url = item["url"]
            if status.get(url) not in ("PDF", "HTML"):
                status[url] = verify(http, item)
                print(s, item["id"], status[url], flush=True)
                atomic(path, dump(status))
        if s not in exchange:
            titles = {
                (a["notice_date"], title_key(a["title"]))
                for row in rows(db, s, "notice_index", now())
                for a in row["events"]
            }
            sample = next(
                (
                    a
                    for row in rows(db, s, "exchange_index", now())
                    for a in row["events"]
                    if (a["date"], title_key(a["title"])) in titles
                ),
                None,
            )
            if sample:
                exchange[s] = [sample["url"], verify(http, sample)]
                atomic(exchange_file, dump(exchange))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
