"""Pure calculators. Rates in decimals, cash and shares in base units."""

from math import isfinite
from statistics import median

from .attribution import DIRECT, INDIRECT, PROFIT
from .readiness import current, dependencies, forecasts
from .registry import classify

VERSION = "3.2"
FORMULA = {
    "rim": "(普通股权益 + 五年剩余收益现值 + 终值现值) / 普通股股数 · 与资本约束 DDM 交叉验证",
    "dividend_reference": "近三年已除息 DPS 中位数按情景增长，折现五年股息及终值（支付能力未复核）",
    "fcff": "（企业自由现金流现值合计 + 终值现值 − 净债务 + 非经营资产 − 少数股东权益 − 应付股利调整）/ 股数",
    "fcfe": "（股权自由现金流现值合计 + 终值现值）/ 股数",
    "ddm": "每股股利现值合计 + 终值现值",
    "pb_roe": "每股净资产 ×（长期净资产收益率 − 永续增长率）/（股权成本 − 永续增长率）",
    "forward_pe": "预测每股收益 × 情景市盈率",
    "normalized_pe": "常态每股收益 × 情景市盈率",
    "historical_pe": "TTM EPS × 历史 PE 分位",
    "pe_ttm": "滚动每股收益 × 情景市盈率",
    "sotp": "（持股权益之和 + 资产 − 债务 − 剩余少数股东权益）×（1 − 折价率）/ 股数",
}


def positive(x):
    if x is None or not isfinite(x) or x <= 0:
        raise ValueError("需要正值")
    return x


def discounted(
    flow: float, r: float, g: float, growth: list, exit_multiple=None
) -> dict:
    positive(flow)
    positive(r)
    if exit_multiple is None and (r <= g or g <= -1):
        raise ValueError("要求 -1 < g < 贴现率")
    schedule = []
    for i, v in enumerate(growth, 1):
        flow *= positive(1 + v)
        discount = (1 + r) ** -i
        schedule.append(dict(year=i, flow=flow, discount=discount, pv=flow * discount))
    tv = flow * (
        positive(exit_multiple) if exit_multiple is not None else (1 + g) / (r - g)
    )
    pv = tv / (1 + r) ** len(schedule)
    return dict(
        schedule=schedule,
        terminal=tv,
        pv_terminal=pv,
        total=pv + sum(x["pv"] for x in schedule),
    )


def calculate(model: str, p: dict) -> dict:
    out = {}
    if model in ("fcff", "fcfe", "ddm", "dividend_reference"):
        if model == "ddm" and p.get("parent_verified") is not True:
            raise ValueError("母公司支付能力未核实")
        rate = p["wacc" if model == "fcff" else "ke"]
        out = discounted(
            p[model],
            rate,
            p["g"],
            p.get("stages", [p["growth"]] * 5),
            p.get("exit_multiple"),
        )
        value = out["total"]
        if model == "fcff":
            out["enterprise"] = value
            value += (
                p["non_operating"]
                - p["net_debt"]
                - p["minority"]
                - p.get("dividends_payable", 0)
            )
        if model not in ("ddm", "dividend_reference"):
            out["equity"] = value
            value /= positive(p["shares"])
    elif model in ("forward_pe", "normalized_pe", "historical_pe", "pe_ttm"):
        key = "forward_eps" if model == "forward_pe" else "cycle_eps"
        if model == "forward_pe" and key not in p:
            eps = positive(p["eps"]) * positive(1 + p["growth"])
        else:
            eps = p[key]
        value = positive(eps) * positive(p["pe"])
        out[key] = eps
    elif model == "pb_roe":
        if not 0 <= p["g"] < p["ke"]:
            raise ValueError("要求 0 ≤ g < Ke")
        out["justified_pb"] = positive(p["roe"] - p["g"]) / (p["ke"] - p["g"])
        value = positive(p["bps"]) * out["justified_pb"]
    elif model == "sotp":
        if not p["parts"] or not 0 <= p["discount"] < 1:
            raise ValueError("分部或折价不合法")
        for a in p["parts"]:
            if not 0 < a["stake"] <= 1 or not a["source"]:
                raise ValueError("持股比例或来源缺失")
        out["parts_value"] = sum(a["stake"] * a["equity"] for a in p["parts"])
        value = (
            (out["parts_value"] + p["assets"] - p["debt"] - p["minority"])
            * (1 - p["discount"])
            / positive(p["shares"])
        )
    else:
        raise ValueError("NOT_SUPPORTED")
    return dict(out, value=positive(value))


