"""Reference calculations on disclosed line items, independent of reviewed bridges."""

from decimal import Decimal

from .screen import div

DEBT = "SHORT_LOAN LONG_LOAN LEASE_LIAB NONCURRENT_LIAB_1YEAR BOND_PAYABLE".split()
WC_ASSETS = (
    "ACCOUNTS_RECE PREPAYMENT INVENTORY NOTE_RECE CONTRACT_ASSET FINANCE_RECE".split()
)
WC_LIABS = "ACCOUNTS_PAYABLE CONTRACT_LIAB NOTE_PAYABLE ADVANCE_RECEIVABLES".split()
EXTRA = "TRADE_FINASSET_NOTFVTPL CONTRACT_ASSET FINANCE_RECE OTHER_NONCURRENT_FINASSET OTHER_EQUITY_INVEST CREDITOR_INVEST OTHER_CREDITOR_INVEST OTHER_CURRENT_ASSET OTHER_CURRENT_LIAB DERIVE_FINASSET TOTAL_PARENT_EQUITY PREFERRED_SHARES PERPETUAL_BOND TOTAL_ASSETS".split()


def merge(raw, doc):
    values = {k: v for k, v in raw.items() if k.isupper() and v is not None}
    sources = {}
    if doc and (
        doc.get("unit", "CNY") != "CNY"
        or doc.get("scope", "合并报表及附注候选") != "合并报表及附注候选"
    ):
        doc = None
    if doc:
        # Tax components must reconcile to consolidated income tax.
        tax = {}
        for item in doc["items"]:
            if (
                item["section"] == "附注"
                and item["paired"]
                and item["value"] is not None
            ):
                tax.setdefault(item["field"], []).append(item)
        keys = ("CURRENT_TAX", "DEFERRED_TAX")
        if "INCOME_TAX" in values and all(len(tax.get(k, [])) == 1 for k in keys):
            if (
                abs(sum(tax[k][0]["value"] for k in keys) - values["INCOME_TAX"])
                <= 0.02
            ):
                for key in keys:
                    item = tax[key][0]
                    if key not in values:
                        values[key] = item["value"]
                        sources[key] = (
                            f"PDF {doc['id']} p.{item['page']} PARTIAL 所得税合计相符"
                        )
        # Only complete current/prior pairs in a cross-checked consolidated table.
        # Ambiguous single cells stay pending, even when plausible.
        for item in doc["items"]:
            section = item["section"]
            k = item["field"]
            if (
                section not in ("资产负债表", "利润表", "现金流量表")
                or not item["paired"]
                or item["value"] is None
            ):
                continue
            peers = [a for a in doc["items"] if a["section"] == section]
            if k in ("FIN_INTEREST_COST", "FIN_FEE_COST"):
                checks = item.get("checks", {})
                if (
                    k not in values
                    and {"TOTAL_OPERATE_INCOME", "OPERATE_PROFIT"} <= checks.keys()
                    and all(
                        values.get(field) == amount for field, amount in checks.items()
                    )
                    and sum(a["field"] == k for a in peers) == 1
                ):
                    values[k] = item["value"]
                    sources[k] = (
                        f"PDF {doc['id']} p.{item['page']} PARTIAL 合并收入及营业利润核对"
                    )
                continue
            if (
                k == "LIAB_EQUITY"
                or k in values
                or doc["published"] < raw["published"]
                or len({a["field"] for a in peers if a["status"] == "MATCHED"}) < 2
                or any(a["status"] == "CONFLICT" for a in peers)
                or sum(a["field"] == k for a in peers) != 1
            ):
                continue
            values[k] = item["value"]
            sources[k] = f"PDF {doc['id']} p.{item['page']} ESTIMATED"
    alias = "TRADE_FINASSET_NOTFVTPL"
    if alias in values:
        if "TRADE_FINASSET" not in values:
            values["TRADE_FINASSET"] = values[alias]
            sources["TRADE_FINASSET"] = sources.get(alias, alias)
        elif values[alias] != values["TRADE_FINASSET"]:
            del values["TRADE_FINASSET"]
            sources["TRADE_FINASSET"] = "CONFLICT"
    if (
        "MINORITY_EQUITY" not in values
        and {"TOTAL_EQUITY", "TOTAL_PARENT_EQUITY"} <= values.keys()
    ):
        values["MINORITY_EQUITY"] = (
            values["TOTAL_EQUITY"] - values["TOTAL_PARENT_EQUITY"]
        )
        sources["MINORITY_EQUITY"] = "TOTAL_EQUITY − TOTAL_PARENT_EQUITY"
    raw["sources"] = sources
    if doc:
        raw["document"] = doc
    return values


