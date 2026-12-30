"""Independent consolidated analysis. Never mutates valuation snapshots."""

import itertools
import re
from math import isfinite
from statistics import median, pstdev

from .operating_beta import EXTRA, align, beta_score, dimensions, merge, reference
from .operating_core import adjustments, api_entries, bridge, derived, enterprise_values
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


def reviewed(raw, r, asof):
    # A sign-off expires on any statement revision.
    if (
        r.get("status") in ("VERIFIED", "ESTIMATED")
        and r.get("evidence")
        and r.get("reviewer")
        and raw["published"] <= r.get("date", "") <= asof
        and r.get("revisions") == raw["revisions"]
        and raw["revisions"]
        and all(raw["revisions"].values())
        and r.get("scope")
        and re.fullmatch("[0-9a-f]{64}", r.get("document_hash", ""))
        and r.get("hash_checked") is True
        and (r["status"] == "VERIFIED" or r.get("assumption"))
    ):
        return r
    return {}


def cumulative(raw, r, events):
    d = {k: raw.get(k) for k in FLOW + STOCK}
    d.update(
        review=r.get("status"),
        scope=r.get("scope"),
        events=events,
        applied=[],
        issues=[],
    )
    for field, source in r.get("confirmed_zero", {}).items():
        if field in d and d[field] is None and source:
            d[field] = 0
    taxbase = add(d["NETPROFIT"], d["INCOME_TAX"])
    pre = d["TOTAL_PROFIT"]
    d["difference"] = sub(taxbase, pre)
    if d["difference"] is not None and abs(d["difference"]) > 0.02:
        d["issues"].append("合并利润勾稽不符")
        return d
    if pre is None and taxbase is not None:
        check = sub(
            add(d["OPERATE_PROFIT"], d["NONBUSINESS_INCOME"]), d["NONBUSINESS_EXPENSE"]
        )
        if (check is not None and abs(check - taxbase) > 0.02) or (
            check is None and not r.get("complete")
        ):
            d["issues"].append("缺利润总额，营业利润及营业外净额无法核对")
            return d
        d["TOTAL_PROFIT"] = taxbase
    d["ebit"] = add(d["TOTAL_PROFIT"], d["FE_INTEREST_EXPENSE"])
    d["checked"] = d["difference"] is not None and r.get("interest_checked") is True
    # Reviewed P&L amounts only, each component disjoint and net of capitalisation.
    da = r.get("da", {})
    components = (
        {"combined_ex_rou", "USERIGHT_ASSET_AMORTIZE"}
        if r.get("combined_ex_rou")
        else set(DA)
    )
    if (
        r.get("disjoint_expensed")
        and set(da) == components
        and all(number(v) and v >= 0 for v in da.values())
    ):
        d["da"] = sum(da.values())
    d["ebitda"] = add(d["ebit"], d.get("da"))
    for key in (
        "other_cost",
        "recurring",
        "lease_principal",
        "lease_interest",
        "maintenance",
        "net_borrowing",
        "after_tax_interest",
        "cash_normalization",
    ):
        d[key] = r.get(key)
    d["subtotal"] = sub(d["TOTAL_OPERATE_INCOME"], add(*(d[k] for k in COST)))
    d["reconstruction"] = add(
        sub(d["subtotal"], d["other_cost"]),
        d["recurring"],
    )
    adjustments = r.get("adjustments", [])
    ids = set()
    excluded = set()
    seen = set()
    for a in adjustments:
        key = a.get("id")
        identity = (a.get("field"), a.get("asset"), a.get("effect"))
        if (
            not key
            or identity in seen
            or not number(d.get(a.get("field")))
            or (
                a.get("field") in ("INVEST_INCOME", "FAIRVALUE_CHANGE_INCOME")
                and not a.get("asset")
            )
            or key in ids
            or a.get("field") not in CHECK
            or not number(a.get("effect"))
            or not a.get("reason")
            or not a.get("source")
            or a.get("status") != "APPROVED"
            or a.get("kind") not in ("非经营", "一次性经营")
            or (a["kind"] == "一次性经营" and not a.get("independent_review"))
            or any(
                e["event_id"] == key
                and (
                    e["review_status"] != "APPROVED"
                    or e["pretax_amount"] != a["effect"]
                )
                for e in events
            )
        ):
            d["issues"].append("损益调整重复或缺审核依据")
            return d
        seen.add(identity)
        ids.add(key)
        if a.get("asset"):
            excluded.add(a["asset"])
    if (
        r.get("complete")
        and d["checked"]
        and number(d["INVEST_INCOME"])
        and all(r.get("classification", {}).get(k) for k in CHECK)
        and d["scope"]
        and all(
            e["review_status"] == "REJECTED"
            or (e["review_status"] == "APPROVED" and e["event_id"] in ids)
            for e in events
        )
    ):
        d["applied"] = adjustments
        d["core"] = sub(d["ebit"], sum(a["effect"] for a in adjustments))
        core = r.get("core_da", {})
        if (
            d.get("da") is not None
            and set(core) == components
            and all(number(v) and 0 <= v <= da[k] for k, v in core.items())
        ):
            d["operating_da"] = sum(core.values())
            d["core_da"] = add(d["core"], d["operating_da"])
        d["excluded"] = sorted(excluded)
    return d