def reverse(model, p, price):
    lo, hi = -0.8, 1.0

    def total(growth):
        q = dict(p, stages=[growth] * len(p.get("stages", [0] * 5)))
        d = discounted(
            q[model],
            q["wacc" if model == "fcff" else "ke"],
            q["g"],
            q["stages"],
            q.get("exit_multiple"),
        )
        return (
            d["total"]
            + (
                q["non_operating"]
                - q["net_debt"]
                - q["minority"]
                - q.get("dividends_payable", 0)
                if model == "fcff"
                else 0
            )
        ) / positive(q["shares"])

    if (
        price is None
        or price <= 0
        or not total(lo) <= price <= total(hi)
        or total(lo) == total(hi)
    ):
        return "NO_SOLUTION"
    for _ in range(70):
        mid = (lo + hi) / 2
        if total(mid) < price:
            lo = mid
        else:
            hi = mid
    return mid


def scan(model, p, x, xs, y=None, ys=(None,)):
    def cell(a, b):
        q = {**p, x: a}
        if y:
            q[y] = b
        try:
            return calculate(model, q)["value"]
        except (ValueError, ArithmeticError):
            return None

    return dict(
        x=x, xs=xs, y=y, ys=list(ys), values=[[cell(a, b) for a in xs] for b in ys]
    )


FLOWS = """TOTALOPERATEREVE OPERATE_PROFIT NETPROFIT net_profit PARENTNETPROFIT KCFJCXSYJLR NETCASH_OPERATE CONSTRUCT_LONG_ASSET FE_INTEREST_EXPENSE FE_INTEREST_INCOME TOTAL_PROFIT INCOME_TAX MLR PAY_STAFF_CASH CCE_ADD NETCASH_FINANCE NETCASH_INVEST RATE_CHANGE_EFFECT INVEST_JOINT_INCOME ASSET_IMPAIRMENT_LOSS CREDIT_IMPAIRMENT_LOSS INTEREST_NI FEE_COMMISSION_NI BUSINESS_MANAGE_EXPENSE RECEIVE_LOAN_CASH PAY_DEBT_CASH SUBSIDIARY_PAY_DIVIDEND RECEIVE_INVEST_INCOME ASSIGN_DIVIDEND_PORFIT PAY_OTHER_FINANCE""".split()
FLOWS = sorted(
    set(FLOWS)
    | {k.lstrip("-") for k in (PROFIT + " " + DIRECT + " " + INDIRECT).split()}
)


