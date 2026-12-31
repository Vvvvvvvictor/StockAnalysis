"""Supplementary research only. No changes to approved valuation selection."""

from statistics import median

from .operating import number, shift, sub


def positive(v):
    return number(v) and v > 0


def adjustment(op):
    # Limit the influence of correlated measures to one budget per group.
    groups = {
        "利润率": (15, "core_margin gross_margin net_margin nim_pct cost_income_pct"),
        "资本回报": (25, "roic incremental turnover ordinary_roe roa_pct rd_return"),
        "现金再投资": (
            20,
            "conversion fcf_conversion burden capex_sales owner_margin payout",
        ),
        "偿债与储备": (
            15,
            "net_ratio interest_cover net_leverage capital_pct coverage_pct npl_pct risk_coverage_pct",
        ),
        "增长持续性": (
            25,
            "sales_growth core_growth core_volatility profit_growth contract_ratio",
        ),
    }
    parts = {}
    for label, (weight, fields) in groups.items():
        values = [
            op["details"][k]["score"] for k in fields.split() if k in op["details"]
        ]
        if values:
            parts[label] = dict(weight=weight, score=sum(values) / len(values))
    total = sum(p["weight"] for p in parts.values())
    if not total:
        return None, parts
    for p in parts.values():
        z = p["score"] / 50 - 1
        p["contribution"] = z * (0.6 if z > 0 else 0.4) * p["weight"] / total
    return min(1.6, max(0.6, 1 + sum(p["contribution"] for p in parts.values()))), parts


def study(x, op, cfg, rate, history):
    sector = op["industry"]
    a = op["latest"]
    q = x["market_price"]
    shares = q.get("shares")
    rows = x["financial_metrics"]
    f = next((r for r in rows if r["period"] == a.get("period")), {})
    if not positive(shares):
        shares = f.get("TOTAL_SHARE")
    # One trailing period per year. Include losses, never select only profitable years.
    index = {r["period"]: r for r in rows}
    terms = []
    if f:
        for lag in (0, -4, -8):
            period = shift(f["period"], lag)
            if period not in index:
                break
            terms.append(index[period])
    field = "KCFJCXSYJLR_ttm"
    if not all(number(r.get(field)) for r in terms) or op["bank"]:
        field = "PARENTNETPROFIT_ttm"
    earnings = [r.get(field) for r in terms]
    valid = earnings and all(map(number, earnings)) and positive(shares)
    eps = median(earnings) / shares if valid else None
    if sector == "银行":
        # Deduct other capital claims via reported basic EPS.
        eps = f.get("eps_ttm")
        field = "eps_ttm"
        terms = terms[:1]
    factor, parts = adjustment(op)
    roe = f.get("roe_ttm")
    price = q.get("price")
    old = x["valuation_history"][-1]["base_value"]

    def operating_profit(key):
        if sector != "游戏":
            return a.get(key)
        same = {r["period"]: r for r in op.get("rows", []) if r["kind"] == "TTM"}
        if len(terms) != 3:
            return None
        values = [same.get(r["period"], {}).get(key) for r in terms]
        if all(map(number, values)):
            return median(values)

    models = {}
    for name, p in cfg["parameters"].items():
        if (name in ("银行", "券商")) != op["bank"]:
            continue
        beta, ke, wacc, g, _, ebit, ebitda = p[3:10]
        rf = rate.get("EMM00166466")
        if number(rf):
            ke = rf / 100 + beta * cfg["erp"]
        debt, market, tax, interest = (
            a.get(k) for k in ("debt", "market", "tax_rate", "FE_INTEREST_EXPENSE")
        )
        source = "行业假设" if wacc else "金融业不适用"
        if wacc and positive(market) and number(debt) and debt >= 0:
            if debt == 0:
                wacc, source = ke, "无融资负债"
            elif positive(interest) and number(tax) and 0 <= tax <= 1:
                wacc = (ke * market + interest * (1 - tax)) / (market + debt)
                source = "期末债务与市值加权，利息支出代理融资成本"
        pe = [b * factor for b in p[:3]] if factor is not None else []
        cases = {}

        def add(label, values, reason):
            ok = values and all(positive(v) for v in values)
            base = values[1] if ok else None
            cases[label] = dict(
                values=values if ok else [None] * 3,
                reason=None if ok else reason,
                mos=1 - price / base if base and positive(price) else None,
                delta=sub(base, old),
            )

        usable = positive(eps) and (sector != "游戏" or len(terms) == 3)
        add(
            "行业调整 PE",
            [v * eps for v in pe] if usable else [],
            "需有效调整因子和正的正常化每股收益，游戏还需连续三年同期记录",
        )

        def single(label, v, reason):
            cases[label] = dict(
                values=[None, v if positive(v) else None, None],
                reason=None if positive(v) else reason,
                mos=1 - price / v if positive(v) and positive(price) else None,
                delta=sub(v, old) if positive(v) else None,
            )

        justified = (
            (1 + g) * (1 - g / roe) / (ke - g)
            if positive(roe) and roe > g and ke > g
            else None
        )
        single(
            "基本面 PE",
            eps * justified if usable and justified else None,
            "需正常化盈利为正，权益回报率及股权成本均高于永续增长率",
        )
        if not op["bank"]:
            bridge = sub(market, a.get("ev"))

            def equity(ev):
                if positive(ev) and number(bridge) and positive(shares):
                    return (ev + bridge) / shares

            for label, key, multiple in [
                ("核心 EBIT 倍数", "core", ebit),
                ("核心 EBITDA 倍数", "core_da", ebitda),
            ]:
                profit = operating_profit(key)
                single(
                    label,
                    equity(profit * multiple) if positive(profit) else None,
                    "缺正核心利润、股本、资本桥或剩余股权非正",
                )
            r, n = operating_profit("roic"), operating_profit("nopat")
            ev = (
                n * (1 + g) * (1 - g / r) / (wacc - g)
                if positive(n) and positive(r) and r > g and wacc > g
                else None
            )
            single(
                "经营价值",
                equity(ev),
                "需正税后经营利润，资本回报率和资本成本高于增长率，且资本桥完整、股权为正",
            )
        models[name] = dict(
            pe=pe, ke=ke, wacc=wacc, source=source, cases=cases, justified=justified
        )
    return dict(
        sector=sector,
        business_model=op["business_model"],
        factor=factor,
        parts=parts,
        field=field,
        terms=[r["period"] for r in terms],
        eps=eps,
        roe=roe,
        rate=rate.get("period"),
        models=models,
        history=history.get(sector, {}),
        old=old,
        price=price,
        version=cfg["version"],
        date=cfg["date"],
        source=cfg["source"],
    )
