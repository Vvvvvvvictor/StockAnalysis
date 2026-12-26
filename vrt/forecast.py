"""Quarterly cost curves and explicit recovery paths. No valuation approval."""

from statistics import median

from .projects import parent_sotp

COSTS = ("OPERATE_COST", "SALE_EXPENSE", "MANAGE_EXPENSE", "RESEARCH_EXPENSE")
WC = ("ACCOUNTS_RECE", "INVENTORY", "PREPAYMENT", "ACCOUNTS_PAYABLE", "CONTRACT_LIAB")


def fit(points):
    # Constrained Theil-Sen on lag-weighted exposure. Residuals capture calendar season.
    if len(points) < 12:
        raise ValueError("不足 12 个有效训练季度")
    slopes = [
        (y - v) / (x - u)
        for i, (x, y, _) in enumerate(points)
        for u, v, _ in points[:i]
        if abs(x - u) > 0.05 * max(x, u)
    ]
    if len(slopes) < len(points):
        raise ValueError("收入变化不足，固定与变动成本不可识别")
    slope = min(1, max(0, median(slopes)))
    fixed = max(0, median(y - slope * x for x, y, _ in points))
    season = {
        q: median([y - fixed - slope * x for x, y, t in points if t == q] or [0])
        for q in ("Q1", "Q2", "Q3", "FY")
    }
    return dict(fixed=fixed, rate=slope, season=season)


def expense(model, x, q):
    return max(0, model["fixed"] + model["rate"] * x + model["season"][q])


def curve(rows, key):
    points = []
    for prev, r in zip(rows, rows[1:]):
        x = r.get("TOTALOPERATEREVE_quarter")
        lag = prev.get("TOTALOPERATEREVE_quarter")
        y = r.get(key + "_quarter")
        if x and lag and y is not None:
            points.append((0.75 * x + 0.25 * lag, y, r["quarter"]))
    if len(points) < 16:
        raise ValueError(key + " 单季样本不足")
    train = fit(points[:-4])
    error = sum(abs(expense(train, x, q) - y) for x, y, q in points[-4:])
    denom = sum(abs(y) for _, y, _ in points[-4:])
    if not denom:
        raise ValueError("缺少非零费用样本")
    return dict(fit(points), wape=error / denom, n=len(points))


def forecast(data, config, recovery):
    f = data["metrics"]
    if not f or data["bank"] or data.get("broker"):
        return dict(reason="无可用工业企业样本")
    a = f[0]
    if recovery and recovery["period"] != a["period"]:
        recovery = None
    if data["regime"]["status"] == "STRUCTURAL_CHANGE" and not recovery:
        return dict(reason="结构变化，需重估销售路径")
    try:
        rows = list(reversed(f[:25]))
        if any(
            (int(y["period"][:4]) - int(x["period"][:4])) * 12
            + int(y["period"][5:7])
            - int(x["period"][5:7])
            != 3
            for x, y in zip(rows, rows[1:])
        ):
            raise ValueError("季度不连续")
        curves = {k: curve(rows, k) for k in COSTS}
        sales = a["TOTALOPERATEREVE_ttm"]
        if sales <= 0:
            raise ValueError("收入非正")
        missing = [k for k in WC if a.get(k) is None]
        if missing:
            raise ValueError("营运资本缺少 " + ", ".join(missing))
        wc = sum(a[k] * (1 if i < 3 else -1) for i, k in enumerate(WC))
        if a.get("NOTE_RECE") is not None:
            wc += a["NOTE_RECE"]
        fy = next(r for r in f if r["quarter"] == "FY")
        if any(
            fy.get(k) is None
            for k in ("FA_IR_DEPR", "IA_AMORTIZE", "INCOME_TAX", "TOTAL_PROFIT")
        ):
            raise ValueError("年度折旧、摊销或税额缺失")
        tax = fy["INCOME_TAX"] / fy["TOTAL_PROFIT"]
        if not 0 <= tax < 1:
            raise ValueError("年度税率失效")
        capex = a["CONSTRUCT_LONG_ASSET_ttm"] / sales
        depreciation = (fy["FA_IR_DEPR"] + fy["IA_AMORTIZE"]) / fy["TOTALOPERATEREVE"]
        lease = (
            next(iter(data["annual_filings"]), {})
            .get("consolidated", {})
            .get("lease_principal_and_interest")
        )
        if lease is not None:
            depreciation += (fy["USERIGHT_ASSET_AMORTIZE"] - lease) / fy[
                "TOTALOPERATEREVE"
            ]
        if sum(m["rate"] for m in curves.values()) >= 1 and not recovery:
            raise ValueError("变动成本合计超出收入，须审核经营路径")
        poor = max(m["wape"] for m in curves.values()) > 0.35
        cases = {}
        for name, case in config["scenarios"].items():
            schedule = cases[name] = []
            last = a["TOTALOPERATEREVE_quarter"]
            previous = wc
            for i in range(1, 6):
                revenue = sales * (
                    recovery[name][i - 1] if recovery else (1 + case["growth"]) ** i
                )
                costs = {k: 0 for k in curves}
                for q in list(reversed(f[:4])):
                    amount = (
                        revenue / 4
                        if recovery
                        else revenue * q["TOTALOPERATEREVE_quarter"] / sales
                    )
                    for k, m in curves.items():
                        cost = expense(m, 0.75 * amount + 0.25 * last, q["quarter"])
                        if recovery and k != "OPERATE_COST":
                            cost = max(cost, a[k + "_quarter"] * (0.9 ** (i - 1)))
                        costs[k] += cost
                    last = amount
                # Retain observed operating losses. No investment or disposal income.
                burdens = 0
                for k, sign in (
                    ("OPERATE_TAX_ADD", 1),
                    ("CREDIT_IMPAIRMENT_INCOME", -1),
                    ("ASSET_IMPAIRMENT_INCOME", -1),
                ):
                    value = a.get(k)
                    if value is not None:
                        burdens += (
                            max(0, value * sign) * revenue / a["TOTALOPERATEREVE"]
                        )
                operating = revenue - sum(costs.values()) - burdens
                profit = operating - max(operating, 0) * tax
                required = revenue * wc / sales
                investment = required - previous
                previous = required
                maintenance = revenue * capex
                cash = profit + revenue * depreciation - investment
                schedule.append(
                    dict(
                        year=i,
                        revenue=revenue,
                        **costs,
                        other_operating_cost=burdens,
                        operating=operating,
                        profit=profit,
                        working_capital=required,
                        delta_wc=investment,
                        maintenance_proxy=maintenance,
                        cash_proxy=cash,
                        fcf=cash - maintenance,
                    )
                )
        return dict(
            status="UNCALIBRATED",
            confidence="LOW" if poor or recovery else "UNVERIFIED",
            curves=curves,
            cases=cases,
            tax_proxy=tax,
            lease_payment=lease,
            recovery=recovery,
        )
    except (ValueError, TypeError, KeyError, StopIteration, ArithmeticError) as exc:
        return dict(reason="经营预测缺项或拟合失败 " + str(exc))


