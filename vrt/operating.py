"""Independent consolidated analysis. Never mutates valuation snapshots."""

import itertools
from math import isfinite
from statistics import median, pstdev

from .operating_beta import DEBT, EXTRA, WC_ASSETS, WC_LIABS, depreciation, merge
from .operating_core import adjustments, api_entries, bridge, enterprise_values
from .operating_filings import evidence
from .screen import div

DA = ["FA_IR_DEPR", "IA_AMORTIZE", "LPE_AMORTIZE", "USERIGHT_ASSET_AMORTIZE"]
COST = [
    "OPERATE_COST",
    "SALE_EXPENSE",
    "MANAGE_EXPENSE",
    "RESEARCH_EXPENSE",
    "OPERATE_TAX_ADD",
]
CHECK = [
    "FE_INTEREST_INCOME",
    "INVEST_INCOME",
    "FAIRVALUE_CHANGE_INCOME",
    "ASSET_DISPOSAL_INCOME",
    "OTHER_INCOME",
    "NONBUSINESS_INCOME",
    "NONBUSINESS_EXPENSE",
    "ASSET_IMPAIRMENT_INCOME",
    "ASSET_IMPAIRMENT_LOSS",
    "CREDIT_IMPAIRMENT_INCOME",
    "CREDIT_IMPAIRMENT_LOSS",
]
FLOW = (
    [
        "PARENT_NETPROFIT",
        "MINORITY_INTEREST",
        "NETPROFIT",
        "INCOME_TAX",
        "FINANCE_EXPENSE",
        "FIN_INTEREST_COST",
        "FIN_FEE_COST",
        "INVEST_JOINT_INCOME",
        "TOTAL_PROFIT",
        "FE_INTEREST_EXPENSE",
        "TOTAL_OPERATE_INCOME",
        "NETCASH_OPERATE",
        "CONSTRUCT_LONG_ASSET",
    ]
    + DA
    + [
        "OILGAS_BIOLOGY_DEPR",
        "IR_DEPR",
        "NETCASH_FINANCE",
        "NETCASH_INVEST",
        "OPERATE_PROFIT",
        "RECEIVE_LOAN_CASH",
        "PAY_DEBT_CASH",
        "SUBSIDIARY_PAY_DIVIDEND",
        "OPERATE_RECE_REDUCE",
        "OPERATE_PAYABLE_ADD",
        "INVENTORY_REDUCE",
    ]
    + COST
    + CHECK
)
STOCK = [
    "END_CCE",
    "MONETARYFUNDS",
    "MINORITY_EQUITY",
    "SHORT_LOAN",
    "LONG_LOAN",
    "BOND_PAYABLE",
    "LEASE_LIAB",
    "NONCURRENT_LIAB_1YEAR",
    "ACCOUNTS_RECE",
    "NOTE_RECE",
    "INVENTORY",
    "PREPAYMENT",
    "ACCOUNTS_PAYABLE",
    "NOTE_PAYABLE",
    "CONTRACT_LIAB",
    "ADVANCE_RECEIVABLES",
    "TOTAL_CURRENT_ASSETS",
    "TOTAL_CURRENT_LIAB",
    "TOTAL_EQUITY",
    "TOTAL_LIABILITIES",
    "GOODWILL",
    "TRADE_FINASSET",
    "LONG_EQUITY_INVEST",
] + EXTRA
PROFIT = ["ebit", "ebitda", "core", "core_da"]


def number(v):
    return type(v) in (int, float) and isfinite(v)


def add(*values):
    if all(map(number, values)):
        return sum(values)


def sub(a, b):
    if number(a) and number(b):
        return a - b