def comparative_da(current, previous, keys):
    """Use only the prior column printed in this TTM endpoint's own statement."""
    fields = {}
    for i in current.get("document", {}).get("items", []):
        key = i["field"]
        if key not in (*keys, "IR_DEPR"):
            continue
        if key in fields or i["status"] != "MATCHED" or not i.get("comparison_printed"):
            return False
        fields[key] = float(
            Decimal(i["comparison_printed"].replace(",", "").replace("−", "-"))
            * i["scale"]
        )
    if "IR_DEPR" in fields and keys[0] in fields:
        fields[keys[0]] += fields["IR_DEPR"]
    return all(
        k in previous and k in fields and abs(previous[k] - fields[k]) < 0.005
        for k in keys
    )


def depreciation(values, raw, keys, reconciled=False):
    items = raw.get("document", {}).get("items", [])
    combined = [i for i in items if i["field"] == "COMBINED_DA"]
    if combined:
        if (
            len(combined) == 1
            and combined[0]["status"] == "MATCHED"
            and not any(k in values for k in keys[1:])
        ):
            return values.get(keys[0])
        return None
    if not reconciled and any(
        i["field"] in keys and i["status"] == "CONFLICT" for i in items
    ):
        return None
    # The provider's FA_IR_DEPR already includes investment property.
    if all(values.get(k, -1) >= 0 for k in keys):
        fa, ir = values.get("OILGAS_BIOLOGY_DEPR"), values.get("IR_DEPR")
        if fa is not None and ir is not None and abs(fa + ir - values[keys[0]]) > 0.02:
            return None
        return sum(values[k] for k in keys)


def reference(row, values, raw, da_keys):
    p = row["period"]
    v = values[p]
    result = {
        "ebit": row["ebit"],
        "fcf": row["fcf"],
        "trading": v.get("TRADE_FINASSET"),
    }
    assumptions = []
    result["ebit_status"] = row["status"]["ebit"]
    if row["kind"] in ("年度", "TTM"):
        weights = row.get("terms", {p: 1})
        parts = []
        for t, w in weights.items():
            prior = values.get(t, {})
            matched = w == -1 and comparative_da(raw.get(p, {}), prior, da_keys)
            if matched:
                assumptions.append(t + " 折摊按本期报告比较列逐项核对，保留原披露版本")
            parts.append(depreciation(prior, raw.get(t, {}), da_keys, matched))
        if all(x is not None for x in parts):
            amount = sum(w * x for w, x in zip(weights.values(), parts))
            if amount >= 0:
                result.update(da=amount, da_period=p, da_terms=weights)
                assumptions.append(p + " 现金流补充表折摊，未核损益归属")
                if result["ebit"] is not None:
                    result["ebitda"] = result["ebit"] + amount
                    result["ebitda_period"] = p
    if row["kind"] == "TTM":
        debt = [v[k] for k in DEBT if k in v]
        result["omitted_debt"] = [k for k in DEBT if k not in v]
        if debt and all(x >= 0 for x in debt):
            result["debt"] = sum(debt)
            assumptions.append(
                "仅计披露融资行，含一年内到期整行。少数及优先资本按已列账面额"
            )
            if "END_CCE" in v:
                result["net"] = v["END_CCE"] - sum(debt)
            if row["market"] is not None and "MINORITY_EQUITY" in v:
                gross = (
                    row["market"]
                    + sum(debt)
                    + v["MINORITY_EQUITY"]
                    + sum(
                        v[k] for k in ("PREFERRED_SHARES", "PERPETUAL_BOND") if k in v
                    )
                )
                for key, cash in [
                    ("basic", "END_CCE"),
                    ("traditional", "MONETARYFUNDS"),
                ]:
                    if cash in v:
                        result[key] = gross - v[cash]
        result["omitted_nwc"] = [k for k in WC_ASSETS + WC_LIABS if k not in v]
        if {
            "ACCOUNTS_RECE",
            "PREPAYMENT",
            "ACCOUNTS_PAYABLE",
            "CONTRACT_LIAB",
            "INVENTORY",
        } <= v.keys():
            result["nwc"] = sum(v[k] for k in WC_ASSETS if k in v) - sum(
                v[k] for k in WC_LIABS if k in v
            )
            assumptions.append("基础营运资本仅含披露明细，票据融资及预收按独立列报处理")
        result["nwc_ratio"] = div(result.get("nwc"), row["TOTAL_OPERATE_INCOME"])
        result["ebit_yield"] = div(result.get("ebit"), result.get("basic"))
        result["ebitda_yield"] = div(result.get("ebitda"), result.get("basic"))
    result["assumptions"] = assumptions
    result["status"] = {
        k: ("UNAVAILABLE" if result.get(k) is None else "ESTIMATED")
        for k in (
            "da",
            "ebitda",
            "trading",
            "fcf",
            "debt",
            "net",
            "traditional",
            "basic",
            "nwc",
            "ebit_yield",
            "ebitda_yield",
        )
    }
    result["status"]["ebit"] = result.pop("ebit_status")
    if result["fcf"] is not None:
        result["status"]["fcf"] = "PARTIAL"
    if result["trading"] is not None:
        result["status"]["trading"] = "PARTIAL"
    return result


