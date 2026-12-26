import hashlib
import json
import os
import re
import sys
from pathlib import Path

from verify_pages import check

from vrt.providers import session
from vrt.store import ROOT, configure, now
from vrt.web import slug, validate_site

site = Path(sys.argv[1]).resolve()
cfg = configure(ROOT / "config")
stocks = cfg["stocks"]
symbols = stocks.keys() | cfg["candidates"].keys()
validate_site(site, symbols)
if {p.name for p in (site / "stocks").iterdir()} != {slug(s) for s in symbols}:
    raise ValueError("stock pool mismatch")
# Only the watchlist requires full daily coverage.
snapshots = [
    json.loads((site / "stocks" / slug(s) / "research.json").read_text())
    for s in stocks
]
today = now()
expected = session(today[:10], int(today[11:13]) >= 15)
good = sum(
    x["market_price"].get("period") == expected
    and x["data_quality"]["financial_ratios"]["status"] == "FRESH"
    and x["financial_metrics"] != []
    for x in snapshots
)
if good * 3 < len(stocks) * 2:
    raise ValueError("insufficient fresh coverage")


home = (site / "index.html").read_text()
check(home, symbols)
if len(symbols) != 40:
    raise ValueError("unexpected active pool")
for tag in ("a", "section", "tr"):
    items = re.findall(rf'<{tag} data-watch="([01])" data-symbol="([^"]+)"', home)
    if (
        len(items) != len(symbols)
        or {s for w, s in items if w == "1"} != set(stocks)
        or {s for w, s in items} != symbols
    ):
        raise ValueError("navigation mismatch")
screen = re.findall(r"<summary>[^<>]*?((?:SSE|SZSE):[0-9]{6})</summary>", home)
if set(screen) != set(cfg["candidates"]) or len(screen) != len(cfg["candidates"]):
    raise ValueError("screener mismatch")
removed = sorted({c["symbol"] for c in cfg["universe"]["candidates"]} - symbols)
if os.getenv("GITHUB_OUTPUT"):
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        print(
            "verification="
            + json.dumps(
                dict(
                    pool=sorted(symbols),
                    sha=hashlib.sha256(home.encode()).hexdigest(),
                    kept=sorted(stocks)[:1] + sorted(symbols - stocks.keys())[:1],
                    removed=removed[::25],
                )
            ),
            file=f,
        )
