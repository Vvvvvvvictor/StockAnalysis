"""Signed, provisional consolidated bridges. Never feed the reviewed ledger."""

from .operating_filings import INCOME
from .screen import div

# Only for nonfinancial issuers. Other income, associates, fair value and
# impairments stay in earnings unless an individual event is identified.
RULES = {
    "FE_INTEREST_INCOME": ("nonoperating", "暂视为资金利息，客户融资属性待核"),
    "NONBUSINESS_INCOME": ("nonoperating", "按营业外列报剥离，持续性待核"),
    "NONBUSINESS_EXPENSE": ("nonoperating", "按营业外列报剥离，持续性待核"),
    "ASSET_DISPOSAL_INCOME": ("one_off", "暂按非日常资产处置，频繁更新资产时需复核"),
}
RETAIN = [
    "INVEST_INCOME",
    "OTHER_INCOME",
    "FAIRVALUE_CHANGE_INCOME",
    "ASSET_IMPAIRMENT_INCOME",
    "CREDIT_IMPAIRMENT_INCOME",
]


def api_entries(symbol, record, pdf):
    """A database revision is evidence of a line, never of its PDF location."""
    if (
        record.get("provider") != "datacenter"
        or record.get("unit") != "元"
        or not record.get("revision")
    ):
        return
    source = {
        "symbol": symbol,
        "published": record["published"],
        "id": record["report"],
        "version": record["revision"],
        "sha256": record["revision"],
        "url": "https://datacenter-web.eastmoney.com/api/data/v1/get",
    }
    for label, k in INCOME.items():
        if k not in RULES or record.get(k) is None or any(a["field"] == k for a in pdf):
            continue
        category, reason = RULES[k]
        yield entry(
            source,
            k,
            None,
            label,
            record[k],
            category,
            "合并接口，PDF 行未定位。" + reason,
            f"{k}={record[k]}",
            1,
            record["period"],
        )


def adjustments(doc, events):
    """Persist alongside the versioned replay. Keep the printed sign and unit."""
    if doc.get("unit") != "CNY" or doc.get("scope") != "合并报表及附注候选":
        return
    for item in doc["items"]:
        k = item["field"]
        if (
            k not in RULES
            or item["section"] != "利润表"
            or item["value"] is None
            or not item["scale"]
        ):
            continue
        category, reason = RULES[k]
        yield entry(
            doc,
            k,
            item["page"],
            item["label"],
            item["value"],
            category,
            reason,
            item.get("excerpt", item["label"] + " " + item["printed"]),
            item["scale"],
            doc["period"],
        )
    for e in events:
        if (
            e["symbol"] != doc["symbol"]
            or e["document_hash"] != doc["sha256"]
            or e["source_url"] != doc["url"]
            or e["publication_date"] != doc["published"]
            or not e["included_in_reported_profit"]
            or e["operating_or_nonoperating"] != "nonoperating"
            or e["review_status"] not in ("APPROVED", "PENDING_REVIEW")
        ):
            continue
        field = e["accounting_item"]
        if field == "investment_impairment":
            hits = [
                i
                for i in doc["items"]
                if i["field"] == "EQUITY_IMPAIRMENT"
                and i["page"] == e["source_page"]
                and i["value"] == e["pretax_amount"]
            ]
            if len(hits) != 1:
                continue
            item = hits[0]
            quote = item["label"] + " " + item["printed"]
            label = item["label"]
        elif field == "disposal_gain":
            quote = e.get("excerpt")
            if not quote:
                continue
            label = "资本公积转投资收益"
        else:
            continue
        yield entry(
            doc,
            field,
            e["source_page"],
            e["affected_asset"] + " · " + label,
            e["pretax_amount"],
            "nonoperating",
            e["justification"],
            e.get("excerpt", quote),
            1,
            e["report_period"],
        )