def rolling(periods, bank):
    for d, r in periods.items():
        r["quarter"] = {"03-31": "Q1", "06-30": "Q2", "09-30": "Q3", "12-31": "FY"}[
            d[5:]
        ]
        r["published"] = r.get("notice", r["published"])
        debt = [
            "SHORT_LOAN",
            "LONG_LOAN",
            "BOND_PAYABLE",
            "LEASE_LIAB",
            "NONCURRENT_LIAB_1YEAR",
        ]
        if not bank and all(
            r.get(k) is not None for k in debt + ["END_CCE", "TOTAL_EQUITY"]
        ):
            r["net_debt"] = sum(r[k] for k in debt) - r["END_CCE"]
            r["capital"] = r["TOTAL_EQUITY"] + r["net_debt"]
    for d, r in periods.items():
        prior = periods.get(str(int(d[:4]) - 1) + d[4:], {})
        for key in [
            "TOTALOPERATEREVE",
            "PARENTNETPROFIT",
            "KCFJCXSYJLR",
            "NETCASH_OPERATE",
            "fcf",
            "INVENTORY",
            "ACCOUNTS_RECE",
        ]:
            for suffix in ["", "_quarter", "_ttm"]:
                k = key + suffix
                if r.get(k) is not None and (prior.get(k) or 0) > 0:
                    r[k + "_yoy"] = r[k] / prior[k] - 1
        for k, v in [("MLR", "gross"), ("OPERATE_PROFIT", "operating_margin")]:
            if r.get(k + "_ttm") is not None and r.get("TOTALOPERATEREVE_ttm"):
                r[v + "_ttm"] = r[k + "_ttm"] / r["TOTALOPERATEREVE_ttm"]
        earnings = r.get("PARENTNETPROFIT_ttm")
        if earnings is not None:
            if all((a.get("TOTAL_PARENT_EQUITY") or 0) > 0 for a in (prior, r)):
                r["roe_ttm"] = (
                    2
                    * earnings
                    / (prior["TOTAL_PARENT_EQUITY"] + r["TOTAL_PARENT_EQUITY"])
                )
            if (
                not bank
                and (r.get("TOTAL_SHARE") or 0) > 0
                and not r.get("OTHER_EQUITY_TOOL")
            ):
                r["normalized_eps_ttm"] = r["current_share_eps_ttm"] = (
                    earnings / r["TOTAL_SHARE"]
                )
        # EPS is not an additive flow. Only combine disclosed EPS on a stable share basis.
        window = [
            a for t, a in periods.items() if str(int(d[:4]) - 1) + d[4:] <= t <= d
        ]
        fy = periods.get(str(int(d[:4]) - 1) + "-12-31", {})
        if r["quarter"] == "FY" and r.get("EPSJB") is not None:
            r.update(eps_ttm=r["EPSJB"], eps_basis="FY reported")
        elif (
            len(window) == 5
            and r.get("TOTAL_SHARE")
            and all(a.get("TOTAL_SHARE") == r["TOTAL_SHARE"] for a in window)
            and all(a.get("EPSJB") is not None for a in (r, fy, prior))
        ):
            r.update(
                eps_ttm=r["EPSJB"] + fy["EPSJB"] - prior["EPSJB"],
                eps_basis="stable shares · rounded EPS estimate",
            )
        if (
            not bank
            and (r.get("TOTAL_PROFIT_ttm") or 0) > 0
            and r.get("INCOME_TAX_ttm") is not None
            and r.get("FE_INTEREST_EXPENSE_ttm") is not None
        ):
            tax = r["INCOME_TAX_ttm"] / r["TOTAL_PROFIT_ttm"]
            if 0 <= tax < 1:
                r["nopat"] = (r["TOTAL_PROFIT_ttm"] + r["FE_INTEREST_EXPENSE_ttm"]) * (
                    1 - tax
                )
                if all((a.get("capital") or 0) > 0 for a in (r, prior)):
                    r["roic_ttm"] = 2 * r["nopat"] / (r["capital"] + prior["capital"])
        if r.get("weighted_shares_ttm") and r.get("ordinary_earnings_ttm") is not None:
            r.update(
                eps_ttm=r["ordinary_earnings_ttm"] / positive(r["weighted_shares_ttm"]),
                eps_basis="reviewed weighted shares",
            )
        if bank:
            continue
        if r.get("fcf_ttm") is not None:
            r["fcff_ttm"] = r["fcfe_ttm"] = None
            # Require reviewed TTM adjustments. Interest paid is financing cash flow.
            if all(
                r.get(k) is not None
                for k in ["shield_ttm", "cash_interest_after_tax_ttm"]
            ):
                r["fcff_ttm"] = (
                    r["fcf_ttm"] - r["shield_ttm"] - r["cash_interest_after_tax_ttm"]
                )
            if all(
                r.get(k) is not None
                for k in [
                    "net_financing_ttm",
                    "interest_paid_ttm",
                    "minority_claim_ttm",
                ]
            ):
                r["fcfe_ttm"] = (
                    r["fcf_ttm"]
                    + r["net_financing_ttm"]
                    - r["interest_paid_ttm"]
                    - r["minority_claim_ttm"]
                )


