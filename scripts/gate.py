import json
import sys
from pathlib import Path

from vrt.providers import session
from vrt.store import ROOT, configure, now
from vrt.web import slug, validate_site

site = Path(sys.argv[1]).resolve()
cfg = configure(ROOT / "config")
stocks = cfg["stocks"]
symbols = stocks.keys() | cfg["candidates"].keys()
validate_site(site, symbols)
if len(list((site / "stocks").glob("*/research.json"))) != len(symbols):
    raise ValueError("stock pool mismatch")
# Only the watchlist requires full daily coverage.
snapshots = [
    json.loads((site / "stocks" / slug(s) / "research.json").read_text()) for s in stocks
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