def entry(doc, field, page, label, amount, category, reason, excerpt, scale, period):
    signed = -amount if field == "NONBUSINESS_EXPENSE" else amount
    return {
        "symbol": doc["symbol"],
        "period": period,
        "published": doc["published"],
        "id": doc["id"],
        "version": doc.get("version"),
        "sha256": doc["sha256"],
        "url": doc["url"],
        "page": page,
        "source": "PDF" if page else "API",
        "field": field,
        "label": label,
        "amount": amount,
        "signed": signed,
        "adjustment": -signed,
        "category": category,
        "reason": reason,
        "excerpt": excerpt,
        "scale": scale,
        "status": "PENDING_REVIEW",
        "confidence": "PARTIAL",
    }


def bridge(row, raw, candidates):
    b = row["beta"]
    p = row["period"]
    terms = row["terms"]
    pending = b["pending"] = []
    lines = b["adjustments"] = []
    for key in RULES:
        group = []
        for t, w in terms.items():
            matches = [a for a in candidates.get(t, []) if a["field"] == key]
            value = raw.get(t, {}).get("normalized", {}).get(key)
            if (
                len(matches) != 1
                or value is None
                or abs(matches[0]["amount"] - value) > 0.005
            ):
                pending.append(t + " " + key + " 缺项或版本未对平")
                break
            group.append(
                dict(matches[0], weight=w, effect=w * matches[0]["adjustment"])
            )
        else:
            lines.extend(group)
    seen = set()
    for entries in candidates.values():
        for a in entries:
            if a["field"] in RULES:
                continue
            t = a["period"]
            weight = sum(w for end, w in terms.items() if end[:4] == t[:4] and end >= t)
            ident = (t, a["field"], a["label"])
            if not weight or ident in seen:
                continue
            seen.add(ident)
            lines.append(dict(a, weight=weight, effect=weight * a["adjustment"]))
    b["joint_income"] = row.get("INVEST_JOINT_INCOME")
    b["retained"] = {k: row.get(k) for k in RETAIN}
    pending.append(
        "除列示单项外，投资及联营、补助、金融公允价值、商誉及信用减值暂留，重组及其他融资损益待核"
    )
    for category in ("nonoperating", "one_off"):
        effects = [a["effect"] for a in lines if a["category"] == category]
        b[category] = sum(effects) if effects else None
    if b.get("ebit") is None or not lines:
        pending.append("缺费用化利息、合并利润勾稽或完整调整证据")
        b["status"]["core"] = "UNAVAILABLE"
        return
    core = b["core"] = b["ebit"] + sum(a["effect"] for a in lines)
    b["core_period"] = p
    b["core_terms"] = terms
    b["status"]["core"] = "PARTIAL"
    b["core_margin"] = div(core, row.get("TOTAL_OPERATE_INCOME"))
    rate = div(row.get("INCOME_TAX"), row.get("TOTAL_PROFIT"))
    if rate is not None and 0 <= rate < 1:
        b["core_nopat"] = core * (1 - rate)
        b["tax_rate"] = rate
    # Independent cost subtotal plus identified recurring lines, no balancing plug.
    if row.get("subtotal") is not None:
        kept = {k: v for k, v in b["retained"].items() if v is not None}
        for key in ("FIN_INTEREST_COST", "FIN_FEE_COST"):
            if row.get(key) is not None:
                kept[key] = row[key]
            elif any(key in raw.get(t, {}).get("normalized", {}) for t in terms):
                pending.append("重构期间不全 " + key)
        for a in lines:
            key = {
                "investment_impairment": "ASSET_IMPAIRMENT_INCOME",
                "disposal_gain": "INVEST_INCOME",
            }.get(a["field"])
            if key in kept:
                kept[key] += a["effect"]
        if all(
            row.get(k) is not None
            for k in ("FINANCE_EXPENSE", "FE_INTEREST_EXPENSE", "FE_INTEREST_INCOME")
        ):
            kept["其他财务损益"] = (
                row["FE_INTEREST_EXPENSE"]
                - row["FE_INTEREST_INCOME"]
                - row["FINANCE_EXPENSE"]
            )
        b["reconstruction_parts"] = kept
        b["reconstruction"] = row["subtotal"] + sum(kept.values())
        b["gap"] = round(core - b["reconstruction"], 2)
        missing = [k for k in RETAIN + ["其他财务损益"] if k not in kept]
        if missing:
            pending.append("重构未覆盖 " + "、".join(missing))
        if abs(b["gap"]) > 0.02:
            pending.append("重构未对平，核实未分类行、合并范围和费用口径")
    else:
        pending.append("收入或成本费用分项不齐，无法重构")
    if b["joint_income"] is not None:
        b["ex_joint_scenario"] = core - b["joint_income"]
    if (
        p.endswith(("06-30", "12-31"))
        and b.get("da") is not None
        and b.get("da_period") == p
    ):
        b["core_da_terms"] = terms
        b["da_parts"] = {
            k: row.get(k)
            for k in (
                "FA_IR_DEPR",
                "IA_AMORTIZE",
                "LPE_AMORTIZE",
                "USERIGHT_ASSET_AMORTIZE",
            )
        }
        b["rou_share"] = div(row.get("USERIGHT_ASSET_AMORTIZE"), b["da"])
        b["da_assumption"] = (
            "现金流折摊暂按全部费用化并归属核心，资本化、非经营及租赁口径待核"
        )
        b.update(
            core_da=core + b["da"],
            core_da_period=p,
            core_da_margin=div(core + b["da"], row.get("TOTAL_OPERATE_INCOME")),
        )


