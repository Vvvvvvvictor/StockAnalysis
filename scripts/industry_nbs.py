"""Incremental official industrial releases. Preserve dated source pages in the private cache."""

import gzip
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests

BASE = "https://www.stats.gov.cn/sj/zxfb/"


def extract(page):
    for table in re.findall(r"<table.*?</table>", page, re.IGNORECASE | re.DOTALL):
        cells = [
            [
                re.sub(r"\s+", "", re.sub("<[^>]+>", "", s))
                for s in re.findall("<td.*?>(.*?)</td>", row, re.DOTALL | re.IGNORECASE)
            ]
            for row in re.findall("<tr.*?>(.*?)</tr>", table, re.DOTALL | re.IGNORECASE)
        ]
        if not cells or cells[0][:4] != ["行业", "营业收入", "营业成本", "利润总额"]:
            continue
        for row in cells:
            if len(row) == 7 and re.fullmatch(r"[\d.]+", row[1]):
                yield (
                    row[0],
                    [
                        float(v) / 100 if re.fullmatch(r"-?\d+(?:\.\d+)?", v) else None
                        for v in row[2::2]
                    ],
                )


def sync(root, count):
    http = requests.Session()

    def get(url):
        time.sleep(0.55)
        r = http.get(url, timeout=15)
        r.raise_for_status()
        return r.content.decode("utf-8")

    for i in range(count):
        try:
            page = get(BASE + (f"index_{i}.html" if i else ""))
            for path, title in dict(
                re.findall(
                    r"""href="(\./\d+/t\d+_\d+.html)"[^>]*?title=['"]([^'"]+)""", page
                )
            ).items():
                if "规模以上工业企业利润" not in title or "解读" in title:
                    continue
                url = urljoin(BASE, path)
                file = root / (path.split("/")[-1] + ".gz")
                if not file.exists():
                    content = get(url)
                    with gzip.open(file, "wt") as f:
                        f.write(content)
                with gzip.open(file, "rt") as f:
                    values = dict(extract(f.read()))
                if values:
                    day = path.split("/t")[1][:8]
                    (root / f"nbs-{day}.json").write_text(
                        json.dumps(
                            {"url": url, "title": title, "values": values},
                            ensure_ascii=False,
                        )
                    )
                    print(day, len(values), flush=True)
        except requests.RequestException as exc:
            print(exc, flush=True)


if __name__ == "__main__":
    sync(Path(sys.argv[1]), int(sys.argv[2]))
