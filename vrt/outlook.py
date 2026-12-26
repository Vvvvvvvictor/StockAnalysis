"""Quarterly signals and conditional projections. No quote inputs."""

from math import exp, log
from statistics import median

from .regime import rolling

SALES = "TOTALOPERATEREVE"
CASES = ("BEAR_CASE", "BASE_CASE", "BULL_CASE")


def ratio(a, b):
    if a is not None and b is not None and b > 0:
        return a / b


def delta(a, b):
    if a is not None and b is not None:
        return a - b


def working(r):
    values = [
        r.get(k)
        for k in ("ACCOUNTS_RECE", "INVENTORY", "ACCOUNTS_PAYABLE", "CONTRACT_LIAB")
    ]
    if None not in values:
        return sum(values[:2]) - sum(values[2:])


def year_ago(r):
    return str(int(r["period"][:4]) - 1) + r["period"][4:]


def cash(fin, kind):
    a = fin[0]
    if kind == "bank":
        return dict(
            sector=kind,
            regulatory=a.get("bank"),
            assessment="核对不良率、拨备与资本约束",
        )
    if kind in ("broker", "insurance"):
        return dict(sector=kind, assessment="需专项监管资本与偿付能力披露")
    idx = {r["period"]: r for r in fin}
    b = idx.get(year_ago(a), {})
    c = idx.get(year_ago(b), {}) if b else {}

    def cumulative(k):
        v = [r.get(k + "_ttm") for r in (a, b, c)]
        return sum(v) if None not in v else None

    def conversion(r):
        return ratio(r.get("NETCASH_OPERATE_ttm"), r.get("NETPROFIT_ttm"))

    cov = ratio(cumulative("NETCASH_OPERATE"), cumulative("NETPROFIT"))
    alerts = []
    if kind == "utility":
        alerts.append("需区分扩建与维护投资")
    if cov is not None and cov < 1:
        alerts.append("三年累计经营现金未覆盖合并利润")
    if a.get("NETCASH_OPERATE_ttm") is not None and a["NETCASH_OPERATE_ttm"] <= 0:
        alerts.append("滚动经营现金非正")
    return dict(
        sector=kind,
        conversion_3y=cov,
        conversion=conversion(a),
        conversion_change=delta(conversion(a), conversion(b)),
        fcf_conversion=ratio(a.get("fcf_ttm"), a.get("NETPROFIT_ttm")),
        roic=a.get("ROIC"),
        roic_change_pp=delta(a.get("ROIC"), b.get("ROIC")),
        receivable_gap=delta(a.get("ACCOUNTS_RECE_yoy"), a.get(SALES + "_ttm_yoy")),
        inventory_gap=delta(a.get("INVENTORY_yoy"), a.get(SALES + "_ttm_yoy")),
        contract_change=delta(a.get("CONTRACT_LIAB"), b.get("CONTRACT_LIAB")),
        wc_change=delta(working(a), working(b)),
        capex=a.get("CONSTRUCT_LONG_ASSET_ttm"),
        assessment=" · ".join(alerts) or "核对周转变化及资本开支拆分",
    )


def adjacent(new, old):
    a, b = new["period"], old["period"]
    return 12 * (int(a[:4]) - int(b[:4])) + int(a[5:7]) - int(b[5:7]) == 3


def classify(fin, screen, events, scope):
    idx = {r["period"]: r for r in fin}
    for r in fin:
        old = idx.get(year_ago(r), {})
        r["seasonal_shift"] = delta(
            r.get("core_margin_quarter"), old.get("core_margin_quarter")
        )
        r["margin_shift"] = delta(r.get("core_margin_ttm"), old.get("core_margin_ttm"))
    a = fin[0]
    old = idx.get(year_ago(a), {})
    moves = []
    for i, r in enumerate(fin[:17]):
        if r["seasonal_shift"] is None or (i and not adjacent(fin[i - 1], r)):
            break
        moves.append(r["seasonal_shift"])
    moves.reverse()
    stats = rolling(moves) if a["seasonal_shift"] is not None else {}
    flag = bool(
        stats
        and (abs(stats["z"]) > 3.5 or (stats["change_point"] and stats["cusum"] > 8))
    )
    prior = [abs(r["margin_shift"]) for r in fin[1:17] if r["margin_shift"] is not None]
    # Company-specific reference scale. A low starting margin amplifies relative effects.
    scale = median(prior) if len(prior) >= 4 else None
    diff = a["margin_shift"]
    relative = (
        ratio(diff, abs(old["core_margin_ttm"])) if old.get("core_margin_ttm") else None
    )
    growth = delta(ratio(a.get("core_profit_ttm"), old.get("core_profit_ttm")), 1)
    t = a.get(SALES + "_ttm_yoy")
    tags = []
    raw = a.get("reported_earnings_ttm")
    gap = delta(raw, a.get("recurring_earnings_ttm"))
    if scope:
        tags.append("BUSINESS_RESTRUCTURE")
    if events or (gap is not None and raw and abs(gap / raw) > 0.2):
        tags.append("ACCOUNTING_DISTORTION")
    if None in (diff, scale, growth, t, relative) or len(moves) < 3:
        tags.append("UNRESOLVED_SHIFT")
    else:
        material = abs(diff) > scale or abs(relative) > 0.1
        if (material and growth < 0 and sum(v < 0 for v in moves[-3:]) >= 2) or (
            t < -0.2 and growth < 0
        ):
            tags.append("NEGATIVE_SHIFT")
        elif material and growth > 0 and sum(v > 0 for v in moves[-3:]) >= 2:
            tags.append("POSITIVE_SHIFT")
        elif not scope and (flag or screen["status"] == "STRUCTURAL_CHANGE"):
            tags.append(
                "STATISTICAL_SHIFT"
                if growth >= 0 and t >= -0.05
                else "UNRESOLVED_SHIFT"
            )
    return dict(
        tags=tags or ["STABLE"],
        seasonal=stats,
        seasonal_warning=flag,
        margin_change_pp=100 * diff if diff is not None else None,
        relative=relative,
        typical_change=scale,
        core_growth=growth,
        sales_growth=t,
        reported_gap=gap,
        profit_impact=diff * a[SALES + "_ttm"] if diff is not None else None,
    )