def derived(row, rolling):
    b = row["beta"]
    end = next(
        (
            t
            for t in sorted(rolling, reverse=True)
            if str(int(row["period"][:4]) - 1) + "-12-31" <= t <= row["period"]
            and t.endswith(("06-30", "12-31"))
            and rolling[t]["beta"].get("core_da_period") == t
        ),
        None,
    )
    if end:
        matched = rolling[end]["beta"]
        if matched.get("core_da_period") == end:
            for k in (
                "core_da",
                "core_da_period",
                "core_da_margin",
                "core_da_terms",
                "da_parts",
                "rou_share",
                "da_assumption",
            ):
                b[k] = matched.get(k)
            b["matched_core"] = matched.get("core")
            b["matched_da"] = matched.get("da")
            b["matched_interest"] = any(
                a["field"] == "FE_INTEREST_INCOME"
                for a in matched.get("adjustments", [])
            )
    b["core_roic"] = div(b.get("core_nopat"), b.get("average_capital"))
    for k in (
        "core_da",
        "core_nopat",
        "core_margin",
        "core_da_margin",
        "core_roic",
        "core_basic_yield",
        "core_da_basic_yield",
        "core_nopat_basic_yield",
    ):
        b["status"][k] = "PARTIAL" if b.get(k) is not None else "UNAVAILABLE"


