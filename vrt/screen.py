"""Price-independent evidence and scoring for the candidate universe."""

import json
from statistics import median, pstdev

from .bank import enrich
from .filings import reconcile
from .models import metrics
from .providers import STATEMENTS, quality
from .regime import detect
from .store import ROOT, atomic, dump, now, rows


def div(a, b):
    return a / b if a is not None and b is not None and b > 0 else None


def complete(values, func=median):
    values = list(values)
    return func(values) if values and None not in values else None


def inputs(fin):
    r = next(iter(fin), {})
    index = {x["period"]: x for x in fin}
    end = r.get("period", "2000-12-31")
    y = int(end[:4]) - (end[5:] != "12-31")
    years = [index.get(f"{y - i}-12-31", {}) for i in range(5)]
    q = int(end[5:7]) // 3 - 1
    quarters = [
        index.get(
            str(int(end[:4]) + (q - i) // 4)
            + ("-03-31", "-06-30", "-09-30", "-12-31")[(q - i) % 4],
            {},
        )
        for i in range(4)
    ]

    def annual(k, fn=median):
        return complete((x.get(k) for x in years), fn)

    def ratios(a, b):
        return complete(div(x.get(a), x.get(b)) for x in years)

    def count(values):
        return complete(values, lambda xs: sum(v > 0 for v in xs))

    cfo = annual("NETCASH_OPERATE", sum)
    fy = years[0]
    ebitda = complete(
        (
            fy.get(k)
            for k in (
                "TOTAL_PROFIT",
                "FE_INTEREST_EXPENSE",
                "FA_IR_DEPR",
                "IA_AMORTIZE",
                "LPE_AMORTIZE",
                "USERIGHT_ASSET_AMORTIZE",
            )
        ),
        sum,
    )
    current, old = years[0], years[-1]

    def difference(k):
        if current.get(k) is not None and old.get(k) is not None:
            return current[k] - old[k]

    adjusted = []
    for a in (r, index.get(str(int(end[:4]) - 1) + end[4:], {})):
        if a.get("capital") is not None and a.get("GOODWILL") is not None:
            adjusted.append(a["capital"] - a["GOODWILL"])
    return dict(
        gross=div(annual("XSMLL"), 100),
        net=ratios("NETPROFIT", "TOTALOPERATEREVE"),
        roic=div(annual("ROIC"), 100),
        roe=div(annual("ROEJQ"), 100),
        capex_sales=ratios("CONSTRUCT_LONG_ASSET", "TOTALOPERATEREVE"),
        capex_cfo=div(annual("CONSTRUCT_LONG_ASSET", sum), cfo),
        conversion=div(cfo, annual("NETPROFIT", sum)),
        fcf_years=count(x.get("fcf") for x in years),
        leverage=div(fy.get("net_debt"), ebitda),
        goodwill=div(r.get("GOODWILL"), r.get("TOTAL_EQUITY")),
        profitable_years=count(x.get("PARENTNETPROFIT") for x in years),
        positive_quarters=count(x.get("KCFJCXSYJLR_quarter") for x in quarters),
        fixed_intensity=div(r.get("FIXED_ASSET"), r.get("TOTAL_ASSETS")),
        capital=r.get("capital"),
        goodwill_adjusted_roic=div(
            r.get("nopat"), median(adjusted) if len(adjusted) == 2 else None
        ),
        development_intensity=div(r.get("DEVELOP_EXPENSE"), r.get("TOTAL_ASSETS")),
        maintenance_capex=r.get("maintenance_capex"),
        employee_intensity=ratios("PAY_STAFF_CASH", "TOTALOPERATEREVE"),
        cfo_volatility=annual("cash_conversion", pstdev),
        margin_volatility=annual("operating_margin", pstdev),
        growth_volatility=annual("TOTALOPERATEREVE_yoy", pstdev),
        incremental_roic=div(difference("nopat"), difference("capital")),
        cash=r.get("END_CCE"),
    )


def trends(fin, spread):
    if not fin:
        return {}
    latest = fin[0]
    d = latest["period"]
    prior = next((x for x in fin if x["period"] == str(int(d[:4]) - 1) + d[4:]), {})
    flags = {}
    for k in [
        "TOTALOPERATEREVE_ttm",
        "KCFJCXSYJLR_ttm",
        "gross_ttm",
        "roic_ttm",
        "fcf_ttm",
        "net_debt",
    ]:
        a, b = latest.get(k), prior.get(k)
        flags[k] = None if None in (a, b) else a > b if k == "net_debt" else a < b
    for k in ["INVENTORY", "ACCOUNTS_RECE"]:
        a, b = latest.get(k + "_yoy"), latest.get("TOTALOPERATEREVE_ttm_yoy")
        flags[k] = None if None in (a, b) else a > b + spread
    return flags


def grade(values, company, config, issues):
    kind = company.get("business_type", company.get("type"))
    special = config["special"].get(kind)
    checks = {}
    points = coverage = 0
    for group, rules in config["rules"].items():
        for key, op, threshold, weight in rules:
            if special and key not in special:
                continue
            val = values.get(key)
            status = "UNKNOWN"
            if val is not None:
                coverage += weight
                passed = val >= threshold if op == "min" else val <= threshold
                points += weight * passed
                status = "PASS" if passed else "FAIL"
            checks[key] = dict(
                group=group,
                op=op,
                threshold=threshold,
                weight=weight,
                value=val,
                status=status,
            )
    for key in special or []:
        if key not in checks:
            checks[key] = dict(
                value=values.get(key),
                status="UNKNOWN" if values.get(key) is None else "REVIEW",
            )
    failed = [k for k, a in checks.items() if a["status"] == "FAIL"]
    unknown = [k for k, a in checks.items() if a["status"] == "UNKNOWN"]
    tags = company.get("risk_tags", [])
    if special:
        status = "SPECIAL_CATEGORY"
    elif issues or unknown:
        status = "INSUFFICIENT_DATA"
    elif len(failed) > 1 or set(tags) & {"heavy", "cyclical", "ST"}:
        status = "FAIL"
    elif failed or "manual_review" in tags:
        status = "BORDERLINE"
    else:
        status = "PASS"
    return dict(
        version=config["version"],
        template=kind if special else "general",
        status=status,
        checks=checks,
        failed=failed,
        unknown=unknown,
        issues=issues,
        inputs=values,
        points=None if special else points,
        coverage=coverage / 100 if not special else None,
        score=points if not special and coverage == 100 and not issues else None,
    )


def bank_grade(fin, config, issues):
    latest = next(iter(fin), {})
    period = latest.get("period")
    prior = next(
        (
            r
            for r in fin
            if period and r["period"] == str(int(period[:4]) - 1) + period[4:]
        ),
        {},
    )
    fy = next((r for r in fin if r["period"].endswith("12-31")), {})
    checks = {}
    for group, keys in config["bank_groups"].items():
        for key in keys:
            row = fy if key == "payout" else latest
            value = (
                row.get("payout") if key == "payout" else row.get("bank", {}).get(key)
            )
            checks[key] = dict(
                group=group,
                value=value,
                period=row.get("period"),
                status="UNKNOWN" if value is None else "REVIEW",
            )
    unknown = [k for k, c in checks.items() if c["value"] is None]
    changes = {}
    for k, v in latest.get("bank", {}).items():
        old = prior.get("bank", {}).get(k)
        if None not in (old, v):
            changes[k] = v - old
    return dict(
        template="bank",
        version="bank-1",
        status="UNCALIBRATED",
        score=None,
        points=None,
        period=period,
        checks=checks,
        issues=issues,
        failed=[],
        unknown=unknown,
        coverage=1 - len(unknown) / len(checks),
        inputs={k: c["value"] for k, c in checks.items()},
        trend=changes,
        warnings=["STRUCTURAL_CHANGE"]
        if detect(fin)["status"] == "STRUCTURAL_CHANGE"
        else [],
    )


def assess(fin, company, config, health):
    issues = [k for k in sorted(STATEMENTS) if health[k]["status"] != "FRESH"]
    if len({health[k]["period"] for k in STATEMENTS}) > 1:
        issues.append("期间不一致")
    if any(r.get("source_discrepancy") for r in fin[:24]):
        issues.append("归母冲突")
    if company.get("business_type", company.get("type")) == "bank":
        return bank_grade(fin, config, issues)
    result = grade(inputs(fin), company, config, issues)
    flags = trends(fin, config["excess_growth"])
    flags["STRUCTURAL_CHANGE"] = detect(fin)["status"] == "STRUCTURAL_CHANGE"
    return dict(
        result,
        period=fin[0]["period"] if fin else None,
        trend=flags,
        warnings=[k for k, v in flags.items() if v],
    )


def universe(db, cfg):
    at = now()
    out = []
    for s, c in cfg["candidates"].items():
        data = {k: rows(db, s, k, at) for k in STATEMENTS}
        health = {
            k: quality(
                db,
                s,
                k,
                at,
                cfg["data_quality"],
                data[k],
                cfg["providers"]["types"].get(s),
                cfg["providers"]["listed"].get(s, ""),
            )
            for k in STATEMENTS
        }
        fin = metrics(data)
        if c["business_type"] == "bank":
            filings = rows(db, s, "quarterly_filings", at) + rows(
                db, s, "annual_filings", at
            )
            for f in filings:
                f["reconciliation"] = reconcile(
                    f, next((r for r in fin if r["period"] == f["period"]), {})
                )
            enrich(fin, filings)
        result = assess(fin, c, cfg["screen"], health)
        quote = next(iter(rows(db, s, "daily_prices", at)), {})
        cap = None
        if (
            quote.get("shares")
            and quality(db, s, "daily_prices", at, cfg["data_quality"])["status"]
            == "FRESH"
        ):
            cap = quote["shares"] * quote["price"]
        out.append(
            dict(
                c,
                **result,
                fcf_yield=div(fin[0].get("fcf_ttm"), cap)
                if fin and c["business_type"] != "bank"
                else None,
            )
        )
    return out


def research_pool(db, cfg, stocks):
    from .operating import analyze

    candidates = universe(db, cfg)
    policy = cfg["industry_valuation"]
    operating = analyze(
        stocks,
        dict(
            cfg["operating"],
            filing_dir=db.cache.parent / "operating",
            companies=policy["companies"],
            industry_quality=cfg["industry_quality"],
        ),
    )
    for symbol in stocks.keys() - {r["symbol"] for r in candidates}:
        company = stocks[symbol]["company"]
        candidates.append(
            {
                **company,
                **stocks[symbol]["quality_screen"],
                "candidate_group": company["industry"],
                "risk_tags": [],
                "fcf_yield": None,
            }
        )
    cache = db.cache.parent / "industry_financials.json"
    if not cache.exists():
        cache = ROOT / "docs/industry/industry_financials.json"
    annual = json.loads(cache.read_text()) if cache.exists() else {}
    for r in candidates:
        symbol = r["symbol"]
        op = operating[symbol]
        op["pool_relative"] = op["relative"]
        op["peer_source"] = None
        ref = annual.get("peers", {}).get(symbol.split(":")[1])
        if (
            ref
            and op["latest"]
            and annual["asof"] <= stocks[symbol]["generated_at"][:10]
            and str(ref["year"]) + "-12-31" <= op["latest"]["period"]
        ):
            op["peer_source"] = {
                **ref,
                "asof": annual["asof"],
                "benchmarks": annual["boards"][ref["board"]],
            }
            op["relative"] = ref["score"]
        r.update(
            subindustry=op["industry"],
            legacy_score=r["score"],
            score=op["total"],
            op_score=op["total"],
            op_coverage=op["coverage"],
            verified=stocks[r["symbol"]]["rank_eligible"],
            op_risks=op["risks"],
        )
    candidates.sort(key=lambda r: (r["op_score"] is None, -(r["op_score"] or 0)))

    scored = [op for op in operating.values() if op["total"] is not None]
    for op in operating.values():
        peers = [p for p in scored if p["industry"] == op["industry"]]
        for prefix, sample in (("pool", scored), ("industry", peers)):
            op[prefix + "_size"] = len(sample)
            op[prefix + "_rank"] = (
                1 + sum(p["total"] > op["total"] for p in sample)
                if op["total"] is not None else None
            )
    return candidates, operating


def screen(db, cfg, folder):
    from .backtest import history as validation_history
    from .snapshot import snapshot

    at = now()
    validation = validation_history(db, at)
    stocks = {
        s: snapshot(db, cfg, s, validation, at)
        for s in sorted(cfg["stocks"].keys() | cfg["candidates"].keys())
    }
    results, _ = research_pool(db, cfg, stocks)
    atomic(folder / "screen.json", dump(results))
    return dict(
        total=len(results),
        scored=sum(r["score"] is not None for r in results),
        covered=sum(not r["issues"] for r in results),
        passed=sum(r["status"] == "PASS" for r in results),
    )


def overview(results, stocks, approved):
    groups = {}
    points = []
    for r in results:
        groups.setdefault(r["subindustry"], []).append(r)
        x = stocks.get(r["symbol"])
        r["mos"] = x["valuation_history"][-1]["margin_of_safety"] if x else None
        review = approved.get(r["symbol"])
        if (
            not x
            or not review
            or review["snapshot_id"] != x["snapshot_id"]
            or not review["source"]
            or r.get("op_score", r["score"]) is None
        ):
            continue
        weights = review["weights"]
        if (
            len(weights) < 2
            or min(weights.values()) <= 0
            or abs(sum(weights.values()) - 1) > 1e-9
        ):
            continue
        cases = [
            x["valuation_models"].get(m, {}).get("cases", {}).get("BASE_CASE")
            for m in weights
        ]
        if all(cases) and x["market_price"].get("price"):
            value = sum(a["value"] * w for a, w in zip(cases, weights.values()))
            points.append(
                dict(
                    name=r["name"],
                    score=r.get("op_score", r["score"]),
                    mos=1 - x["market_price"]["price"] / value,
                    period=r.get("period"),
                    source=review["source"],
                )
            )
    industries = []
    for name, group in sorted(groups.items()):
        valid = [r for r in group if not r["issues"]]
        eligible = [r for r in valid if r["status"] in ("PASS", "FAIL", "BORDERLINE")]

        def mid(k):
            vals = [r["inputs"][k] for r in valid if r["inputs"].get(k) is not None]
            return median(vals) if vals else None

        industries.append(
            dict(
                name=name,
                n=len(group),
                total=median(scores)
                if (
                    scores := [
                        r["op_score"] for r in group if r.get("op_score") is not None
                    ]
                )
                else None,
                coverage=len(valid) / len(group),
                passed=div(sum(r["status"] == "PASS" for r in eligible), len(eligible)),
                gross=mid("gross"),
                roic=mid("roic"),
                capex=mid("capex_sales"),
                warnings=sum(bool(r["warnings"]) for r in valid),
            )
        )
    return industries, points
