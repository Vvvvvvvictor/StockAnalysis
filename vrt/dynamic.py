"""Unapproved research scenarios. Never participate in model selection."""

import math
from collections import defaultdict

from .industry import positive
from .operating import number

# Only override a parent's sector for a distinct activity.
BUSINESS = {
    "商业及工业解决方案": "工业设备",
    "机器人业务": "工业自动化",
    "汽车电子业务": "汽车电子",
    "新能源汽车动力系统": "汽车电子",
    "电子及其他产品": "电子制造与AI服务器",
    "储能电池系统": "动力电池",
    "储能系统及元件类业务": "光伏逆变器与储能",
    "新能源及储能业务": "光伏逆变器与储能",
    "医美": "医美",
    "体外诊断类产品": "医疗耗材及诊断",
    "商业销售收入": "医药流通",
    "药品、器械批发及零售": "医药流通",
    "西药": "成熟化学制药",
    "广告及互联网推广服务": "广告媒体",
    "工业互联网及智能制造": "工业自动化",
}


def dcf(nopat, roic, wacc, terminal, growth, decay, years):
    if not all(map(number, (nopat, roic, wacc, terminal, growth, decay))) or not (
        nopat > 0 and roic > terminal >= 0 and wacc > terminal
    ):
        return
    ev = 0
    for t in range(1, years + 1):
        g = terminal + (growth - terminal) * decay ** (t - 1)
        nopat *= 1 + g
        ev += nopat * (1 - g / roic) / (1 + wacc) ** t
    return (
        ev
        + nopat
        * (1 + terminal)
        * (1 - terminal / roic)
        / (wacc - terminal)
        / (1 + wacc) ** years
    )


def multiple(cfg, sector, fits, roe, growth):
    p = cfg["parameters"][sector]
    board = cfg["boards"][sector]
    f = fits.get(board)
    if not f:
        return {
            "normal": p[1],
            "trend": 0,
            "individual": 0,
            "pe": p[1],
            "ev": p[8],
            "source": "人工回退",
        }
    a, b, c = f["params"]["huber"]
    normal = math.exp(a + b * f["roe"] + c * f["growth"])
    change = f["trend"]["3"] or 0
    r = max(-0.5, min(0.5, roe)) if number(roe) else f["roe"]
    # Attribute one growth term to the board and its residual to the company.
    trend = normal * math.expm1(c * change)
    residual = max(-1, min(1, growth)) - f["growth"] - change if number(growth) else 0
    individual = (normal + trend) * math.expm1(b * (r - f["roe"]) + c * residual)
    pe = normal + trend + individual
    return {
        "normal": normal,
        "trend": trend,
        "individual": individual,
        "pe": pe,
        "ev": p[8] * pe / p[1] if p[8] else None,
        "source": board + " · Huber 比例代理",
    }


def breakdown(rows, financials):
    by = defaultdict(list)
    for row in rows:
        period = row["REPORT_DATE"][:10]
        if (
            period in financials
            and row["MAINOP_TYPE"] in ("1", "2")
            and not row["ITEM_NAME"].startswith(("其中", "小计", "合计"))
        ):
            by[period, row["MAINOP_TYPE"]].append(row)
    for period, kind in sorted(by, reverse=True):
        items = by[period, kind]
        revenue = financials[period].get("TOTALOPERATEREVE")
        if not positive(revenue) or not all(
            number(i["MAIN_BUSINESS_INCOME"]) for i in items
        ):
            continue
        gap = sum(i["MAIN_BUSINESS_INCOME"] for i in items) / revenue - 1
        if abs(gap) > 0.03 or len({i["ITEM_NAME"] for i in items}) != len(items):
            continue
        previous = by.get((str(int(period[:4]) - 1) + period[4:], kind), [])
        prior = {r["ITEM_NAME"]: r["MAIN_BUSINESS_INCOME"] for r in previous}
        return period, gap, items, prior
    return None, None, [], {}


def allocate(items, prior, core):
    sales = sum(i["MAIN_BUSINESS_INCOME"] for i in items)
    gross = [i["MAIN_BUSINESS_RPOFIT"] for i in items]
    complete = all(map(number, gross)) and sum(gross) > 0
    for i, g in zip(items, gross):
        name = i["ITEM_NAME"]
        revenue = i["MAIN_BUSINESS_INCOME"]
        weight = revenue / sales
        profit = None
        if number(core):
            profit = core * weight
            if complete:
                profit = core * g / sum(gross)
        yield {
            "name": name,
            "sales": revenue,
            "cost": i["MAIN_BUSINESS_COST"],
            "gross": g,
            "weight": weight,
            "growth": revenue / prior[name] - 1 if positive(prior.get(name)) else None,
            "method": "按毛利贡献分摊合并差额"
            if complete
            else "缺可用毛利，按收入分摊",
            "profit": profit,
            "share": profit / core if profit is not None and core else None,
        }