def beta_score(row, c, risks):
    refs = row.get("beta", {})
    points = coverage = 0
    for k, w in c["beta"].items():
        value = refs.get("selected_" + k, refs.get(k, row.get(k)))
        if value is None:
            continue
        lo, hi = c["ranges"][k]
        share = min(1, max(0, (value - lo) / (hi - lo)))
        points += abs(w) * (share if w > 0 else 1 - share)
        coverage += abs(w)
    total = sum(map(abs, c["beta"].values()))
    ratio = coverage / total
    return {
        "coverage": ratio,
        "score": min(c["risk_cap"] if risks else 100, 100 * points / total)
        if ratio >= 0.8
        and refs.get("selected_ebit_yield", refs.get("ebit_yield")) is not None
        else None,
    }


def align(row, rolling, previous, raw):
    """Carry the result of a complete calculation, never a component."""
    b = row["beta"]
    p = row["period"]
    candidates = [
        t
        for t in sorted(rolling, reverse=True)
        if t <= p
        and (t == p or t.endswith(("06-30", "12-31")))
        and int(t[:4]) >= int(p[:4]) - 1
    ]
    for key in ("da", "ebitda"):
        for t in candidates:
            src = rolling[t]["beta"]
            if src.get(key + "_period") != t or src.get(key) is None:
                continue
            if t != p and (
                p.endswith("12-31") or (not t.endswith("12-31") and t[:4] != p[:4])
            ):
                continue
            b[key] = src[key]
            b[key + "_period"] = t
            b[key + "_terms"] = rolling[t]["terms"]
            b["status"][key] = "ESTIMATED" if key == "ebitda" else "PARTIAL"
            if key == "ebitda":
                b["matched_ebit"] = src["ebit"]
            if t != p:
                b["assumptions"].append(
                    key.upper()
                    + " 沿用截至 "
                    + t
                    + " 的完整期间，现金流折摊未核损益归属"
                )
            break
    b["ebitda_yield"] = div(b.get("ebitda"), b.get("basic"))
    for k in ("ebit", "ebitda"):
        b["ev_" + k] = div(b["basic"], b.get(k)) if (b.get("basic") or 0) > 0 else None
    b["interest_cover"] = div(b.get("ebit"), row.get("FE_INTEREST_EXPENSE"))
    rate = div(row.get("INCOME_TAX"), row.get("TOTAL_PROFIT"))
    if rate is not None and 0 <= rate < 1 and b.get("ebit") is not None:
        b["nopat"] = b["ebit"] * (1 - rate)

    b["nopat_yield"] = div(b.get("nopat"), b.get("basic"))

    def capital(r):
        net = r.get("beta", {}).get("net")
        if net is not None and r.get("TOTAL_EQUITY") is not None:
            return r["TOTAL_EQUITY"] - net

    start, end = capital(previous), capital(row)
    if start is not None and end is not None:
        avg = (start + end) / 2
        b["average_capital"] = avg
        b["roic"] = div(b.get("nopat"), avg)
        b["turnover"] = div(row.get("TOTAL_OPERATE_INCOME"), avg)
    for key in (
        "ebitda_yield",
        "ev_ebit",
        "ev_ebitda",
        "interest_cover",
        "nopat",
        "roic",
        "turnover",
    ):
        b["status"][key] = "ESTIMATED" if b.get(key) is not None else "UNAVAILABLE"
    b["frequency"] = {}
    for key in ("da", "ebitda"):
        end = b.get(key + "_period")
        if end:
            month = end[5:7]
            b["frequency"][key] = (
                "季度"
                if month in ("03", "09")
                else "半年"
                if month == "06"
                or rolling.get(end[:4] + "-06-30", {})
                .get("beta", {})
                .get(key + "_period")
                == end[:4] + "-06-30"
                else "年度"
            )
    b["disclosed"] = {
        t: raw.get(t, {}).get("document", {}).get("published")
        or raw.get(t, {}).get("published")
        for t in set(row["terms"])
        | set(b.get("da_terms", {}))
        | set(b.get("ebitda_terms", {}))
    }


def dimensions(row, config, heavy):
    """Standard basis alongside the strict score. Missing inputs keep their weight."""
    b = row.get("beta", {})
    groups = config["metrics"] | (config["heavy_metrics"] if heavy else {})
    limits = config["ranges"] | (config["heavy_ranges"] if heavy else {})
    estimated = {}
    for group, weights in groups.items():
        total = sum(map(abs, weights.values()))
        points = valid = 0
        for k, w in weights.items():
            value = b.get(k, row.get(k))
            if (
                value is None
                or k.startswith("core")
                or k
                in ("incremental", "volatility", "leverage", "net_ratio", "fcff_yield")
            ):
                continue
            lo, hi = limits[k]
            fraction = min(1, max(0, (value - lo) / (hi - lo)))
            points += abs(w) * (fraction if w > 0 else 1 - fraction)
            valid += abs(w)
        estimated[group] = dict(
            coverage=valid / total,
            score=100 * points / total if valid / total >= config["minimum"] else None,
        )
    return estimated