def metrics(data: dict) -> list:
    periods = {}
    for k in (
        "financial_ratios",
        "balance_sheets",
        "income_statements",
        "cash_flow_statements",
        "income_details",
        "cash_details",
        "balance_details",
    ):
        for r in data.get(k, []):
            a = periods.setdefault(r["period"], {"period": r["period"]})
            a.update({key: v for key, v in r.items() if key.isupper()})
            if k == "financial_ratios":
                a["notice"] = r["published"]
            a["published"] = max(a.get("published", ""), r["published"])

    for r in periods.values():
        for target, source in [
            ("PARENTNETPROFIT", "PARENT_NETPROFIT"),
            ("TOTALOPERATEREVE", "TOTAL_OPERATE_INCOME"),
            ("KCFJCXSYJLR", "DEDUCT_PARENT_NETPROFIT"),
        ]:
            if r.get(target) is None and r.get(source) is not None:
                r[target] = r[source]
                r.setdefault("derived", {})[target] = dict(
                    formula="identity-v1", dataset="income_statements", inputs=[source]
                )
    for f in data.get("annual_filings", []):
        if f["period"] in periods and "credit_addback" in f["consolidated"]:
            periods[f["period"]]["credit_addback"] = f["consolidated"]["credit_addback"]

    def ratio(a, b):
        return a / b if a is not None and b else None

    for d, r in periods.items():

        def diff(x, y):
            return (
                r[x] - r[y] if r.get(x) is not None and r.get(y) is not None else None
            )

        r["current_ratio"] = ratio(
            r.get("TOTAL_CURRENT_ASSETS"), r.get("TOTAL_CURRENT_LIAB")
        )
        r["net_borrowing_cash"] = diff("RECEIVE_LOAN_CASH", "PAY_DEBT_CASH")
        if (
            r.get("FE_INTEREST_EXPENSE") is not None
            and r["FE_INTEREST_EXPENSE"] > 0
            and r.get("TOTAL_PROFIT") is not None
        ):
            r["interest_coverage"] = 1 + r["TOTAL_PROFIT"] / r["FE_INTEREST_EXPENSE"]
        r["fcf"] = diff("NETCASH_OPERATE", "CONSTRUCT_LONG_ASSET")
        r["latest_source_date"] = r["published"]
        r["nonrecurring"] = diff("PARENTNETPROFIT", "KCFJCXSYJLR")
        r["operating_margin"] = ratio(
            r.get("OPERATE_PROFIT"), r.get("TOTALOPERATEREVE")
        )
        r["liabilities_equity"] = ratio(
            r.get("TOTAL_LIABILITIES"), r.get("TOTAL_EQUITY")
        )
        if (
            r.get("PARENTNETPROFIT") is not None
            and r.get("TOTALOPERATEREVE")
            and r.get("PARENT_NETPROFIT") is not None
        ):
            r["source_discrepancy"] = abs(
                r["PARENTNETPROFIT"] - r["PARENT_NETPROFIT"]
            ) > max(1, abs(r["PARENTNETPROFIT"]) * 1e-6)
        if r.get("TOTAL_PROFIT") is not None and r.get("INCOME_TAX") is not None:
            r["net_profit"] = diff("TOTAL_PROFIT", "INCOME_TAX")
            r["cash_conversion"] = ratio(r.get("NETCASH_OPERATE"), r["net_profit"])
        for n in [1, 3, 5]:
            old = periods.get(str(int(d[:4]) - n) + d[4:], {})
            for f in ("TOTALOPERATEREVE", "PARENTNETPROFIT", "TOTAL_SHARE"):
                if (r.get(f) or 0) > 0 and (old.get(f) or 0) > 0:
                    r[f + "_cagr" + str(n)] = (r[f] / old[f]) ** (1 / n) - 1
        for f in FLOWS:
            prev = str(int(d[:4]) - 1)
            fy = periods.get(prev + "-12-31", {})
            prior = periods.get(prev + d[4:], {})
            if r.get(f) is None:
                continue
            if d.endswith("12-31"):
                r[f + "_ttm"] = r.get(f)
            elif all(a.get(f) is not None for a in [r, fy, prior]):
                r[f + "_ttm"] = r[f] + fy[f] - prior[f]
    # Flows are cumulative YTD. Require the immediately preceding quarter in this FY.
    offsets = {"03-31": None, "06-30": "03-31", "09-30": "06-30", "12-31": "09-30"}
    for d, r in periods.items():
        if d[5:] not in offsets:
            continue
        prior = offsets[d[5:]]
        prev = periods.get(d[:5] + prior, {}) if prior else {}
        for k in FLOWS:
            if r.get(k) is not None and (not prior or prev.get(k) is not None):
                r[k + "_quarter"] = r[k] - prev[k] if prior else r[k]
        for suffix in ("_quarter", "_ttm"):
            if (
                r.get("NETCASH_OPERATE" + suffix) is not None
                and r.get("CONSTRUCT_LONG_ASSET" + suffix) is not None
            ):
                r["fcf" + suffix] = (
                    r["NETCASH_OPERATE" + suffix] - r["CONSTRUCT_LONG_ASSET" + suffix]
                )
    for filing in data.get("quarterly_filings", []):
        if filing["period"] in periods:
            periods[filing["period"]].update(
                {k: v for k, v in filing["consolidated"].items() if k.endswith("_ttm")}
            )
    rolling(periods, data.get("bank", False))
    for r in periods.values():
        for field, formula in {
            "fcf": "经营现金流净额 − 购建长期资产付现",
            "fcf_quarter": "单季经营现金流净额 − 单季购建长期资产付现",
            "fcf_ttm": "滚动经营现金流净额 − 滚动购建长期资产付现",
            "net_debt": "短期借款 + 长期借款 + 应付债券 + 租赁负债 + 一年内到期非流动负债 − 期末现金等价物及现金",
            "roic_ttm": "滚动税后经营利润 / 同期两端平均投入资本",
            "nopat": "（滚动利润总额 + 滚动利息费用）×（1 − 有效税率）",
        }.items():
            if r.get(field) is not None:
                r.setdefault("derived", {})[field] = dict(formula=formula)
    return [periods[d] for d in sorted(periods, reverse=True)]