def capital(d, r, cap):
    # Point-in-time only. Current maturities include the current lease portion.
    d["market"] = cap
    d["cash_gap"] = sub(d["MONETARYFUNDS"], d["END_CCE"])
    d["liquidity"] = div(d["TOTAL_CURRENT_ASSETS"], d["TOTAL_CURRENT_LIAB"])
    d["nwc"] = sub(
        add(
            *(d[k] for k in ["ACCOUNTS_RECE", "NOTE_RECE", "INVENTORY", "PREPAYMENT"]),
            r.get("other_current_operating_assets"),
        ),
        add(
            d["ACCOUNTS_PAYABLE"],
            d["NOTE_PAYABLE"],
            d["CONTRACT_LIAB"],
            r.get("other_current_operating_liabilities"),
        ),
    )
    if not r.get("capital_checked"):
        return
    d["debt"] = add(
        *(
            d[k]
            for k in [
                "SHORT_LOAN",
                "LONG_LOAN",
                "BOND_PAYABLE",
                "LEASE_LIAB",
                "NONCURRENT_LIAB_1YEAR",
            ]
        ),
        r.get("other_debt"),
    )
    d["net"] = sub(d["END_CCE"], d["debt"])
    d["minority"] = r.get("minority_value", d["MINORITY_EQUITY"])
    d["book_proxy"] = "minority_value" not in r
    d["preferred"] = r.get("preferred_value")
    d["gross"] = add(cap, d["debt"], d["minority"], d["preferred"])
    d["traditional"] = sub(d["gross"], d["MONETARYFUNDS"])
    d["basic"] = sub(d["gross"], d["END_CCE"])
    if (
        not r.get("cash_disjoint")
        or d.get("excluded") != sorted(r.get("excluded_assets", {}))
        or "excluded_assets" not in r
    ):
        return
    d["excess"] = sub(
        add(r.get("free_cash"), r.get("liquid_outside_cash")), r.get("reserve")
    )
    assets = r["excluded_assets"]
    if set(assets).intersection(r.get("liquid_ids", [])) or not all(
        number(v) and v >= 0 for v in assets.values()
    ):
        d["issues"].append("非经营资产重复或价值无效")
        return
    d["nonop"] = sum(assets.values())
    d["excess_net"] = sub(d["excess"], d["debt"])
    d["net_ratio"] = div(d["excess_net"], cap)
    d["asset_ratio"] = div(d["nonop"], cap)
    d["ev"] = sub(d["gross"], add(d["excess"], d["nonop"]))
    d["capital"] = sub(r.get("operating_assets"), r.get("operating_liabilities"))
    d["capital_gap"] = sub(
        d["capital"],
        sub(add(d["TOTAL_EQUITY"], d["debt"]), add(d["excess"], r.get("nonop_book"))),
    )
    if d["capital"] is not None and (
        d["capital"] <= 0 or d["capital_gap"] is None or abs(d["capital_gap"]) > 0.02
    ):
        d["issues"].append("投入资本异常或未对平")
        d["capital"] = None


