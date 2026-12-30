"""Consolidated operating earnings with signed, traceable adjustments."""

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
        if (
            k not in RULES
            or record.get(k) is None
            or any(a["field"] == k and a["amount"] == record[k] for a in pdf)
        ):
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
    p = row["period"]
    terms = row["terms"]
    pending = row["pending"] = []
    lines = row["adjustments"] = []
    trading = {
        "TRADE_DISPOSAL": "INVEST_INCOME",
        "TRADE_FAIR_VALUE": "FAIRVALUE_CHANGE_INCOME",
    }
    for key, parent in trading.items():
        group = []
        for t, w in terms.items():
            source = raw.get(t, {}).get("normalized", {})
            if source.get(parent) is None:
                break
            for date in sorted(raw, reverse=True):
                if date > t or date[:4] != t[:4]:
                    continue
                doc = raw[date].get("document", {})
                notes = [i for i in doc.get("items", []) if i["field"] == key]
                if len(notes) != 1:
                    continue
                item = notes[0]
                amount = item["value"]
                if date != t:
                    proportion = div(amount, raw[date]["normalized"].get(parent))
                    if proportion is None or not 0 <= proportion <= 1:
                        break
                    amount = source[parent] * proportion
                reason = (
                    "附注提取"
                    if date == t
                    else "估算，沿用" + date + "交易性资产收益占比"
                )
                line = entry(
                    doc,
                    key,
                    item["page"],
                    item["label"],
                    amount,
                    "nonoperating",
                    reason,
                    item["excerpt"],
                    1,
                    t,
                )
                group.append(dict(line, weight=w, effect=-amount * w))
                break
        if len(group) == len(terms):
            lines.extend(group)
    for key in RULES:
        group = []
        for t, w in terms.items():
            value = raw.get(t, {}).get("normalized", {}).get(key)
            matches = [
                a
                for a in candidates.get(t, [])
                if a["field"] == key
                and value is not None
                and abs(a["amount"] - value) < 0.005
            ]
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
    row["joint_income"] = row.get("INVEST_JOINT_INCOME")
    row["retained"] = {k: row.get(k) for k in RETAIN}
    pending.append(
        "除列示单项外，投资及联营、补助、金融公允价值、商誉及信用减值暂留，重组及其他融资损益待核"
    )
    for category in ("nonoperating", "one_off"):
        effects = [a["effect"] for a in lines if a["category"] == category]
        row[category] = sum(effects) if effects else None
    if row.get("ebit") is None:
        pending.append("缺利润总额或费用化利息")
        return
    core = row["core"] = row["ebit"] + sum(a["effect"] for a in lines)
    row["core_period"] = p
    row["core_terms"] = terms
    row["core_margin"] = div(core, row.get("TOTAL_OPERATE_INCOME"))
    rate = div(row.get("INCOME_TAX"), row.get("TOTAL_PROFIT"))
    if rate is not None and 0 <= rate < 1:
        row["nopat"] = core * (1 - rate)
        row["tax_rate"] = rate
    else:
        row["tax_rate"] = 0.25
        row["nopat"] = core * 0.75
        pending.append("同期有效税率不可用，采用25%研究假设")
    # Independent cost subtotal plus identified recurring lines, no balancing plug.
    if row.get("subtotal") is not None:
        kept = {k: v for k, v in row["retained"].items() if v is not None}
        for key in ("FIN_INTEREST_COST", "FIN_FEE_COST"):
            if row.get(key) is not None:
                kept[key] = row[key]
            elif any(key in raw.get(t, {}).get("normalized", {}) for t in terms):
                pending.append("重构期间不全 " + key)
        for a in lines:
            key = {
                **trading,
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
        row["reconstruction_parts"] = kept
        row["reconstruction"] = row["subtotal"] + sum(kept.values())
        row["gap"] = round(core - row["reconstruction"], 2)
        row["gap_ratio"] = div(row["gap"], abs(core))
        missing = [k for k in RETAIN + ["其他财务损益"] if k not in kept]
        if missing:
            pending.append("重构未覆盖 " + "、".join(missing))
        if abs(row["gap"]) > 0.02:
            pending.append("重构未对平，核实未分类行、合并范围和费用口径")
    else:
        pending.append("收入或成本费用分项不齐，无法重构")
    if row["joint_income"] is not None:
        row["ex_joint_scenario"] = core - row["joint_income"]
    if (
        p.endswith(("06-30", "12-31"))
        and row.get("da") is not None
        and row.get("da_period") == p
    ):
        row["core_da_terms"] = terms
        row["da_parts"] = {
            k: row.get(k)
            for k in (
                "FA_IR_DEPR",
                "IA_AMORTIZE",
                "LPE_AMORTIZE",
                "USERIGHT_ASSET_AMORTIZE",
            )
        }
        row["rou_share"] = div(row.get("USERIGHT_ASSET_AMORTIZE"), row["da"])
        row["da_assumption"] = (
            "现金流折摊暂按全部费用化并归属核心，资本化、非经营及租赁口径待核"
        )
        row.update(
            core_da=core + row["da"],
            core_da_period=p,
            core_da_margin=div(core + row["da"], row.get("TOTAL_OPERATE_INCOME")),
        )


def enterprise_values(row):
    ev = row.get("ev")
    for label, key in (
        ("ebit", "core"),
        ("ebitda", "core_da"),
        ("nopat", "nopat"),
        ("fcff", "fcff"),
    ):
        row[label + "_yield"] = div(row.get(key), ev)
        row[label + "_multiple"] = div(ev, row.get(key)) if ev and ev > 0 else None