def shift(p, n):
    y, i = divmod(int(p[:4]) * 4 + int(p[5:7]) // 3 - 1 + n, 4)
    return str(y) + ("-03-31", "-06-30", "-09-30", "-12-31")[i]


def terms(p, kind):
    if (
        kind == "年度"
        or (kind == "TTM" and p.endswith("12-31"))
        or (kind == "单季" and p.endswith("03-31"))
    ):
        return {p: 1}
    if kind == "单季":
        return {p: 1, shift(p, -1): -1}
    return {p: 1, shift(p, -int(p[5:7]) // 3): 1, shift(p, -4): -1}


def cumulative(raw):
    d = {k: raw.get(k) for k in FLOW + STOCK}
    d["issues"] = []
    taxbase = add(d["NETPROFIT"], d["INCOME_TAX"])
    d["difference"] = sub(taxbase, d["TOTAL_PROFIT"])
    if d["TOTAL_PROFIT"] is None:
        d["TOTAL_PROFIT"] = taxbase
    if d["FE_INTEREST_EXPENSE"] is None:
        proxy = add(d["FINANCE_EXPENSE"], d["FE_INTEREST_INCOME"])
        if (
            number(d["TOTAL_LIABILITIES"])
            and number(d["ACCOUNTS_PAYABLE"])
            and not any(d[k] for k in DEBT)
        ):
            d["FE_INTEREST_EXPENSE"] = 0
            d["issues"].append("已披露负债无融资余额且未列利息费用，假设利息不重大")
        elif proxy is not None and proxy > 0:
            d["FE_INTEREST_EXPENSE"] = proxy
            d["issues"].append("利息费用估算为财务费用加利息收入，含汇兑及手续费")
    return d


def capital(d, raw, p, cap):
    d["market"] = cap
    d["cash_gap"] = sub(d["MONETARYFUNDS"], d["END_CCE"])
    d["liquidity"] = div(d["TOTAL_CURRENT_ASSETS"], d["TOTAL_CURRENT_LIAB"])
    d["omitted_debt"] = [k for k in DEBT if d[k] is None]
    debt = [d[k] for k in DEBT if number(d[k])]
    d["debt"] = (
        sum(debt)
        if debt or number(d["TOTAL_LIABILITIES"]) and number(d["ACCOUNTS_PAYABLE"])
        else None
    )
    d["minority"] = d["MINORITY_EQUITY"]
    d["preferred"] = sum(
        d[k] for k in ("PREFERRED_SHARES", "PERPETUAL_BOND") if number(d[k])
    )
    d["gross"] = add(cap, d["debt"], d["minority"], d["preferred"])
    d["basic"] = sub(d["gross"], d["END_CCE"])
    d["omitted_nwc"] = [k for k in WC_ASSETS + WC_LIABS if d[k] is None]
    if any(number(d[k]) for k in WC_ASSETS) and any(number(d[k]) for k in WC_LIABS):
        d["nwc"] = sum(d[k] for k in WC_ASSETS if number(d[k])) - sum(
            d[k] for k in WC_LIABS if number(d[k])
        )
    assets = d["deductions"] = {}
    cash = "MONETARYFUNDS" if number(d["MONETARYFUNDS"]) else "END_CCE"
    for k in [
        cash,
        "TRADE_FINASSET",
        "CREDITOR_INVEST",
        "OTHER_CREDITOR_INVEST",
        "OTHER_NONCURRENT_FINASSET",
    ]:
        if number(d[k]) and d[k] >= 0:
            assets[k] = d[k]
    d["asset_notes"] = {}
    for key, parent in [
        ("NONCURRENT_DEPOSITS", "OTHER_NONCURRENT_ASSET"),
        ("MATURING_PRODUCTS", "NONCURRENT_ASSET_1YEAR"),
        ("CURRENT_PRODUCTS", "OTHER_CURRENT_ASSET"),
    ]:
        for t in sorted(raw, reverse=True):
            if t > p or t < shift(p, -4):
                continue
            doc = raw[t].get("document", {})
            notes = [i for i in doc.get("items", []) if i["field"] == key]
            if not notes:
                continue
            if len(notes) == 1:
                note = notes[0]
                ratio = div(note["value"], note["total"])
                base = d[parent]
                if ratio is not None and 0 <= ratio <= 1 and (t == p or number(base)):
                    assets[key] = note["value"] if t == p else base * ratio
                    d["asset_notes"][key] = dict(
                        period=t,
                        ratio=ratio,
                        page=note["page"],
                        url=doc["url"],
                        label=note.get("label", key),
                    )
            break
    d["nonop"] = sum(assets.values()) if cash in assets else None
    d["net"] = sub(d["nonop"], d["debt"])
    d["net_ratio"] = div(d["net"], d["TOTAL_ASSETS"])
    d["ev"] = sub(d["gross"], d["nonop"])
    d["capital"] = sub(d["TOTAL_EQUITY"], d["net"])
    d["capital_gap"] = sub(
        d["capital"], sub(sub(d["TOTAL_ASSETS"], d["TOTAL_LIABILITIES"]), d["net"])
    )


def period(data, p, kind):
    weights = terms(p, kind)
    out = {"period": p, "kind": kind, "terms": weights, "issues": [], "assumptions": []}
    for k in FLOW + ["difference"]:
        vals = [data.get(t, {}).get(k) for t in weights]
        out[k] = (
            sum(w * v for w, v in zip(weights.values(), vals))
            if all(map(number, vals))
            else None
        )
    for t in weights:
        out["assumptions"].extend(
            t + " " + msg for msg in data.get(t, {}).get("issues", [])
        )
    g = out.get
    out["ebit"] = add(g("TOTAL_PROFIT"), g("FE_INTEREST_EXPENSE"))
    out["subtotal"] = sub(g("TOTAL_OPERATE_INCOME"), add(*(g(k) for k in COST)))
    sales, cfo, capex = (
        g("TOTAL_OPERATE_INCOME"),
        g("NETCASH_OPERATE"),
        g("CONSTRUCT_LONG_ASSET"),
    )
    out["fcf"] = out["fcff"] = sub(cfo, capex)
    out["conversion"] = div(cfo, g("NETPROFIT"))
    out["burden"] = div(capex, cfo)
    if kind != "TTM":
        return out
    d = data[p]
    previous = data.get(shift(p, -4), {})
    out.update({k: v for k, v in d.items() if k not in FLOW + ["issues", "difference"]})
    out["average"] = div(add(g("capital"), previous.get("capital")), 2)
    out["turnover"] = div(sales, g("average"))
    out["nwc_ratio"] = div(g("nwc"), sales)
    out["nwc_delta"] = sub(g("nwc"), previous.get("nwc"))
    out["ar_ratio"] = div(g("ACCOUNTS_RECE"), sales)
    out["contract_ratio"] = div(g("CONTRACT_LIAB"), sales)
    out["ap_ratio"] = div(g("ACCOUNTS_PAYABLE"), g("OPERATE_COST"))
    for key, k, den in [
        ("dso", "ACCOUNTS_RECE", sales),
        ("dio", "INVENTORY", g("OPERATE_COST")),
        ("dpo", "ACCOUNTS_PAYABLE", g("OPERATE_COST")),
    ]:
        out[key] = div(add(d[k], previous.get(k)), den * 2 / 365 if den else None)
    if (
        out["dio"] is None
        and all(
            data.get(shift(p, -i), {}).get("INVENTORY") is None
            and number(data.get(shift(p, -i), {}).get("TOTAL_CURRENT_ASSETS"))
            for i in range(5)
        )
        and number(out["dso"])
        and number(out["dpo"])
    ):
        out["dio"] = 0
        out["assumptions"].append("连续五季流动资产表未单列存货，假设存货周转天数为零")
    out["ccc"] = sub(add(g("dso"), g("dio")), g("dpo"))
    return out


def ratios(row, rolling):
    p = row["period"]
    src = next(
        (
            rolling[t]
            for t in sorted(rolling, reverse=True)
            if shift(p, -6) <= t <= p and rolling[t].get("core_da_period") == t
        ),
        {},
    )
    if src:
        for k in ("da", "ebitda", "core_da"):
            row[k] = src[k]
            row[k + "_period"] = src["period"]
            row[k + "_terms"] = src["terms"]
        row["da_parts"] = src["da_parts"]
        if src.get("da_evidence"):
            row["assumptions"].extend(src["da_evidence"])
        row["matched_core"] = src["core"]
        row["matched_ebit"] = src["ebit"]
        row["assumptions"].append(
            "采用同期现金流补充表已列折摊，未单列项视为不重大，未区分资本化和非经营归属"
        )
        row["maintenance"] = src["da"]
        row["owner"] = sub(src["NETCASH_OPERATE"], src["da"])
        row["owner_margin"] = div(row["owner"], src["TOTAL_OPERATE_INCOME"])
        for k, num in [
            ("leverage", src["debt"]),
            ("net_leverage", sub(0, src["net"])),
            ("fcf_conversion", src["fcf"]),
            ("capex_ebitda", src["CONSTRUCT_LONG_ASSET"]),
        ]:
            row[k] = div(num, src["ebitda"])
    for k in PROFIT + ["nopat", "fcf"]:
        row[k + "_margin"] = div(
            row.get(k),
            (src if k in ("ebitda", "core_da") else row).get("TOTAL_OPERATE_INCOME"),
        )
    row["interest_cover"] = div(row.get("ebit"), row["FE_INTEREST_EXPENSE"])
    row["fcf_nopat"] = div(row["fcf"], row.get("nopat"))
    row["roic"] = div(row.get("nopat"), row["average"])
    enterprise_values(row)


def history(x, config):
    symbol = x["company"]["symbol"]
    cutoff = x["generated_at"][:10]
    raw = {}
    income = {}
    for dataset, records in x["financial_statements"].items():
        if dataset == "financial_ratios":
            continue
        for a in records:
            if (
                a.get("scope") != "consolidated"
                or a.get("currency") != "CNY"
                or not a.get("published")
                or a["published"] > cutoff
                or a.get("retrieved", "") > x["generated_at"]
            ):
                continue
            if dataset == "income_details":
                income[a["period"]] = a
            t = raw.setdefault(
                a["period"],
                {"revisions": {}, "published": "", "fields": {}, "absent": []},
            )
            t["published"] = max(t["published"], a["published"])
            t["revisions"][dataset] = a.get("revision")
            t["absent"].extend(a.get("absent_fields", []))
            for k in FLOW + STOCK:
                if k in a and (number(a[k]) or not number(t.get(k))):
                    t["fields"][k] = dataset
                    t[k] = a[k] if number(a[k]) else None
    periods = sorted(
        (p for p in raw if p.endswith(("-03-31", "-06-30", "-09-30", "-12-31"))),
        reverse=True,
    )[:40]
    data = {}
    values = {}
    folder = config.get("filing_dir")
    candidates = {}
    for p in periods:
        doc = evidence(folder, symbol, p, x["generated_at"], raw[p]) if folder else None
        values[p] = merge(raw[p], doc)
        raw[p]["normalized"] = values[p]
        if doc:
            candidates[p] = list(adjustments(doc, x["analysis"].get("events", [])))
        else:
            candidates[p] = config.get("candidates", {}).get(p, [])
        if p in income:
            candidates[p].extend(api_entries(symbol, income[p], candidates[p]))
        d = data[p] = cumulative(values[p])
    for p, d in data.items():
        quote = x.get("operating_prices", {}).get(p, {})
        d["market_date"] = (
            (x.get("market_price") or {}).get("period")
            if p == periods[0]
            else quote.get("date")
        )
        capital(d, raw, p, x["market_cap"] if p == periods[0] else quote.get("cap"))
    rows = []
    for p in periods:
        for kind in ["TTM", "单季"] + (["年度"] if p.endswith("12-31") else []):
            row = period(data, p, kind)
            if kind != "单季" and p.endswith(("06-30", "12-31")):
                parts = [
                    depreciation(values.get(t, {}), raw.get(t, {}), DA)
                    for t in row["terms"]
                ]
                if all(map(number, parts)):
                    amount = sum(w * v for w, v in zip(row["terms"].values(), parts))
                    if amount >= 0:
                        evidence_items = [
                            f"{t} · {a['label']} · {a.get('excerpt', a['value'])} · p.{a['page']}"
                            for t in row["terms"]
                            for a in raw[t].get("document", {}).get("items", [])
                            if a["field"] in ("SUPPLEMENT_DA", "COMBINED_DA")
                        ]
                        if evidence_items:
                            row["da_evidence"] = evidence_items
                        row.update(
                            da=amount, da_period=p, ebitda=add(row["ebit"], amount)
                        )
            bridge(row, raw, candidates)
            rows.append(row)
    rolling = {r["period"]: r for r in rows if r["kind"] == "TTM"}
    for a in rolling.values():
        ratios(a, rolling)
    for p, a in rolling.items():
        prior = rolling.get(shift(p, -4), {})
        for field, key in [
            ("TOTAL_OPERATE_INCOME", "sales"),
            ("fcf", "fcf"),
            ("ACCOUNTS_RECE", "ar"),
            ("INVENTORY", "inventory"),
        ] + [(k, k) for k in PROFIT + ["nopat"]]:
            end = a.get("core_da_period", p) if field in ("ebitda", "core_da") else p
            old = rolling.get(shift(end, -4), {})
            if field in ("ebitda", "core_da"):
                if old.get("core_da_period") != shift(end, -4):
                    continue
            a[key + "_growth"] = sub(div(a.get(field), old.get(field)), 1)
        delta = sub(a.get("average"), prior.get("average"))
        change = sub(a.get("nopat"), prior.get("nopat"))
        a["incremental"] = change / delta if delta and number(change) else None
        for k in PROFIT + ["nopat"]:
            margins = [
                r[k + "_margin"]
                for t, r in rolling.items()
                if shift(p, -7) <= t <= p
                and number(r.get(k + "_margin"))
                and (k not in ("core_da", "ebitda") or r.get("core_da_period") == t)
            ]
            if len(margins) >= 2:
                a[k + "_volatility"] = pstdev(margins)
        a["missing_inputs"] = {
            k: reason
            for k, reason in {
                "roic": "平均投入资本非正或缺合并权益、金融资产、融资负债",
                "turnover": "平均投入资本非正或缺合并权益、金融资产、融资负债",
                "interest_cover": "利息费用未单列或为零，无法计算有限倍数",
                "ccc": "缺期初或期末存货、应收或应付账款",
                "burden": "经营活动现金流净额非正或缺购建支出",
                "fcf_growth": "上年同期经营现金流减购建长期资产支出非正",
                "fcff_multiple": "经营现金流减购建长期资产支出非正或缺企业价值",
                "incremental": "缺上年同期税后经营利润或投入资本变化为零",
            }.items()
            if a.get(k) is None
        }
    for row in rows:
        revenue = row.get("TOTAL_OPERATE_INCOME")
        rd = row.get("RESEARCH_EXPENSE")
        row.update(
            gross_margin=div(sub(revenue, row.get("OPERATE_COST")), revenue),
            net_margin=div(row.get("NETPROFIT"), revenue),
            capex_sales=div(row.get("CONSTRUCT_LONG_ASSET"), revenue),
            debt_ratio=div(row.get("debt"), row.get("TOTAL_ASSETS")),
            rd_return=div(row.get("core"), rd) if rd and rd > 0 else None,
        )
    payout = x.get("analysis", {}).get("parameters", {}).get("payout", {})
    if rows and "dividends" in payout.get("data_sources", []):
        rows[0]["payout"] = payout["value"]
    return rows, {p: raw[p] for p in periods}, data, {}


def banking(x):
    fin = {}
    broker = x["company"].get("type") == "broker"
    costs = {
        r["period"]: add(
            r.get("MANAGE_EXPENSE"), r.get("RESEARCH_EXPENSE"), r.get("SALE_EXPENSE")
        )
        for r in x.get("financial_statements", {}).get("income_details", [])
    }
    for row in x["financial_metrics"]:
        if broker:
            fin[row["period"]] = {
                "revenue": row.get("TOTAL_OPERATE_INCOME"),
                "cost_income_pct": div(
                    costs.get(row["period"]),
                    row["TOTAL_OPERATE_INCOME"] / 100
                    if row.get("TOTAL_OPERATE_INCOME")
                    else None,
                ),
                "broker_profit": row.get("PARENT_NETPROFIT"),
                "broker_roe_pct": row.get("ROEJQ"),
                "roa_pct": row.get("ZZCJLL"),
            }
            continue
        fin[row["period"]] = row.get("bank") or {
            "revenue": row.get("TOTAL_OPERATE_INCOME"),
            "roa_pct": row.get("ZZCJLL"),
        }
    rows = []
    for p, b in fin.items():
        old = fin.get(shift(p, -4), {})
        a = dict(b, period=p, kind="累计", issues=[])
        a["sales_growth"] = sub(div(b.get("revenue"), old.get("revenue")), 1)
        a["profit_growth"] = sub(
            div(b.get("ordinary_profit"), old.get("ordinary_profit")), 1
        )
        if not broker and a["profit_growth"] is None:
            a["profit_growth"] = sub(
                div(b.get("attributable"), old.get("attributable")), 1
            )
            a["profit_basis"] = "归母净利润同比代理普通股利润同比"
        start = fin.get(str(int(p[:4]) - 1) + "-12-31", {})
        a["ordinary_roe"] = div(
            b.get("ordinary_profit"),
            div(add(start.get("ordinary_equity"), b.get("ordinary_equity")), 2),
        )
        if broker:
            a["profit_growth"] = sub(
                div(b["broker_profit"], old.get("broker_profit")), 1
            )
        if not rows:
            for k in ["pe_ttm", "pb"]:
                v = x["market_price"].get(k)
                a[k] = v if number(v) and v > 0 else None
            a["rim_upside"] = (
                x["valuation_models"]
                .get("rim", {})
                .get("cases", {})
                .get("BASE_CASE", {})
                .get("upside")
            )
            a["payout"] = (
                x["analysis"].get("parameters", {}).get("payout", {}).get("value")
            )
        rows.append(a)
    return rows


def risks(a, past):
    flags = list(a.get("issues", []))
    if len(past) >= 2:
        seq = [a, *past[:2]]
        if all(number(t.get("fcf")) and t["fcf"] < 0 for t in seq):
            flags.append("连续三期滚动自由现金流为负")
        if all(
            number(t.get("NETCASH_OPERATE")) and number(t.get("NETPROFIT")) for t in seq
        ) and all(
            x["NETPROFIT"] > y["NETPROFIT"]
            and x["NETCASH_OPERATE"] < y["NETCASH_OPERATE"]
            for x, y in itertools.pairwise(seq)
        ):
            flags.append("利润走高但现金流持续下降")
    if (
        len(past) >= 4
        and number(a.get("net"))
        and number(past[3].get("net"))
        and a["net"] < min(0, 1.3 * past[3]["net"])
    ):
        flags.append("净负债上升")
    if (
        number(a.get("core_da"))
        and a["core_da"] > 0
        and number(a.get("fcf_conversion"))
        and a["fcf_conversion"] < 0.2
    ):
        flags.append("核心折摊前利润现金含量低")

    def below(key, limit):
        return number(a.get(key)) and a[key] < limit

    if (
        below("sales_growth", 0)
        and all(
            number(t.get("sales_growth")) and t["sales_growth"] < 0 for t in past[:3]
        )
        and len(past) >= 3
    ):
        flags.append("收入连续四季同比下降")
    if below("fcf", 0):
        flags.append("自由现金流负值，检查资本开支与租赁")
    if below("core", 0) or below("NETPROFIT", 0):
        flags.append("利润为负")
    if below("conversion", 0.7):
        flags.append("现金转化偏低")
    if below("liquidity", 1):
        flags.append("流动资产不足以覆盖流动负债")
    if below("nwc", 0):
        flags.append("负营运资本需核实逾期公告与供应商付款")
    if any(
        (sub(a.get(k), a.get("sales_growth")) or 0) > 0.2
        for k in ["ar_growth", "inventory_growth"]
    ):
        flags.append("应收或存货增速超出收入逾20个百分点")
    if (
        number(a.get("INVEST_INCOME"))
        and number(a.get("TOTAL_PROFIT"))
        and a["INVEST_INCOME"] > max(0, a["TOTAL_PROFIT"] * 0.3)
    ):
        flags.append("投资收益占比较高")
    if (
        number(a.get("MINORITY_EQUITY"))
        and number(a.get("TOTAL_EQUITY"))
        and a["MINORITY_EQUITY"] > a["TOTAL_EQUITY"] * 0.2
    ):
        flags.append("少数股东权益较高，核查现金支配权")
    if (
        number(a.get("GOODWILL"))
        and number(a.get("TOTAL_EQUITY"))
        and a["GOODWILL"] > a["TOTAL_EQUITY"] * 0.3
    ):
        flags.append("商誉超过权益三成")
    return flags


def percentile(v, values):
    return sum((x < v) + 0.5 * (x == v) for x in values) / len(values)


def weighted(pairs):
    return sum(v * w for v, w in pairs) / sum(w for _, w in pairs)


def score(item, peers, c):
    bank = item["bank"]
    heavy = item["heavy"]
    groups = c["bank"] if bank else c["metrics"] | (c["heavy_metrics"] if heavy else {})
    if item.get("broker"):
        groups = c["broker"]
    limits = c["ranges"] | (c["heavy_ranges"] if heavy else {})
    if item.get("limits"):
        groups = {k: v.copy() for k, v in groups.items()}
        groups["效率"].update(gross_margin=1, net_margin=1)
        if "rd_return" in item["weights"]:
            groups["效率"]["rd_return"] = 1
        if "payout" in item["weights"]:
            groups["现金"]["payout"] = item["weights"]["payout"]
        groups["现金"]["capex_sales"] = -1
        groups["安全"]["debt_ratio"] = -2
        for weights in groups.values():
            for key in weights:
                weights[key] = item["weights"].get(key, weights[key])
        limits.update(item["limits"])
    a = item["latest"]
    past = [
        r
        for r in item["rows"][1:]
        if r["kind"] == a.get("kind")
        and (not bank or r["period"][5:] == a["period"][5:])
    ]
    flags = risks(a, past) + item["alerts"]
    evidence = c["evidence"]
    details = {}
    scores = {}
    missing = []
    coverage = 0

    for group, weights in groups.items():
        points = valid = 0
        for key, w in weights.items():
            v = a.get(key)
            if not number(v):
                missing.append(key)
                continue
            half = key.startswith(("core_da", "ebitda", "owner")) or key in {
                "leverage",
                "net_leverage",
                "fcf_conversion",
                "capex_ebitda",
            }
            sample = [
                t[key]
                for t in peers
                if number(t.get(key))
                and t.get("period") == a.get("period")
                and (not half or t.get("core_da_period") == a.get("core_da_period"))
            ]
            hist = [
                t[key]
                for t in past
                if number(t.get(key))
                and (
                    not half
                    or t.get("period") == t.get("core_da_period")
                    and t.get("period") != a.get("core_da_period")
                )
            ]
            low, high = limits[key]
            scale = lambda z, low=low, high=high: max(
                0, min(1, (z - low) / (high - low))
            )
            factors = {"absolute": scale(v)}
            if sample:
                factors["industry"] = percentile(v, sample)
            if hist:
                factors["history"] = percentile(v, hist)
            recent = [t.get(key) for t in past[:4]]
            if len(recent) == 4 and all(map(number, recent)):
                factors["trend"] = 0.5 + (scale(v) - scale(median(recent))) / 2
            value = sum(evidence[k] * f for k, f in factors.items()) / sum(
                evidence[k] for k in factors
            )
            mark = 100 * (value if w > 0 else 1 - value)
            details[key] = {
                "score": mark,
                "factors": factors,
                "peer": median(sample) if sample else None,
                "weight": w,
            }
            points += mark * abs(w)
            valid += abs(w)
        ratio = valid / sum(map(abs, weights.values()))
        coverage += ratio * c["weights"][group]
        scores[group] = {
            "score": points / valid if valid else None,
            "coverage": ratio,
        }

    def combine(keys):
        keys = [k for k in keys if scores[k]["score"] is not None]
        if keys:
            return sum(scores[k]["score"] * c["weights"][k] for k in keys) / sum(
                c["weights"][k] for k in keys
            )

    quality = combine([k for k in groups if k != "价值"])
    price = scores["价值"]["score"]
    total = combine(groups)
    valid_weight = sum(c["weights"][k] for k, part in scores.items() if part["score"] is not None)
    for key, part in scores.items():
        included = part["score"] is not None
        part["weight"] = c["weights"][key]
        part["effective"] = part["weight"] / valid_weight if included else 0
        part["contribution"] = part["score"] * part["effective"] if included else None
    item["before_normalization"] = (
        sum(part["contribution"] or 0 for part in scores.values())
        * valid_weight / sum(c["weights"].values()) if valid_weight else None
    )
    category = None
    item["risk_capped"] = (
        min(c["risk_cap"], total) if flags and total is not None else total
    )
    for factor in ("absolute", "industry"):
        components = []
        for group, weights in groups.items():
            if group == "价值":
                continue
            pairs = []
            for key, weight in weights.items():
                f = details.get(key, {}).get("factors", {}).get(factor)
                if f is not None:
                    pairs.append(((f if weight > 0 else 1 - f), abs(weight)))
            if pairs:
                components.append((weighted(pairs), c["weights"][group]))
        item["absolute" if factor == "absolute" else "relative"] = (
            100 * weighted(components) if components else None
        )
    item["safety"] = scores["安全"]["score"]
    item["growth"] = scores["成长"]["score"]
    if price is not None and quality is not None:
        category = ("高质量" if quality >= 70 else "低质量") + (
            "、低估值" if price >= 70 else "、高估值"
        )
    fraction = coverage / sum(c["weights"].values())
    item.update(
        scores=scores,
        details=details,
        missing=missing,
        risks=list(dict.fromkeys(flags)),
        coverage=fraction,
        quality=quality,
        price=price,
        total=total,
        category=category,
        grade=next(
            (
                v
                for k, v in sorted(c["grades"].items(), reverse=True)
                if total is not None and total >= k
            ),
            None,
        ),
        eligible=total is not None,
        confidence="暂定" if total is not None else "不足",
    )


def financial(company):
    return company.get("type") in (
        "bank",
        "insurance",
        "broker",
        "financial",
    ) or company["industry"] in ("银行", "保险", "券商", "证券", "金融")


def analyze(stocks, c):
    out = {}
    for s, x in stocks.items():
        company = x["company"]
        bank = financial(company)
        rows, raw, data, _ = (banking(x), {}, {}, {}) if bank else history(x, c)
        sector, business = c.get("companies", {}).get(
            s.split(":")[-1], (company["industry"], "未映射")
        )
        profile = c.get("industry_quality", {})
        bounds = profile.get("limits", {}).get(sector)
        limits = {}
        if bounds and not bank:
            limits = {
                k: [0, v]
                for k, v in zip(
                    (
                        "core_margin",
                        "gross_margin",
                        "net_margin",
                        "capex_sales",
                        "debt_ratio",
                    ),
                    bounds,
                )
            }
            limits["rd_return"] = [0, 5]
        out[s] = {
            "business_model": business,
            "limits": limits,
            "weights": profile.get("weights", {}).get(sector, {}),
            "symbol": s,
            "name": company["name"],
            "market_date": (x.get("market_price") or {}).get("period"),
            "industry": sector,
            "bank": bank,
            "broker": company.get("type") == "broker",
            "heavy": company["industry"] in c["heavy"],
            "rows": rows,
            "latest": next(iter(rows), {}),
            "raw": raw,
            "bridge": data,
            "old": x["quality_screen"].get("score"),
            "alerts": [],
        }
        if x["analysis"].get("regime", {}).get("status") in (
            "STRUCTURAL_CHANGE",
            "ACCOUNTING_ANOMALY",
        ):
            out[s]["alerts"].append("经营结构变化或会计异常，核查可比性")
    for s, item in out.items():
        peers = [
            t["latest"]
            for k, t in out.items()
            if k != s
            and t["industry"] == item["industry"]
            and t["bank"] == item["bank"]
        ]
        score(item, peers, c)
    return out