def research(x, op, cfg, fit, source):
    study = x["industry_research"]
    sector = study["sector"]
    a = op["latest"]
    q = x["market_price"]
    day = x["generated_at"][:10]
    fits = fit["fits"] if fit and fit["asof"] <= day else {}
    financials = {
        r["period"]: r
        for r in x["financial_metrics"]
        if (r.get("published") or "9999") <= day
    }
    last = financials.get(a.get("period"), {})
    roe = last.get("ROEJQ")
    if number(roe):
        roe *= 0.12 / int(last["period"][5:7])
    growth = last.get("TOTALOPERATEREVE_yoy")
    whole = multiple(cfg, sector, fits, roe, growth)
    p = cfg["parameters"][sector]
    model = study["models"][sector]
    shares = q.get("shares")
    if not positive(shares):
        shares = last.get("TOTAL_SHARE")
    bridge = (
        a["market"] - a["ev"]
        if number(a.get("market")) and number(a.get("ev"))
        else None
    )
    board = fits.get(cfg["boards"][sector], {})
    ev = dcf(
        a.get("nopat"),
        a.get("roic"),
        model["wacc"],
        p[6],
        a.get("sales_growth"),
        board.get("decay", 0.5),
        p[7],
    )
    intrinsic = (
        (ev + bridge) / shares if ev and number(bridge) and positive(shares) else None
    )
    if op["bank"]:
        intrinsic = model["cases"]["基本面 PE"]["values"][1]
    if source.get("date", "") > day:
        source = {}
    period, gap, items, prior = breakdown(source.get("rows", []), financials)
    # Scale the observed mix to the current consolidated TTM, never annualize a half-year sum.
    core = None if op["bank"] else a.get("core")
    parts = list(allocate(items, prior, core))
    for part in parts:
        name = part["name"]
        anchor = BUSINESS.get(name, sector)
        if sector == "医药流通" and name == "制造业":
            anchor = "成熟化学制药"
        part.update(sector=anchor, mapped=name in BUSINESS or anchor != sector)
        part.update(multiple(cfg, anchor, fits, roe, part["growth"]))
        if number(part["profit"]):
            part["value"] = part["profit"] * part["ev"]
    reason = ""
    values = []
    if op["bank"]:
        reason = "金融业务采用股权口径"
    elif len(parts) < 2:
        reason = "缺两项可对平的产品或业务"
    elif not (positive(core) and number(bridge) and positive(shares)):
        reason = "缺正核心 EBIT、资本桥或股数"
    else:
        total = sum(i["value"] for i in parts)
        for i in parts:
            i["contribution"] = i["value"] / total if total else None
        for j in range(3):
            value = bridge
            for i in parts:
                ratios = cfg["parameters"][i["sector"]]
                value += (
                    i["value"] * ratios[j if i["value"] >= 0 else 2 - j] / ratios[1]
                )
            values.append(value / shares)
        if values[1] <= 0:
            reason = "分部合计股权非正"
            values = []
    path = "SOTP"
    if not values:
        path = "整公司行业 PE"
        if positive(study["eps"]):
            values = [study["eps"] * whole["pe"] * v / p[1] for v in p[:3]]
        else:
            path = "原 PE-TTM"
            cases = x["valuation_models"].get("pe_ttm", {}).get("cases", {})
            values = [
                cases.get(k, {}).get("value")
                for k in ("BEAR_CASE", "BASE_CASE", "BULL_CASE")
            ]
            if not values[1]:
                path += " 不可用"
    residual = values[0] if number(values[0]) and values[0] < 0 else None
    if residual is not None:
        values[0] = 0
    return {
        "shortfall": residual,
        "period": period,
        "gap": gap,
        "parts": parts,
        "values": values,
        "path": path,
        "reason": reason,
        "whole": whole,
        "intrinsic": intrinsic,
        "bridge": bridge,
        "shares": shares,
        "source": source.get("date"),
        "asof": fit.get("asof"),
        "decay": board.get("decay", 0.5),
        "core": core,
    }