def period(data, p, kind, r):
    weights = terms(p, kind)
    d = data[p]
    out = {"period": p, "kind": kind, "terms": weights, "issues": list(d["issues"])}
    for k in (
        FLOW
        + PROFIT
        + [
            "da",
            "operating_da",
            "subtotal",
            "other_cost",
            "recurring",
            "reconstruction",
            "lease_principal",
            "lease_interest",
            "maintenance",
            "net_borrowing",
            "after_tax_interest",
            "cash_normalization",
        ]
    ):
        vals = [data.get(t, {}).get(k) for t in weights]
        out[k] = (
            sum(w * v for w, v in zip(weights.values(), vals))
            if all(map(number, vals))
            else None
        )
    parts = [data.get(t, {}) for t in weights]
    out["issues"] = list(
        dict.fromkeys(issue for a in parts for issue in a.get("issues", []))
    )
    if any(
        number(a.get("core"))
        and (
            not number(a.get("reconstruction"))
            or abs(a["core"] - a["reconstruction"]) > 0.02
        )
        for a in parts
    ):
        out["issues"].append("组成期间重构未对平")
    if len({a.get("scope") for a in parts if a.get("scope")}) > 1 or any(
        a.get("break") for a in parts
    ):
        out["issues"].append("合并范围变化，期间不可比")
        for k in PROFIT:
            out[k] = None
    if any(number(out[k]) and out[k] < 0 for k in ["da", "operating_da"]) or (
        number(out["operating_da"])
        and number(out["da"])
        and out["operating_da"] > out["da"] + 0.01
    ):
        out["issues"].append("折旧拆期异常")
        out["core_da"] = out["ebitda"] = None
    out["gap"] = sub(out["core"], out["reconstruction"])
    if number(out["gap"]) and abs(out["gap"]) > 0.02:
        out["issues"].append("核心利润重构差额待核")
    status = (
        "ESTIMATED"
        if any(a.get("review") == "ESTIMATED" for a in parts)
        else "VERIFIED"
    )
    out["status"] = {
        k: "UNAVAILABLE"
        if out[k] is None
        else "PARTIAL"
        if not all(a.get("checked") for a in parts)
        or (k.startswith("core") and (out["gap"] is None or out["issues"]))
        else status
        for k in PROFIT
    }
    g = out.get
    sales = g("TOTAL_OPERATE_INCOME")
    cfo = g("NETCASH_OPERATE")
    capex = g("CONSTRUCT_LONG_ASSET")
    out["fcf"] = sub(cfo, capex)
    out["conversion"] = div(cfo, g("NETPROFIT"))
    out["burden"] = div(capex, cfo)
    out["capex_da"] = div(capex, g("da"))
    out["capex_ebitda"] = div(capex, g("ebitda"))
    out["interest_cover"] = div(g("core"), g("FE_INTEREST_EXPENSE"))
    rate = r.get("tax_rate")
    out["nopat"] = (
        g("core") * (1 - rate)
        if number(rate) and 0 <= rate < 1 and number(g("core"))
        else None
    )
    # Normalized CFO excludes financing payments. Lease principal forms part of net borrowing.
    norm = add(cfo, g("cash_normalization"))
    out["fcff"] = sub(norm, capex)
    out["fcfe"] = sub(
        add(g("fcff"), g("net_borrowing")),
        add(g("lease_principal"), g("after_tax_interest")),
    )
    out["owner"] = sub(norm, g("maintenance"))
    out["lease_cash_fcf"] = sub(
        g("fcf"), add(g("lease_principal"), g("lease_interest"))
    )
    out["fcf_conversion"] = div(g("fcf"), g("core_da"))
    out["fcf_nopat"] = div(g("fcf"), g("nopat"))
    for k in PROFIT + ["nopat", "fcf", "owner"]:
        out[k + "_margin"] = div(g(k), sales)
    if kind != "TTM":
        return out
    previous = data.get(shift(p, -4), {})
    for k in STOCK + [
        "market",
        "cash_gap",
        "liquidity",
        "nwc",
        "debt",
        "net",
        "minority",
        "book_proxy",
        "preferred",
        "gross",
        "traditional",
        "basic",
        "excess",
        "nonop",
        "excess_net",
        "net_ratio",
        "asset_ratio",
        "ev",
        "capital_gap",
        "capital",
    ]:
        out[k] = d.get(k)
    for key, k, den in [
        ("dso", "ACCOUNTS_RECE", sales),
        ("dio", "INVENTORY", g("OPERATE_COST")),
        ("dpo", "ACCOUNTS_PAYABLE", g("OPERATE_COST")),
    ]:
        out[key] = div(add(d[k], previous.get(k)), den * 2 / 365 if den else None)
    out["ccc"] = sub(add(g("dso"), g("dio")), g("dpo"))
    out["nwc_delta"] = sub(g("nwc"), previous.get("nwc"))
    out["ar_ratio"] = div(g("ACCOUNTS_RECE"), sales)
    out["contract_ratio"] = div(g("CONTRACT_LIAB"), sales)
    out["ap_ratio"] = div(g("ACCOUNTS_PAYABLE"), g("OPERATE_COST"))
    out["nwc_ratio"] = div(g("nwc"), sales)
    out["leverage"] = div(g("debt"), g("core_da"))
    out["net_leverage"] = div(sub(g("debt"), g("END_CCE")), g("core_da"))
    if (
        previous.get("scope") == d.get("scope")
        and d.get("scope")
        and not d.get("break")
    ):
        out["average"] = div(add(d.get("capital"), previous.get("capital")), 2)
        out["turnover"] = div(sales, g("average"))
        out["roic"] = div(g("nopat"), g("average"))
        out["spread"] = sub(g("roic"), r.get("wacc"))
        out["tangible_roic"] = div(
            g("nopat"),
            sub(g("average"), div(add(d["GOODWILL"], previous.get("GOODWILL")), 2)),
        )
    if g("ev") is not None and g("ev") <= 0:
        out["issues"].append("经营企业价值非正")
    if (
        g("status")["core"] in ("ESTIMATED", "VERIFIED")
        and number(g("ev"))
        and g("ev") > 0
    ):
        for label, k in zip(
            ["ebit", "ebitda", "nopat", "fcff"], ["core", "core_da", "nopat", "fcff"]
        ):
            if len({tuple(part.get("excluded", [])) for part in parts}) != 1:
                out["issues"].append("剥离资产跨期不一致")
                break
            out[label + "_yield"] = div(g(k), g("ev"))
            out[label + "_multiple"] = div(g("ev"), g(k))
        equity = sub(g("market"), r.get("ordinary_excess"))
        out["cash_pe"] = (
            div(equity, r.get("ordinary_core")) if equity and equity > 0 else None
        )
        out["owner_yield"] = div(r.get("ordinary_owner"), equity)
    return out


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
    reviews = {}
    for p in periods:
        r = reviews[p] = reviewed(
            raw[p], config.get("reviews", {}).get(symbol, {}).get(p, {}), cutoff
        )
        events = [
            e
            for e in x["analysis"].get("events", [])
            if e["report_period"][:4] == p[:4] and e["report_period"] <= p
        ]
        doc = evidence(folder, symbol, p, x["generated_at"], raw[p]) if folder else None
        values[p] = merge(raw[p], doc)
        raw[p]["normalized"] = values[p]
        if doc:
            candidates[p] = list(adjustments(doc, x["analysis"].get("events", [])))
            if r and r["document_hash"] != doc.get("sha256"):
                r = reviews[p] = {}
        else:
            candidates[p] = config.get("candidates", {}).get(p, [])
        if p in income and not (doc and doc["published"] > income[p]["published"]):
            candidates[p].extend(api_entries(symbol, income[p], candidates[p]))
        d = data[p] = cumulative(values[p], r, events)
        d["break"] = r.get("structural_break")
        capital(d, r, x["market_cap"] if p == periods[0] else None)
    rows = []
    for p in periods:
        for kind in ["TTM", "单季"] + (["年度"] if p.endswith("12-31") else []):
            row = period(data, p, kind, reviews[p])
            row["beta"] = reference(row, values, raw, DA)
            bridge(row, raw, candidates)
            rows.append(row)
    rolling = {a["period"]: a for a in rows if a["kind"] == "TTM"}
    for p, a in rolling.items():
        prior = rolling.get(shift(p, -4), {})
        align(a, rolling, prior, raw)
        derived(a, rolling)
        enterprise_values(a, raw[p])
        for field, key in [
            ("TOTAL_OPERATE_INCOME", "sales"),
            ("core", "core"),
            ("fcf", "fcf"),
            ("ACCOUNTS_RECE", "ar"),
            ("INVENTORY", "inventory"),
        ]:
            a[key + "_growth"] = sub(div(a.get(field), prior.get(field)), 1)
        a["incremental"] = div(
            sub(a["nopat"], prior.get("nopat")),
            sub(a.get("average"), prior.get("average")),
        )
        a["nwc_growth"] = div(
            a["nwc_delta"],
            sub(a["TOTAL_OPERATE_INCOME"], prior.get("TOTAL_OPERATE_INCOME")),
        )
        margins = [rolling.get(shift(p, -i), {}).get("core_margin") for i in range(8)]
        if all(map(number, margins)):
            a["volatility"] = pstdev(margins)
    return rows, {p: raw[p] for p in periods}, data, reviews


