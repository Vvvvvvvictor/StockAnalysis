"""Walk chronological disclosure windows, excluding later updates, revisions and reviews."""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import StatisticsError, correlation, median

from vrt.models import metrics
from vrt.normalization import normalize
from vrt.outlook import classify, project
from vrt.regime import detect
from vrt.store import ROOT, configure
from vrt.web import slug


def collect(data, cutoff, strict):
    selected = {}
    for name, rows in data.items():
        selected[name] = [
            r
            for r in rows
            if max(
                r["published"],
                (r.get("updated") or "")[:10],
                r["retrieved"][:10] if strict else "",
            )
            <= cutoff
        ]
    series = metrics(selected)
    normalize(series, [])
    return series


def errors(pred, actual, lo, hi, out):
    for key, p, y in zip(("sales", "recurring"), pred, actual):
        if abs(y) + abs(p):
            out[key].append(2 * abs(p - y) / (abs(y) + abs(p)))
    out["margin_pp"].append(100 * abs(pred[1] / pred[0] - actual[1] / actual[0]))
    out["covered"].append(lo <= actual[1] <= hi)


def audit(site):
    cfg = configure(ROOT / "config")
    counts = Counter(captured_by_cutoff=0)
    series = defaultdict(list)
    for symbol in sorted(cfg["stocks"].keys() | cfg["candidates"].keys()):
        x = json.loads((site / "stocks" / slug(symbol) / "research.json").read_text())
        data = x["financial_statements"]
        counts["stocks"] += 1
        dates = {r["period"]: r["published"] for r in data["financial_ratios"]}
        previous = {}
        for key in ("operating_margin_ttm", "seasonal_shift"):
            rows = x["financial_metrics"]
            pairs = [
                (r[key], b[key])
                for r, b in zip(rows, rows[1:])
                if r.get(key) is not None and b.get(key) is not None
            ]
            if len(pairs) >= 8:
                try:
                    series[key].append(correlation(*zip(*pairs)))
                except StatisticsError:
                    pass
        for period, cutoff in sorted(dates.items()):
            target = str(int(period[:4]) + 1) + period[4:]
            if target not in dates or cutoff >= target:
                continue
            counts["windows"] += 1
            if any(
                r["period"] == period and r["retrieved"][:10] <= cutoff
                for r in data["financial_ratios"]
            ):
                counts["captured_by_cutoff"] += 1
            # Supplemental replay from publication timestamps. Do not use the latest snapshot's computed metrics.
            if x["company"]["type"] in ("bank", "broker", "insurance"):
                continue
            fin = collect(data, cutoff, False)
            # Suppliers often overwrite the prior year's comparative at release.
            # Use only that lagged historical panel, then forecast the bridge year
            # and the subsequent four quarters. Latest outcomes are labels only.
            lag = str(int(period[:4]) - 1) + period[4:]
            fin = [row for row in fin if row["period"] <= lag]
            outcome = [r for r in x["financial_metrics"] if r["period"] == target]
            if (
                len(fin) < 13
                or fin[0]["period"] != lag
                or not outcome
                or outcome[0]["period"] != target
            ):
                continue
            a, b = fin[0], outcome[0]
            if a.get("source_discrepancy") or b.get("source_discrepancy"):
                continue
            keys = ("TOTALOPERATEREVE_ttm", "recurring_earnings_ttm")
            actual = [b.get(k) for k in keys]
            base = [a.get(k) for k in keys]
            if None in actual + base or min(actual[0], base[0]) <= 0:
                continue
            screen = detect(fin)
            signal = classify(fin, screen, [], False)
            proposal = project(fin, signal, [])
            counts["comparable"] += 1
            old = screen["status"] == "STRUCTURAL_CHANGE"
            negative = "NEGATIVE_SHIFT" in signal["tags"]
            outcome_drop = base[1] > 0 and actual[1] < base[1] * 0.8
            if base[1] > 0:
                for key, flag in (("legacy", old), ("negative", negative)):
                    series[key + ("_miss" if outcome_drop else "_false_alarm")].append(
                        not flag if outcome_drop else flag
                    )
                if not outcome_drop:
                    series["blocked_before"].append(old)
                    series["blocked_internal"].append(not proposal["cases"])
            if not proposal["cases"]:
                previous = {}
                continue
            counts["paired"] += 1
            cases = proposal["cases"]
            pred = cases["BASE_CASE"][1]
            vals = [pred["revenue"], pred["earnings"]]
            for label, forecast, lo, hi in [
                ("flat", base, base[1], base[1]),
                (
                    "example",
                    [v * 1.03**2 for v in base],
                    base[1] * 0.95**2,
                    base[1] * 1.08**2,
                ),
                (
                    "new",
                    vals,
                    cases["BEAR_CASE"][1]["earnings"],
                    cases["BULL_CASE"][1]["earnings"],
                ),
            ]:
                tmp = defaultdict(list)
                errors(forecast, actual, lo, hi, tmp)
                for k, v in tmp.items():
                    series[label + "_" + k].extend(v)
                if previous.get(label) and previous[label] > 0:
                    series[label + "_fixed_multiple_change"].append(
                        abs(forecast[1] / previous[label] - 1)
                    )
                previous[label] = forecast[1]
    return dict(
        counts=counts,
        diagnostic={
            k: dict(n=len(v), mean=sum(v) / len(v), median=median(v))
            for k, v in series.items()
            if v
        },
    )


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1])), indent=2))