def enterprise_values(row, raw):
    """Pair each denominator with earnings from the same scope."""
    from .operating_beta import DEBT

    b = row["beta"]
    basic = b.get("basic")
    cash = row.get("END_CCE")
    funds = row.get("MONETARYFUNDS")
    costs = row.get("OPERATE_COST")
    inputs = b["capital_inputs"] = {
        k: row.get(k)
        for k in DEBT
        + [
            "market",
            "MINORITY_EQUITY",
            "PREFERRED_SHARES",
            "PERPETUAL_BOND",
            "END_CCE",
            "MONETARYFUNDS",
            "TRADE_FINASSET",
            "DERIVE_FINASSET",
            "OTHER_NONCURRENT_FINASSET",
            "OTHER_EQUITY_INVEST",
            "LONG_EQUITY_INVEST",
            "CREDITOR_INVEST",
            "OTHER_CREDITOR_INVEST",
            "OPERATE_COST",
        ]
    }
    for k in ("RESTRICTED_CASH", "WEALTH_PRODUCTS", "TIME_DEPOSITS"):
        items = [
            i
            for i in raw.get("document", {}).get("items", [])
            if i["field"] == k and i["paired"] and i["section"] == "附注"
        ]
        inputs[k] = items[0]["value"] if len(items) == 1 else None
    b["ev_missing"] = [k for k, v in inputs.items() if v is None]
    b["ev_assumptions"] = [
        "Basic EV = 市值 + 已列融资负债 + 少数及优先资本 − 期末现金等价物。",
        "估算以 30 天营业成本作必要储备上限，未校准。现金等价物视为可用，利息归属暂按资金收益。货币资金差额不能直接认定为受限现金。",
        "附注理财、定存及受限款仅作核对。投资、公允价值和联营损益保留，相关资产不另扣。",
    ]
    reasons = b["ev_blockers"] = []
    if basic is None:
        reasons.append("缺 Basic EV")
    if costs is None or costs <= 0:
        reasons.append("缺正值 OPERATE_COST TTM")
    restricted = inputs["RESTRICTED_CASH"]
    if (
        cash is None
        or funds is None
        or not 0 <= cash <= funds
        or (restricted is not None and not 0 <= restricted <= funds - cash)
    ):
        reasons.append("END_CCE、MONETARYFUNDS 与受限资金范围待核")
    if not any(a["field"] == "FE_INTEREST_INCOME" for a in b["adjustments"]):
        reasons.append("FE_INTEREST_INCOME 未完整剥离")
    estimated = None
    if not reasons:
        inputs["reserve"] = min(cash, costs * 30 / 365)
        estimated = basic + inputs["reserve"]
    verified = (
        row.get("ev")
        if row["status"]["core"] == "VERIFIED" and not row.get("issues")
        else None
    )
    tiers = row["ev_tiers"] = {}
    for name, ev in (
        ("basic", basic),
        ("estimated", estimated),
        ("verified", verified),
    ):
        strict = name == "verified"
        status = {"basic": "PARTIAL", "estimated": "ESTIMATED", "verified": "VERIFIED"}[
            name
        ]
        tier = tiers[name] = dict(
            value=ev, status=status if ev is not None else "UNAVAILABLE"
        )
        for key, label in (
            ("core", "ebit"),
            ("core_da", "ebitda"),
            ("core_nopat", "nopat"),
        ):
            profit = (
                row.get("nopat" if key == "core_nopat" else key)
                if strict
                else b.get(key)
            )
            if strict and key == "core_da" and row["status"]["core_da"] != "VERIFIED":
                profit = None
            if (
                name == "estimated"
                and key == "core_da"
                and not b.get("matched_interest")
            ):
                profit = None
            tier[label + "_yield"] = div(profit, ev)
            tier[label + "_multiple"] = (
                div(ev, profit) if ev is not None and ev > 0 else None
            )
            if not strict:
                for suffix in ("_yield", "_multiple"):
                    field = key + "_" + name + suffix
                    b[field] = tier[label + suffix]
                    b["status"][field] = (
                        "PARTIAL" if b[field] is not None else "UNAVAILABLE"
                    )
    if (
        estimated is not None
        and b.get("core_da") is not None
        and not b.get("matched_interest")
    ):
        b["ev_assumptions"].append(
            "Core EBITDA 同期资金利息未完整剥离，单独回退 Basic EV。"
        )
    b["ev_basis"] = (
        "estimated" if estimated is not None else "basic" if basic is not None else None
    )
    for label in ("ebit", "ebitda", "nopat"):
        basis = b["ev_basis"]
        if basis == "estimated" and label == "ebitda" and not b.get("matched_interest"):
            basis = "basic"
        b[label + "_basis"] = basis
        for suffix in ("_yield", "_multiple"):
            b["selected_" + label + suffix] = (
                tiers[basis][label + suffix] if basis else None
            )
