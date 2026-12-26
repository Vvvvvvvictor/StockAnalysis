"""Enterprise-level sensitivities, kept separate from per-share valuation."""

from .outlook import CASES


def asset_flow(project, year):
    """MW, hours and CNY/kWh for generators, traffic and tariffs for concessions."""
    state = project["state"]
    if state == "planned":
        raise ValueError("拟建项目须单列，不能进入已批准投资")
    if state not in ("operating", "construction"):
        raise ValueError("项目阶段未知")
    start = project["commission"]
    p = project["schedule"][year]
    if year < start or year >= start + project["life"]:
        return -p["expansion"] - p["closure"]
    volume = (
        p["traffic"]
        if project["kind"] == "road"
        else project["mw"] * 1000 * p["hours"] * p["grid_fraction"]
    )
    operating = (
        volume * (p["price"] - p["variable_cost"]) - p["fixed_cost"] - p["depreciation"]
    )
    return (
        operating
        - max(0, operating) * p["tax"]
        + p["depreciation"]
        - p["maintenance"]
        - p["expansion"]
        - p["delta_wc"]
    )


def parent_sotp(parts, other_assets, net_cash, cost_pv, other_liabilities):
    if not parts or any(not 0 < p["stake"] <= 1 or not p["source"] for p in parts):
        raise ValueError("缺少分部持股或独立权益依据")
    return (
        sum(p["stake"] * p["equity"] for p in parts)
        + other_assets
        + net_cash
        - cost_pv
        - other_liabilities
    )


def core_flows(years, fin):
    # Reinvest observed working capital and retain both recurring loss burdens.
    from .outlook import working

    a = fin[0]
    fy = next((r for r in fin if r["period"].endswith("12-31")), {})
    previous = working(a)
    if previous is None or not fy.get("TOTALOPERATEREVE"):
        return
    amort = [
        fy.get(k) for k in ("FA_IR_DEPR", "IA_AMORTIZE", "USERIGHT_ASSET_AMORTIZE")
    ]
    losses = [
        a.get(k)
        for k in ("CREDIT_IMPAIRMENT_INCOME_ttm", "ASSET_IMPAIRMENT_INCOME_ttm")
    ]
    if None in amort + losses:
        return
    charge = sum(min(0, v) for v in losses) / a["TOTALOPERATEREVE_ttm"]
    flows = []
    for y in years:
        rate = y["tax_rate"]
        if rate is None or not 0 <= rate < 1 or "capex" not in y:
            return
        profit = y["core"] + charge * y["revenue"]
        depreciation = sum(amort) * y["revenue"] / fy["TOTALOPERATEREVE"]
        flows.append(
            profit
            - max(0, profit) * rate
            + depreciation
            - y["capex"]
            - (y["wc"] - previous)
        )
        previous = y["wc"]
    return flows


def enterprise(operations, outlook, facts, config, fin):
    recovery = operations.get("recovery")
    result = {}
    if facts.get("capacity"):
        if not facts.get("projects"):
            return dict(
                reason="缺分项目上网电价、投产及寿命表、维护与扩建支出，不能将总投资永久化"
            )
    elif not recovery and not outlook.get("cases"):
        return dict(reason="缺少经营路径")
    for name in CASES:
        p = config["scenarios"][name]
        rate = p.get("wacc")
        if not rate or rate <= 0:
            return dict(reason="缺少有效 WACC")
        if facts.get("projects"):
            flows = [
                sum(asset_flow(project, i) for project in facts["projects"][name])
                for i in range(5)
            ]
            basis = "项目税后经营现金流，建设支出单扣"
        elif recovery:
            flows = [y["fcf"] for y in operations["cases"][name]]
            basis = "恢复路径税后经营贡献加折旧摊销减营运资本增量与购建支出"
            if operations.get("lease_payment") is not None:
                basis += "，还原使用权折旧后扣租赁本息，租债不再扣除"
        else:
            # Direct cash spread includes tax shields. It is not unlevered FCFF.
            years = outlook["cases"][name]
            if not all("fcf" in y for y in years):
                return dict(reason="经营现金或购建支出序列不完整")
            flows = core_flows(years, fin)
            if flows:
                basis = "FCFF 情景 · 经营贡献保留信用与资产减值，按滚动税率扣税，加年度折旧摊销强度，减购建与周转占用增量。租赁视作融资，权益桥须扣租债"
            else:
                flows = [y["fcf"] for y in years]
                basis = "经营现金减购建支出，税盾及利息收现未剔除，仅为现金压力测试"
        result[name] = dict(
            flows=flows,
            wacc=rate,
            pv5=sum(cf / (1 + rate) ** i for i, cf in enumerate(flows, 1)),
        )
    return dict(
        cases=result,
        basis=basis,
        reason="五年现值不含终值，增量 ROIC、再投资率与权益桥待核，不折算股价",
    )