def _quantile(vals, q):
    vals = sorted(vals)
    idx = int(len(vals) * q)
    idx = max(0, min(len(vals) - 1, idx))
    return vals[idx]


def evaluate(company, data, health, config, at):
    s = company["symbol"]
    quote = next(iter(data["daily_prices"]), {})
    price = quote.get("price")
    ratios = data["financial_ratios"]
    annual = [a for a in ratios if a["period"].endswith("12-31")]
    models = {}
    grids = {}
    rev = {}
    group, recommended = classify(company, config)
    structural = data.get("regime", {}).get("status") == "STRUCTURAL_CHANGE"
    latest = next(iter(ratios), {})
    for m, formula in FORMULA.items():
        check = dict(
            status="BLOCKED",
            required_fields=[],
            missing_required_fields=[],
            missing_optional_fields=[],
            source_conflicts=[],
            data_periods={},
            confidence="NONE",
            blocking_reason="",
            evidence="INSUFFICIENT",
            diagnostics={},
        )
        result = models[m] = dict(
            status="INSUFFICIENT_DATA",
            formula=formula,
            cases={},
            readiness=check,
            applicable=True,
            recommended=m in recommended,
            valuation_class=group,
        )
        try:
            estimates = forecasts(data, health, at) if m == "forward_pe" else {}
            if structural and estimates:
                evidence = config.get("post_change_reports", {}).get(s, {})
                estimates = {
                    org: dict(a, report=report)
                    for org, a in estimates.items()
                    if (report := evidence.get(a["id"]))
                    and report["period"] == latest["period"]
                    and latest.get("published")
                    and latest["published"] < report["report_date"] <= a["published"]
                    and len(report["sha256"]) == 64
                    and report["source"]
                    and all(
                        report[k] == a[k]
                        for k in ("org", "published", "target_year", "next_eps")
                    )
                }
            check = result["readiness"] = dependencies(
                m, company, data, health, config, at, estimates
            )
            if check["blocking_reason"]:
                result["reason"] = check["blocking_reason"]
                continue
            if set(config["scenarios"]) != {"BEAR_CASE", "BASE_CASE", "BULL_CASE"}:
                raise ValueError("需三个完整情景")
            if m == "rim":
                bank = data["bank_projection"]
                for case in config["scenarios"]:
                    b = bank["cases"][case]
                    value = positive(b["rim"])
                    if abs(value - b["capital_ddm"]) > 1e-7:
                        raise ValueError("资本约束 DDM 与剩余收益不一致")
                    result["cases"][case] = dict(
                        b,
                        inputs=dict(
                            config["scenarios"][case],
                            assumptions=bank["assumptions"],
                            shares=latest["TOTAL_SHARE"],
                            roe=config["long_roe"],
                            payout=data["bank_payout"],
                        ),
                        value=value,
                        mos=1 - price / value,
                        upside=value / price - 1,
                    )
                result.update(
                    status="REFERENCE_ONLY",
                    basis="普通股口径及监管资本约束，资本 DDM 为等价校验",
                    sensitivity=bank["sensitivity"],
                )
                check.update(
                    status="READY", confidence="UNCALIBRATED", evidence="REFERENCE"
                )
                continue
            latest = ratios[0]
            shares = positive(quote["shares"])
            if (
                m == "fcff"
                and check["path"] in ("reviewed_annual", "unreviewed_annual")
                and any(a.get("currency") != quote["currency"] for a in annual[:1])
            ):
                raise ValueError("年度币种不一致")
            base = dict(shares=shares)
            row = next(iter(data.get("metrics", [])), {})
            reviewed = next(iter(data.get("quarterly_filings", [])), {})
            if check["path"] == "reviewed_quarter":
                if (
                    reviewed["period"] != latest["period"]
                    or row.get("period") != latest["period"]
                    or reviewed["reconciliation"]["missing"]
                    or reviewed["reconciliation"]["conflicts"]
                    or not {"total_assets", "attributable", "cfo", "capex", "cash"}
                    <= reviewed["consolidated"].keys()
                    or any(
                        not current(health[k])
                        or health[k]["period"] != latest["period"]
                        for k in (
                            "quarterly_filings",
                            "balance_details",
                            "income_details",
                            "cash_details",
                            "income_statements",
                            "cash_flow_statements",
                            "balance_sheets",
                        )
                    )
                ):
                    raise ValueError("季度桥接期间或复核不一致")
                base.update(
                    cash_period=latest["period"],
                    balance_period=latest["period"],
                    published=reviewed["published"],
                    verification="reviewed quarterly",
                    source=reviewed["url"],
                    document=reviewed["sha256"],
                )
                base[m] = positive(row[m + "_ttm"])
                if m == "fcff":
                    c = reviewed["consolidated"]
                    base.update(
                        net_debt=c["debt"] - row["END_CCE"],
                        minority=row["MINORITY_EQUITY"],
                        dividends_payable=c["payable_dividends"],
                        non_operating=c["non_operating"],
                    )
                result["basis"] = "季度更新 · 复核 TTM 现金流与同期资产负债表"
            elif m == "fcff" and not config["overrides"].get(s, {}).get(m):
                filing = next(iter(data.get("annual_filings", [])), None)
                key = (
                    "reference_bridge"
                    if check["path"] == "unreviewed_annual"
                    else "bridge"
                )
                if not filing or not filing.get(key):
                    raise ValueError(
                        (filing or {}).get(
                            "blocked", "缺少经复核的年度 FCFF 及权益调整依据"
                        )
                    )
                if (
                    not annual
                    or filing["period"] != annual[0]["period"]
                    or annual[0]["TOTAL_SHARE"] != shares
                ):
                    raise ValueError("年报期间或股本不一致")
                base.update(
                    {
                        k: filing[key][k]
                        for k in (
                            "fcff",
                            "net_debt",
                            "non_operating",
                            "minority",
                            "dividends_payable",
                        )
                    }
                )
                base.update(
                    period=filing["period"],
                    cash_period=filing["period"],
                    balance_period=filing["period"],
                    published=filing["published"],
                    verification="reviewed annual reference"
                    if key == "bridge"
                    else "unreviewed annual reference",
                    source=filing["url"],
                    document=filing["sha256"],
                )
                result["basis"] = (
                    "年报基准日参考情景。经营现金流已剔除估算利息税盾和税后利息收现，投资资产和少数权益按账面值近似，未滚动至当前交易日。"
                )
                if key != "bridge":
                    result["basis"] = "未人工复核，仅供参考 · " + result["basis"]
            if m == "dividend_reference":
                base[m] = median(a["dps"] for a in check["data_periods"]["sample"])
                result["basis"] = "除息记录参考，非母公司支付能力审核"
            internal = check["path"] == "internal"
            if internal:
                result["basis"] = (
                    "内部情景 · 近期扣非归母净利率 × "
                    + ("未来十二月预测收入" if m == "forward_pe" else "TTM 收入")
                    + " · "
                    + config["pe_basis"]
                )
            elif m in ("pe_ttm", "historical_pe"):
                base.update(
                    cycle_eps=row["eps_ttm"]
                    if data.get("bank")
                    else row["adjusted_earnings_ttm"] / shares,
                    period=row["period"],
                )
                basis = (
                    "已核实事项调整后 TTM 归母"
                    if row["adjustments_ttm"]
                    else "财报 TTM 归母，未作人工调整"
                )
                if data.get("bank"):
                    basis = "稳定股本下披露的普通股滚动每股收益，受报表舍入影响"
                if m == "pe_ttm":
                    result["earnings_basis"] = basis
                    result["basis"] = "独立 PE-TTM 参考 · 低可信 · " + basis
                else:
                    result["basis"] = (
                        basis + " · BaoStock 近三年 PE TTM 第20、50、80百分位，剔除当日"
                    )
            elif m == "forward_pe":
                event = check["share_event"]
                if estimates:
                    base.update(
                        forward_eps=median(a["next_eps"] for a in estimates.values()),
                        forecasts=list(estimates.values()),
                    )
                    result["basis"] = (
                        f"{int(at[:4]) + 1} 年盈利预测 · 悲观及乐观按增长率相对基准的差值调整 EPS · {len(estimates)} 家机构最近报告中位数，非全市场一致预期"
                    )
                elif check["path"] == "ordinary_eps":
                    base.update(eps=row["eps_ttm"], period=row["period"])
                    result["basis"] = "普通股滚动每股收益按情景增速外推，非一致预期"
                elif check["path"] == "ttm":
                    corrected = bool(row.get("adjustments_ttm"))
                    base.update(
                        eps=row["normalized_operating_earnings_ttm"] / shares
                        if corrected
                        else row.get(
                            "current_share_eps_ttm", row.get("normalized_eps_ttm")
                        ),
                        period=row["period"],
                        published=row["published"],
                    )
                    result["basis"] = (
                        "滚动盈利外推 · 归母利润 / 期末股本 × (1 + 情景增速)，非一致预期"
                    )
                    if corrected:
                        base["adjustments"] = row["adjustments_ttm"]
                        result["basis"] = "已审核调整后 TTM 归母 / 期末股本外推"
                else:
                    base.update(eps=annual[0]["EPSJB"], period=annual[0]["period"])
                    result["basis"] = "年度 EPS 外推 · 缺少 TTM 和有效预测"
                if event:
                    if estimates:
                        result["basis"] += (
                            " · 机构每股预测未披露分母，不对预测 EPS 二次折算"
                        )
                    elif check["path"] == "ttm":
                        base["eps"] = (
                            row[
                                "normalized_operating_earnings_ttm"
                                if corrected
                                else "PARENTNETPROFIT_ttm"
                            ]
                            / shares
                        )
                        result["basis"] = "回购注销后按当前总股本重算 TTM 每股盈利"
                if structural:
                    result["basis"] += (
                        " · 已核对披露后研报及目标年度 EPS，经营持续性与倍数未经验证"
                    )
                result["basis"] += " · " + config.get(
                    "pe_basis", "配置示例倍数，未校准"
                )
            if m == "pb_roe":
                roes = [
                    a["ROEJQ"] / 100
                    for a in annual[:10]
                    if a.get("ROEJQ") is not None
                    and a.get("currency") == quote["currency"]
                ]
                if config.get("long_roe") is not None and config["long_roe"] <= 0:
                    raise ValueError("长期 ROE 非正")
                result["basis"] = (
                    "采用配置长期净资产收益率或本期加权收益率年化值，历史中位数仅供对照。"
                )
                base.update(
                    bps=data["balance_details"][0]["TOTAL_PARENT_EQUITY"] / shares
                    if quote.get("share_event")
                    else latest["BPS"],
                    roe_ttm=next(iter(data.get("metrics", [])), {}).get("roe_ttm"),
                    roe=config.get("long_roe")
                    or latest["ROEJQ"] / 100 * 12 / int(latest["period"][5:7]),
                    historical_roe=median(roes) if roes else None,
                    roe_history=roes,
                    roe_q25=_quantile(roes, 0.25) if roes else None,
                )
            if (
                m == "forward_pe"
                and data.get("profit_factors")
                and "forward_eps" in base
            ):
                result["basis"] = result["basis"].replace(
                    "按增长率相对基准的差值", "按首年税后经营贡献相对基准的比例"
                )
            for case, params in config["scenarios"].items():
                extra = config["overrides"].get(s, {}).get(m, {}).get(case, {})
                if extra and not extra.get("source"):
                    raise ValueError("人工参数需来源")
                p = {**base, **params, **extra}
                if internal:
                    forecast = data["outlook"]
                    if m == "forward_pe":
                        p["forward_eps"] = (
                            forecast["cases"][case][0]["earnings"] / shares
                        )
                    else:
                        p["cycle_eps"] = forecast["sustainable_earnings"] / shares
                if m == "historical_pe":
                    p["pe"] = data["historic_pe"][
                        ("BEAR_CASE", "BASE_CASE", "BULL_CASE").index(case)
                    ]
                if "forward_eps" in base and "forward_eps" not in extra:
                    p["forward_eps"] = base["forward_eps"] * data.get(
                        "profit_factors", {}
                    ).get(
                        case,
                        1
                        + params["growth"]
                        - config["scenarios"]["BASE_CASE"]["growth"],
                    )
                if (
                    m == "forward_pe"
                    and not internal
                    and data.get("pending_investment")
                    and not base.get("forecasts")
                ):
                    raise ValueError("投资退出损益待核，暂停会计 EPS 外推")
                if (
                    p["shares"] != shares
                    or p.get("currency", quote["currency"]) != quote["currency"]
                ):
                    raise ValueError("参数股本或币种不一致")
                calc = calculate(m, p)
                result["cases"][case] = dict(
                    calc,
                    inputs=p,
                    mos=1 - price / calc["value"],
                    upside=calc["value"] / price - 1,
                )
            p = result["cases"]["BASE_CASE"]["inputs"]
            if m in ("fcff", "fcfe"):
                rev[m] = reverse(m, p, price)
            if m == "sotp":
                result["sensitivity"] = [
                    dict(discount=d, value=calculate(m, dict(p, discount=d))["value"])
                    for d in (p["discount"] - 0.05, p["discount"], p["discount"] + 0.05)
                    if 0 <= d < 1
                ]
            else:
                x, y = {
                    "forward_pe": ("forward_eps", "pe"),
                    "normalized_pe": ("cycle_eps", "pe"),
                    "historical_pe": ("cycle_eps", "pe"),
                    "pe_ttm": ("cycle_eps", "pe"),
                    "pb_roe": ("roe", "ke"),
                    "ddm": ("g", "ke"),
                    "dividend_reference": ("g", "ke"),
                    "fcff": ("g", "wacc"),
                    "fcfe": ("g", "ke"),
                }[m]
                if m == "forward_pe":
                    p = dict(p, forward_eps=result["cases"]["BASE_CASE"]["forward_eps"])
                grids[m] = scan(
                    m,
                    p,
                    x,
                    [p[x] * i / 10 for i in range(8, 13)],
                    y,
                    [p[y] * i / 10 for i in range(8, 13)],
                )
            result["status"] = "REFERENCE_ONLY"
            reviewed_path = check["path"] in ("reviewed_annual", "reviewed_quarter")
            simple = (
                check["path"]
                in (
                    "ttm",
                    "ordinary_eps",
                    "annual",
                    "unreviewed_annual",
                    "dividend_reference",
                )
                or structural
                or internal
                or m in ("historical_pe", "pe_ttm")
            )
            check.update(
                status="READY",
                confidence="LOW" if simple else "UNCALIBRATED",
                evidence="FILING_VERIFIED"
                if reviewed_path
                else "SIMPLIFIED"
                if simple
                else "REFERENCE",
            )

        except (IndexError, KeyError, ValueError, ArithmeticError, TypeError) as e:
            result.update(reason="参数缺失或不合法 " + str(e), cases={})
            check["blocking_reason"] = result["reason"]
            if isinstance(e, KeyError):
                check["missing_required_fields"].append(str(e.args[0]))
    if (
        models["pe_ttm"]["cases"]
        and sum(bool(v["cases"]) for v in models.values()) == 1
    ):
        models["pe_ttm"]["fallback_reason"] = " · ".join(
            dict.fromkeys(v["reason"] for v in models.values() if v.get("reason"))
        )
    return models, grids, rev