def banking(x):
    fin = {}
    broker = x["company"].get("type") == "broker"
    for row in x["financial_metrics"]:
        if broker:
            fin[row["period"]] = {
                "revenue": row.get("TOTAL_OPERATE_INCOME"),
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


def score(item, peers, c):
    bank = item["bank"]
    heavy = item["heavy"]
    groups = c["bank"] if bank else c["metrics"] | (c["heavy_metrics"] if heavy else {})
    if item.get("broker"):
        groups = c["broker"]
    limits = c["ranges"] | (c["heavy_ranges"] if heavy else {})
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

    def admitted(row, key):
        if bank or "status" not in row:
            return True
        if key in ("ebitda_yield", "core_da_margin", "leverage"):
            return row["status"].get("core_da") == "VERIFIED"
        if key in (
            "ebit_yield",
            "nopat_yield",
            "fcff_yield",
            "core_margin",
            "roic",
            "incremental",
            "core_growth",
            "volatility",
            "interest_cover",
            "net_ratio",
            "turnover",
            "owner_margin",
        ):
            return row["status"].get("core") == "VERIFIED"
        return True

    for group, weights in groups.items():
        points = valid = 0
        for key, w in weights.items():
            v = a.get(key)
            if not number(v) or not admitted(a, key):
                missing.append(key)
                continue
            sample = [
                t[key]
                for t in peers
                if admitted(t, key)
                and number(t.get(key))
                and t.get("period") == a.get("period")
            ]
            hist = [t[key] for t in past if admitted(t, key) and number(t.get(key))]
            low, high = limits[key]
            scale = lambda z, low=low, high=high: max(
                0, min(1, (z - low) / (high - low))
            )
            factors = {"absolute": scale(v)}
            if len(sample) >= 3:
                factors["industry"] = percentile(v, sample)
            if len(hist) >= (5 if bank else 20):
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
            "score": points / valid if ratio >= c["minimum"] else None,
            "coverage": ratio,
        }

    def combine(keys):
        if all(scores[k]["score"] is not None for k in keys):
            return sum(scores[k]["score"] * c["weights"][k] for k in keys) / sum(
                c["weights"][k] for k in keys
            )

    quality = combine([k for k in groups if k != "价值"])
    price = scores["价值"]["score"]
    total = combine(groups)
    category = None
    if total is not None:
        if flags:
            total = min(c["risk_cap"], total)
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
        eligible=False,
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
        rows, raw, data, reviews = (banking(x), {}, {}, {}) if bank else history(x, c)
        out[s] = {
            "symbol": s,
            "name": company["name"],
            "market_date": (x.get("market_price") or {}).get("period"),
            "industry": company["industry"],
            "bank": bank,
            "broker": company.get("type") == "broker",
            "heavy": company["industry"] in c["heavy"],
            "rows": rows,
            "latest": next(iter(rows), {}),
            "raw": raw,
            "bridge": data,
            "reviews": reviews,
            "old": x["quality_screen"].get("score"),
            "alerts": [
                e["affected_asset"] + "损益待审核"
                for e in x["analysis"].get("events", [])
                if e["review_status"] == "PENDING_REVIEW"
            ],
        }
        if x["analysis"].get("regime", {}).get("status") in (
            "STRUCTURAL_CHANGE",
            "ACCOUNTING_ANOMALY",
        ):
            out[s]["alerts"].append("经营结构变化或会计异常，核查可比性")
        out[s]["alerts"].extend(
            reviews.get(out[s]["latest"].get("period"), {}).get("risks", [])
        )
    for s, item in out.items():
        peers = [
            t["latest"]
            for k, t in out.items()
            if k != s
            and t["industry"] == item["industry"]
            and t["bank"] == item["bank"]
        ]
        score(item, peers, c)
        if not item["bank"]:
            item["standard_scores"] = dimensions(item["latest"], c, item["heavy"])
        item["beta_score"] = (
            {"status": "NOT_APPLICABLE", "score": None, "coverage": None}
            if item["bank"]
            else beta_score(item["latest"], c, item["risks"])
        )
    return out