def segment(data, projection):
    p = projection.get("recovery")
    if not p or "stake" not in p:
        return {}
    annual = next(iter(data["annual_filings"]), {})
    if annual.get("period") != "2025-12-31" or annual["reconciliation"]["conflicts"]:
        return dict(reason="未核对母公司报表")
    parent = annual["parent"]
    if not {"equity", "dayin_cost"} <= parent.keys():
        return dict(reason="缺少母公司分部投资成本")
    if not data["metrics"][0].get("TOTAL_SHARE"):
        return dict(reason="缺少最新股本")
    stake = p["stake"]
    # Asset reference holds other subsidiaries at parent carrying cost.
    other = parent["equity"] - parent["dayin_cost"]
    subsidiary = p["subsidiary_equity"]
    fy = next((r for r in data["metrics"] if r["period"] == annual["period"]), {})
    if (
        not fy.get("TOTALOPERATEREVE")
        or fy.get("TOTAL_SHARE") != data["metrics"][0]["TOTAL_SHARE"]
    ):
        return dict(reason="分部基期收入或股本未核对")
    if (
        abs(p["subsidiary_assets"] - p["subsidiary_liabilities"] - subsidiary) > 0.01
        or not 0 < stake <= 1
    ):
        raise ValueError("分部权益不符")
    fraction = p["subsidiary_sales"] / fy["TOTALOPERATEREVE"]
    scenarios = {}
    for name, schedule in projection["cases"].items():
        rows = scenarios[name] = []
        for r in schedule:
            distributable = max(0, min(r["profit"], r["fcf"])) * fraction
            upstream = distributable * p["upstream_payout"] * stake
            rows.append(
                dict(
                    year=r["year"],
                    subsidiary_profit_proxy=r["profit"] * fraction,
                    upstream=upstream,
                    ordinary_dividend_ceiling=upstream * p["shareholder_payout"],
                )
            )
    return dict(
        status="UNCALIBRATED",
        period=annual["period"],
        stake=stake,
        subsidiary_equity=subsidiary,
        attributable=subsidiary * stake,
        parent_other=other,
        book_sotp=(other + stake * subsidiary) / data["metrics"][0]["TOTAL_SHARE"],
        independent_sotp=parent_sotp(
            [dict(stake=stake, equity=subsidiary, source=annual["url"])],
            **p["parent_bridge"],
        )
        / data["metrics"][0]["TOTAL_SHARE"]
        if p.get("parent_bridge")
        else None,
        cases=scenarios,
    )
