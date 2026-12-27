import hashlib
import json
import os
import re
import sys
from pathlib import Path

from scripts.verify_pages import check
from vrt.coverage import check_coverage, check_models, ledger
from vrt.providers import session
from vrt.readiness import current
from vrt.store import ROOT, configure, now
from vrt.web import slug, validate_site

site = Path(sys.argv[1]).resolve()
cfg = configure(ROOT / "config")
stocks = cfg["stocks"]
symbols = stocks.keys() | cfg["candidates"].keys()
validate_site(site, symbols)
if {p.name for p in (site / "stocks").iterdir()} != {slug(s) for s in symbols}:
    raise ValueError("stock pool mismatch")

snapshots = [
    json.loads((site / "stocks" / slug(s) / "research.json").read_text())
    for s in sorted(symbols)
]
today = now()
expected = session(today[:10], int(today[11:13]) >= 15)
good = sum(
    x["market_price"].get("period") == expected
    and current(x["data_quality"]["financial_ratios"])
    and x["financial_metrics"] != []
    for x in snapshots
)


home = (site / "index.html").read_text()
report = ledger(snapshots)
prior = json.loads(
    (
        Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "docs" / "deployment.json"
    ).read_text()
)
loss = [
    (s, m)
    for s, models in prior["successful"].items()
    if s in symbols
    for m in models
    if m not in report["successful"][s]
]
status = (
    "估值覆盖下降"
    if loss
    else "PARTIAL_SUCCESS"
    if report["counts"]["默认成功"] < len(symbols)
    else "SUCCESS"
)
lines = [
    f"### {status} · {len(symbols)} 家 · 核心 {report['core']}/{report['required']} · 新鲜 {good}",
    "|指标|本次|变化|",
    "|---|---:|---:|",
]
for k, v in report["counts"].items():
    change = f"{v - prior['counts'][k]:+d}" if k in prior["counts"] else "—"
    lines.append(f"|{k}|{v}|{change}|")
for s, m in loss:
    model = next(x for x in snapshots if x["company"]["symbol"] == s)[
        "valuation_models"
    ].get(m, {})
    lines.append(f"- {s} {m} {model.get('reason', '缺少模型')}")
summary = "\n".join(lines)
print(summary)
if os.getenv("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print(summary, file=out)
check_models(site, cfg, snapshots, home)
check_coverage(report, prior)
if loss:
    raise ValueError(f"valuation regression requires evidence: {loss}")
if good * 3 < len(symbols) * 2:
    raise ValueError("insufficient fresh coverage")
(site / "coverage.json").write_text(
    json.dumps(report, ensure_ascii=False, sort_keys=True)
)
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
