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
totals = {
    r["symbol"]: r["total"] for r in json.loads((site / "operating.json").read_text())
}
screen_totals = {
    r["symbol"]: r["op_score"] for r in json.loads((site / "screen.json").read_text())
}
if set(totals) != symbols or screen_totals != totals:
    raise ValueError("OP2 summary mismatch")
for x in snapshots:
    symbol = x["company"]["symbol"]
    op = json.loads((site / "operating" / (slug(symbol) + ".json")).read_text())
    if op["total"] != totals[symbol] or x["op2"]["total"] != op["total"]:
        raise ValueError(f"{symbol} inconsistent OP2 score")
    if (
        op["total"] is None
        or op["business_model"] == "未映射"
        or op["industry"] not in x["industry_research"]["models"]
    ):
        raise ValueError(f"{symbol} missing score or industry")
    row = op["latest"]
    if row != x.get("operating"):
        raise ValueError(f"{symbol} inconsistent operating exports")
    if op["bank"]:
        continue
    b = row
    if b.get("core") is not None and (
        not b["adjustments"] and not any("缺项" in msg for msg in b["pending"])
        or abs(b["core"] - b["ebit"] - sum(a["effect"] for a in b["adjustments"]))
        > 0.02
    ):
        raise ValueError(f"{symbol} invalid core bridge")
    if b.get("ev") is not None:
        assets=b["deductions"]
        expected=b["market"]+b["debt"]+b["minority"]+b["preferred"]-sum(assets.values())
        if abs(expected-b["ev"])>.02 or {"MONETARYFUNDS","END_CCE"}<=assets.keys():
            raise ValueError(f"{symbol} invalid EV bridge")
    if b.get("core_da") is not None:
        source = next(
            t
            for t in op["rows"]
            if t["period"] == b["core_da_period"] and t["kind"] == "TTM"
        )
        ref = source
        if (
            ref["da_period"] != source["period"]
            or abs(ref["core"] + ref["da"] - b["core_da"]) > 0.02
        ):
            raise ValueError(f"{symbol} unmatched EBITDA terms")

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
legacy = prior["counts"].get("适用尝试") != report["counts"]["适用尝试"]
for k, v in report["counts"].items():
    change = f"{v - prior['counts'][k]:+d}" if k in prior["counts"] else "—"
    if legacy and k not in {
        "核心齐全",
        "默认可算",
        "至少一个成功",
        "模型槽位",
        "C",
        "D",
    }:
        change = "—"
    lines.append(f"|{k}|{v}|{change}|")
if legacy:
    scope = json.loads((ROOT / "docs/pages9_scope.json").read_text())
    size = sum(map(len, scope.values()))
    if (
        size == prior["counts"].get("适用尝试")
        and scope.keys() == prior["successful"].keys()
    ):
        matched = sum(
            len(set(ms) & set(report["successful"][s])) for s, ms in scope.items()
        )
        baseline = sum(map(len, prior["successful"].values()))
        lines.append(f"|原适用范围成功 / {size}|{matched}|{matched - baseline:+d}|")
    lines.append("适用范围已变化，完整模型统计不与旧版直接相减。")
lines.append(
    "字段缺失、API、历史修订、过期、经营结构按公司计，参数缺失和修订阻断按模型计，可重叠。"
)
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
enabled = [c["symbol"] for c in cfg["universe"]["candidates"] if c["enabled"]]
if len(enabled) != len(set(enabled)) or symbols != set(enabled) | set(stocks):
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
if set(screen) != symbols or len(screen) != len(symbols):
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