def project(fin, signal, events):
    a = fin[0]
    tags = signal["tags"]

    def stop(reason):
        return dict(reason=reason, cases={})

    if "UNRESOLVED_SHIFT" in tags or not a.get(SALES + "_ttm"):
        return stop("经营变化未定性或缺少同口径历史")
    if (
        a.get("NETCASH_OPERATE_ttm") is None
        or a["NETCASH_OPERATE_ttm"] <= 0
        or not a.get("recurring_earnings_quarter")
        or a["recurring_earnings_quarter"] < 0
    ):
        return stop("现金流或最新扣非盈利不足，需独立恢复路径")
    if (
        a.get("OTHER_EQUITY_TOOL")
        or a.get("PREFERRED_SHARES")
        or a.get("PERPETUAL_BOND")
    ):
        return stop("需普通股利润桥接及其他权益工具分配")
    changed = bool(set(tags) - {"STABLE", "STATISTICAL_SHIFT"})
    depth = signal["seasonal"].get("change_point") or (4 if changed else 12)
    if "BUSINESS_RESTRUCTURE" in tags:
        return stop("发生合并追溯，需同范围完整四季及重述桥接")
    sample = []
    for i, r in enumerate(fin[: min(depth, 12)]):
        if i and not adjacent(fin[i - 1], r):
            break
        if any(
            e["report_period"] == r["period"] and e["review_status"] != "APPROVED"
            for e in events
        ):
            break
        v = r.get(SALES + "_quarter")
        core = r.get("core_margin_quarter")
        growth = r.get(SALES + "_quarter_yoy")
        net = ratio(r.get("recurring_earnings_quarter"), v)
        if None in (core, growth, net) or r.get("source_discrepancy"):
            break
        sample.append((growth, core, net))
    if len(sample) < (2 if events else 3):
        return stop("变点或待审事项后可比季度不足")
    if not a.get("core_margin_ttm") or not a.get("recurring_earnings_ttm"):
        return stop("缺少滚动经营及扣非利润率")
    annual = a[SALES + "_ttm"]
    # Anchor at the observed full seasonal mix. For excluded impairment quarters
    # use clean-quarter margins only, never add pretax impairment to reported profit.
    current = a["core_margin_ttm"]
    base_net = (
        median(x[2] for x in sample) if events else a["recurring_earnings_ttm"] / annual
    )
    weights = [0.75**i for i in range(len(sample))]
    ewma = sum(x[2] * w for x, w in zip(sample, weights)) / sum(weights)
    half_life = 1
    rows = {}
    for case, stat in zip(CASES, (min, median, max)):
        growth, target, net = [stat(col) for col in zip(*sample)]
        years = rows[case] = []
        revenue = annual
        for year in range(1, 6):
            fade = exp(-log(2) * year / half_life)
            revenue *= 1 + growth * 2 * fade
            margin = target + (current - target) * fade
            earnings = revenue * (net + (base_net - net) * fade)
            path = dict(
                year=year,
                revenue=revenue,
                margin=margin,
                core=revenue * margin,
                costs=revenue * (1 - margin),
                earnings=earnings,
            )
            for key, field in (
                ("capex", "CONSTRUCT_LONG_ASSET_ttm"),
                ("cfo", "NETCASH_OPERATE_ttm"),
            ):
                ratios = [
                    ratio(r.get(field), r.get(SALES + "_ttm"))
                    for r in fin[: len(sample)]
                ]
                if None not in ratios:
                    reducer = (
                        (max if stat == min else min if stat == max else median)
                        if key == "capex"
                        else stat
                    )
                    path[key] = revenue * reducer(ratios)
            if "capex" in path and "cfo" in path:
                path["fcf"] = path["cfo"] - path["capex"]
            path["tax_rate"] = ratio(a.get("INCOME_TAX_ttm"), a.get("TOTAL_PROFIT_ttm"))
            if working(a) is not None:
                path["wc"] = working(a) * revenue / annual
            years.append(path)
    return dict(
        cases=rows,
        periods=[r["period"] for r in fin[: len(sample)]],
        half_life=half_life,
        ewma_margin=ewma,
        median_margin=median(x[2] for x in sample),
        sustainable_earnings=annual * base_net,
        forward_earnings=rows["BASE_CASE"][0]["earnings"],
        method="Post-change Median" if changed else "Historical Median",
        confidence="LOW",
    )
