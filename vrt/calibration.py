"""Descriptive estimates do not validate economic assumptions."""

from math import isfinite
from statistics import median

REQUIRED = "value uncertainty estimation_method sample_period data_sources estimated_at validation_status model_version".split()


def resolve(key, company, industry, market, example, as_of):
    for scope, group in (
        ("company", company),
        ("industry", industry),
        ("market", market),
    ):
        p = group.get(key)
        if not p or p.get("validation_status") != "VALIDATED":
            continue
        if (
            set(REQUIRED) - p.keys()
            or not p["data_sources"]
            or not isfinite(p["value"])
            or p["uncertainty"] is None
        ):
            raise ValueError("missing calibration evidence")
        if p["estimated_at"] <= as_of:
            return dict(p, scope=scope)
    return example


def calibrate(c, data, cfg, at):
    symbol = c["symbol"]
    f = data["metrics"]
    ic = cfg["industry_parameters"]
    cc = cfg["company_parameters"]
    example = ic["examples"].get(c["type"], {})
    params = {}
    latest = next(iter(f), {})
    annual = [r for r in f if r["quarter"] == "FY"][:5]
    start = annual[-1]["period"] if annual else None
    stop = latest.get("period")

    def add(k, v, method="业务类型示例", sources=None, uncertainty=None):
        sample = dict(
            value=v,
            uncertainty=uncertainty,
            estimation_method=method,
            sample_period=[start, stop] if sources else None,
            data_sources=sources or ["config/industry_parameters.yaml"],
            estimated_at=at,
            validation_status="UNCALIBRATED",
            model_version="3.0",
            scope="estimate" if sources else "example",
        )
        p = resolve(
            k,
            cc["verified"].get(symbol, {}),
            ic["verified"].get(c["industry"], {}),
            ic["market"],
            sample,
            at,
        )
        params[k] = p
        return p["value"]

    structural = data["regime"]["status"] == "STRUCTURAL_CHANGE"

    def trailing(key):
        return (
            [r[key] for r in annual if r.get(key) is not None] if not structural else []
        )

    def estimate(name, values, method, sources):
        v = median(values) if values else None
        return add(
            name,
            v,
            method,
            sources,
            median(abs(x - v) for x in values) if len(values) > 1 else None,
        )

    roe_history = [v / 100 for v in trailing("ROEJQ")]
    current = latest.get("ROEJQ")
    if current is not None:
        current = current * 0.12 / int(stop[5:7])
    if current is not None and not structural:
        roe_history = roe_history[:3] + [current]
    roe = estimate(
        "roe",
        roe_history,
        "最新年化 ROE 为锚，向近三年中位数收敛 30%",
        ["financial_ratios"],
    )
    if (
        current is not None
        and len(roe_history) >= 4
        and params["roe"]["scope"] == "estimate"
    ):
        roe = params["roe"]["value"] = 0.7 * current + 0.3 * median(roe_history[:3])
    estimate(
        "roic",
        trailing("roic_ttm"),
        "年度中位数",
        ["income_details", "balance_details", "cash_details"],
    )
    estimate(
        "margin",
        trailing("operating_margin"),
        "年度营业利润率中位数",
        ["income_statements"],
    )
    peers = next(iter(data["industry_metrics"]), {})
    growths = trailing("TOTALOPERATEREVE_yoy")
    peer = peers.get("median_yoy", {}).get("TOI_RATIO")
    if not structural and peer is not None and peers["period"] == stop:
        growths += [peer / 100] * max(1, len(growths))
    if growths:
        estimate(
            "growth",
            growths,
            "历史年度和当期同行营收同比等组权重中位数",
            ["financial_ratios", peers] if peers else ["financial_ratios"],
        )
    else:
        add("growth", None if structural else example.get("growth"))
    macro = next(iter(data["macro_data"]), {})
    rf = macro.get("EMM00166466")
    if rf is not None and "ke" in example:
        ke = add(
            "ke",
            rf / 100 + example["ke"] - 0.02,
            "国债十年期 + 类型示例风险溢价（示例 Ke 减 2%）",
            [macro, "industry_parameters.yaml"],
        )
    else:
        ke = add("ke", example.get("ke"))
    debt = latest.get("net_debt")
    capital = latest.get("TOTAL_EQUITY")
    interest = latest.get("FE_INTEREST_EXPENSE_ttm")
    tax = latest.get("INCOME_TAX_ttm")
    pretax = latest.get("TOTAL_PROFIT_ttm")
    if debt is not None:
        debt += latest["END_CCE"]
    if (
        ke
        and debt
        and debt > 0
        and capital
        and capital > 0
        and interest is not None
        and pretax
        and tax is not None
        and 0 <= tax / pretax < 1
    ):
        add(
            "wacc",
            (capital * ke + interest * (1 - tax / pretax)) / (capital + debt),
            "期末账面权重，TTM 利息及有效税率近似",
            ["ke", "income_details", "balance_details"],
        )
    else:
        add("wacc", example.get("wacc"))
    add("g", example.get("g"))
    ratios = []
    for row in annual:
        dividends = [
            a["PRETAX_BONUS_RMB"]
            for a in data["dividends"]
            if a.get("EX_DIVIDEND_DATE")
            and a["EX_DIVIDEND_DATE"][:10] <= at[:10]
            and a["period"][:4] == row["period"][:4]
            and a.get("PRETAX_BONUS_RMB")
        ]
        if dividends and (row.get("EPSJB") or 0) > 0:
            ratios.append(sum(dividends) / 10 / row["EPSJB"])
    if len(ratios) >= 3 and not structural:
        estimate(
            "payout",
            ratios,
            "除息年度样本 DPS/EPS 中位数，待支付能力核实",
            ["dividends", "financial_ratios"],
        )
    else:
        add("payout", None if structural else example.get("payout"))
    ke, g = params["ke"]["value"], params["g"]["value"]
    pb = pe = None
    if None not in (roe, ke, g) and min(ke, roe) > g >= 0:
        pb = (roe - g) / (ke - g)
        pe = pb / roe
    add("pb", pb, "(ROE−g)/(Ke−g)", ["roe", "ke", "g"])
    add("pe", pe, "PB/ROE，稳定期隐含分配率 1−g/ROE", ["pb", "roe"])
    scenarios = cfg["valuation_models"]["scenarios"]
    cases = {}
    for name, base in scenarios.items():
        case = cases[name] = dict(base)
        for key in ("ke", "wacc", "growth", "g", "pe"):
            v = params[key]["value"]
            if v is not None:
                case[key] = (
                    v + (base[key] - scenarios["BASE_CASE"][key])
                    if key != "pe"
                    else v * base[key] / scenarios["BASE_CASE"][key]
                )
    basis = (
        params["pe"]["estimation_method"]
        if params["pe"]["value"] is not None
        else "valuation_models 通用示例倍数，缺少可靠的行业校准"
    )
    return params, dict(
        cfg["valuation_models"], scenarios=cases, long_roe=roe, pe_basis=basis
    )
