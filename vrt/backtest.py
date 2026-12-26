"""Evaluate frozen forecasts once, using first-publication outcomes only."""

from statistics import correlation, median, pstdev

from .store import cached, timed


def walk_forward(vintages, outcomes):
    errors = {}
    by_symbol = {}
    params = {}
    coverage = []
    returns = []
    seen = set()
    for v in sorted(vintages, key=lambda r: r["as_of"]):
        t = v["as_of"]
        key = (v["symbol"], v["target"])
        if (
            key in seen
            or not v["universe_at_origin"]
            or not t[:10] < v["target"]
            or max(
                v["public_at"], v["retrieved_at"], v["parameters_at"], v["review_at"]
            )
            > t
        ):
            continue
        actual = outcomes.get(key)
        if (
            not actual
            or not actual["first_release"]
            or actual["published"][:10] < v["target"]
        ):
            continue
        seen.add(key)
        for k, value in v["parameters"].items():
            params.setdefault((v["symbol"], k), []).append(value)
        for k in ("revenue", "profit", "roe", "fcf", "recurring"):
            if (
                k == "profit"
                and v.get("shares")
                and actual.get("shares") != v["shares"]
            ):
                continue
            y = actual.get(k)
            if y is None or k not in v["forecast"]:
                continue
            lo, mid, hi = v["forecast"][k]
            error = 2 * abs(mid - y) / (abs(mid) + abs(y) or 1)
            errors.setdefault(k, []).append(error)
            by_symbol.setdefault(v["symbol"], []).append(error)
            coverage.append(lo <= y <= hi)
        if actual.get("total_return") is not None and v.get("signal") is not None:
            returns.append((v["signal"], actual["total_return"]))
    if not errors:
        return dict(
            status="INSUFFICIENT_DATA",
            reason="缺少预测时点冻结样本、当时成分或首发结果，禁止以当前数据回填",
        )
    scores = {k: sum(v) / len(v) for k, v in errors.items()}
    corr = None
    if len(returns) >= 3 and all(len(set(a)) > 1 for a in zip(*returns)):
        corr = correlation(*zip(*returns))
    return dict(
        status="LOW_CONFIDENCE" if max(scores.values()) > 0.35 else "UNVERIFIED",
        n=len(seen),
        smape=scores,
        coverage=sum(coverage) / len(coverage),
        company_error={s: median(v) for s, v in by_symbol.items()},
        stability={
            s + "/" + k: pstdev(v) for (s, k), v in params.items() if len(v) > 1
        },
        signal_total_return_correlation=corr,
    )


def history(db, at):
    with timed(db.seconds, "backtest"):
        ids = [
            tuple(r)
            for r in db.execute(
                "select symbol,at,id from valuation_results where at<=? order by at,rowid",
                (at,),
            )
        ]
        return cached(db, "validation", ids, lambda: _history(db, at))


def _history(db, at):
    """Archived model outputs across the original watchlists, including removed names.

    Reject backfilled outcomes: latest-period revisions alone cannot prove first release.
    """
    import json

    vintages = []
    outcomes = {}
    for symbol, stamp, raw in db.execute(
        """select symbol,at,snapshot from valuation_results
        where at <= ? and json_extract(snapshot,'$.model_version') in ('3.0','3.1','3.2') order by at""",
        (at,),
    ):
        x = json.loads(raw)
        analysis = x["analysis"]
        rows = x["financial_metrics"]
        if not rows:
            continue
        a = rows[0]
        d = a["period"]
        if (
            a.get("published") == stamp[:10]
            and not a.get("source_discrepancy")
            and all(
                records
                and records[0]["period"] == d
                and records[0]["published"] == stamp[:10]
                and (records[0].get("updated") or stamp)[:10] <= stamp[:10]
                for records in x["financial_statements"].values()
            )
        ):
            outcomes.setdefault(
                (symbol, d),
                dict(
                    first_release=True,
                    published=stamp,
                    revenue=a.get("TOTALOPERATEREVE_ttm"),
                    roe=a.get("roe_ttm"),
                    shares=a.get("TOTAL_SHARE"),
                    profit=a.get("PARENTNETPROFIT_ttm"),
                    recurring=a.get("KCFJCXSYJLR_ttm"),
                    fcf=a.get("fcf_ttm"),
                ),
            )
        target = str(int(d[:4]) + 1) + d[4:]
        forecast = {}
        cases = analysis["operations"].get("cases", {})
        if cases:
            # Score the capex proxy against simple CFO less total capex only
            # when the cash series has no separate financing lease adjustment.
            forecast["revenue"] = [
                cases[name][0]["revenue"]
                for name in ("BEAR_CASE", "BASE_CASE", "BULL_CASE")
            ]
            if analysis["operations"].get("lease_payment") is None:
                forecast["fcf"] = [
                    cases[name][0]["fcf"]
                    for name in ("BEAR_CASE", "BASE_CASE", "BULL_CASE")
                ]
        internal = analysis.get("outlook", {}).get("cases")
        if internal:
            forecast["recurring"] = [
                internal[name][0]["earnings"]
                for name in ("BEAR_CASE", "BASE_CASE", "BULL_CASE")
            ]
        # Forward EPS refers to the next calendar FY, not the next four quarters.
        pe = x["valuation_models"].get("forward_pe", {}).get("cases", {})
        calendar = {}
        if pe and a.get("TOTAL_SHARE") and not a.get("OTHER_EQUITY_TOOL"):
            estimates = pe["BASE_CASE"]["inputs"].get("forecasts", [])
            if estimates and len({e["target_year"] for e in estimates}) == 1:
                calendar["profit"] = [
                    pe[name]["forward_eps"] * a["TOTAL_SHARE"]
                    for name in ("BEAR_CASE", "BASE_CASE", "BULL_CASE")
                ]
        if not forecast and not calendar:
            continue
        params = analysis["parameters"]
        frozen = dict(
            symbol=symbol,
            as_of=stamp,
            shares=a.get("TOTAL_SHARE"),
            parameters={
                k: p["value"] for k, p in params.items() if p["value"] is not None
            },
            parameters_at=max(p["estimated_at"] for p in params.values()),
            universe_at_origin=True,
            retrieved_at=max(
                r["retrieved"] for rs in x["financial_statements"].values() for r in rs
            ),
            public_at=max(
                r["published"] for rs in x["financial_statements"].values() for r in rs
            ),
            review_at=max(
                (
                    e["reviewed_at"]
                    for e in analysis["events"]
                    if e["review_status"] == "APPROVED"
                ),
                default="",
            ),
        )
        if calendar:
            year_end = str(estimates[0]["target_year"]) + "-12-31"
            if year_end == target:
                forecast.update(calendar)
            else:
                vintages.append(dict(frozen, target=year_end, forecast=calendar))
        if forecast:
            vintages.append(dict(frozen, target=target, forecast=forecast))
    return walk_forward(vintages, outcomes)
