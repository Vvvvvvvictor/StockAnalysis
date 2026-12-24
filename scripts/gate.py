import json
import sys
from pathlib import Path

from vrt.providers import session
from vrt.store import ROOT, configure, now
from vrt.web import validate_site

site = Path(sys.argv[1]).resolve()
stocks = configure(ROOT / "config")["stocks"]
validate_site(site, stocks)
snapshots = [
    json.loads(f.read_text()) for f in (site / "stocks").glob("*/research.json")
]
if len(snapshots) != len(stocks):
    raise ValueError("watchlist mismatch")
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
