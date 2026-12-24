"""Pure calculators. Rates in decimals, cash and shares in base units."""

from datetime import date
from math import isfinite
from statistics import median

VERSION = "1.1"
FORMULA = {
    "fcff": "(Σ PV(FCFF) + PV(TV) − net debt + non-operating assets − minority − 已确认应付股利调整) / shares",
    "fcfe": "(Σ PV(FCFE) + PV(TV)) / shares",
    "ddm": "Σ PV(DPS) + PV(TV)",
    "pb_roe": "BVPS × (ROE − g) / (Ke − g)",
    "forward_pe": "EPS forward × PE",
    "normalized_pe": "EPS cycle × PE",
    "sotp": "(Σ ownership × equity + assets − debt − residual minority) × (1 − discount) / shares",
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
    if model in ("fcff", "fcfe", "ddm"):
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
        if model != "ddm":
            out["equity"] = value
            value /= positive(p["shares"])
    elif model in ("forward_pe", "normalized_pe"):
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
            a["published"] = max(a.get("published", ""), r["published"])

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
        for f in (
            "TOTALOPERATEREVE",
            "PARENTNETPROFIT",
            "NETCASH_OPERATE",
            "CONSTRUCT_LONG_ASSET",
        ):
            prev = str(int(d[:4]) - 1)
            fy = periods.get(prev + "-12-31", {})
            prior = periods.get(prev + d[4:], {})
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
        for k in (
            "PARENTNETPROFIT",
            "TOTALOPERATEREVE",
            "NETCASH_OPERATE",
            "CONSTRUCT_LONG_ASSET",
        ):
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
    for m in company["valuation_models"]:
        if m not in config["applicability"].get(company["type"], []):
            models[m] = dict(status="NOT_APPLICABLE")
            continue
        result = models[m] = dict(
            status="INSUFFICIENT_DATA", formula=FORMULA[m], cases={}
        )
        try:
            if any(
                health[k]["status"] != "FRESH"
                for k in ["daily_prices", "financial_ratios"]
            ):
                raise ValueError("缺少有效收盘价或最新财务指标")
            if (
                not annual
                or (
                    date.fromisoformat(at[:10])
                    - date.fromisoformat(annual[0]["period"])
                ).days
                > 490
            ):
                raise ValueError("缺少近期年报")
            if any(a["currency"] != quote["currency"] for a in ratios):
                raise ValueError("币种不一致")
            latest = ratios[0]
            shares = positive(quote["shares"])
            if latest["TOTAL_SHARE"] != shares:
                raise ValueError("股本变动待复核")
            base = dict(shares=shares)
            if m == "fcff" and not config["overrides"].get(s, {}).get(m):
                filing = next(iter(data.get("annual_filings", [])), None)
                if not filing or not filing.get("bridge"):
                    raise ValueError(
                        (filing or {}).get(
                            "blocked", "缺少经复核的年度 FCFF 及权益调整依据"
                        )
                    )
                if (
                    filing["period"] != annual[0]["period"]
                    or annual[0]["TOTAL_SHARE"] != shares
                ):
                    raise ValueError("年报期间或股本不一致")
                base.update(
                    {
                        k: filing["bridge"][k]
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
                    source=filing["url"],
                    document=filing["sha256"],
                )
                result["basis"] = (
                    "年报基准日参考情景。经营现金流已剔除估算利息税盾和税后利息收现，投资资产和少数权益按账面值近似，未滚动至当前交易日。"
                )
            if m == "forward_pe":
                if annual[0]["TOTAL_SHARE"] != shares:
                    raise ValueError("年报后股本变动待复核")
                base["eps"] = annual[0]["EPSJB"]
            if m == "pb_roe":
                roes = [
                    a["ROEJQ"] / 100 for a in annual[:10] if a.get("ROEJQ") is not None
                ]
                if len(roes) < 8:
                    raise ValueError("不足 8 期年度 ROE")
                base.update(
                    bps=latest["BPS"],
                    roe=median(roes),
                    roe_history=roes,
                    roe_q25=_quantile(roes, 0.25),
                )
            if m == "ddm":
                ds = [
                    d
                    for d in data["dividends"]
                    if d["EX_DIVIDEND_DATE"]
                    and d["EX_DIVIDEND_DATE"][:10] <= at[:10]
                    and d["PRETAX_BONUS_RMB"]
                ]
                if (
                    health["dividends"]["status"] != "FRESH"
                    or len({d["period"][:4] for d in ds}) < 3
                ):
                    raise ValueError("分红记录不足")
            for case, params in config["scenarios"].items():
                extra = config["overrides"].get(s, {}).get(m, {}).get(case, {})
                if extra and not extra.get("source"):
                    raise ValueError("人工参数需来源")
                p = {**base, **params, **extra}
                if (
                    p["shares"] != shares
                    or p.get("currency", quote["currency"]) != quote["currency"]
                ):
                    raise ValueError("参数股本或币种不一致")
                calc = calculate(m, p)
                result["cases"][case] = dict(
                    calc, inputs=p, mos=1 - price / calc["value"]
                )
            p = result["cases"]["BASE_CASE"]["inputs"]
            if m in ("fcff", "fcfe"):
                rev[m] = reverse(m, p, price)
            if m != "sotp":
                x, y = {
                    "forward_pe": ("forward_eps", "pe"),
                    "normalized_pe": ("cycle_eps", "pe"),
                    "pb_roe": ("roe", "ke"),
                    "ddm": ("g", "ke"),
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
        except (KeyError, ValueError, ArithmeticError, TypeError) as e:
            result.update(reason="参数缺失或不合法 " + str(e), cases={})
    return models, grids, rev
