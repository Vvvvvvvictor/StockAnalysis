"""Resolve reported line items and non-overlapping depreciation components."""

from decimal import Decimal


DEBT = "SHORT_LOAN LONG_LOAN LEASE_LIAB NONCURRENT_LIAB_1YEAR BOND_PAYABLE".split()
WC_ASSETS = (
    "ACCOUNTS_RECE PREPAYMENT INVENTORY NOTE_RECE CONTRACT_ASSET FINANCE_RECE".split()
)
WC_LIABS = "ACCOUNTS_PAYABLE CONTRACT_LIAB NOTE_PAYABLE ADVANCE_RECEIVABLES".split()
EXTRA = "TRADE_FINASSET_NOTFVTPL CONTRACT_ASSET FINANCE_RECE OTHER_NONCURRENT_FINASSET OTHER_EQUITY_INVEST CREDITOR_INVEST OTHER_CREDITOR_INVEST OTHER_NONCURRENT_ASSET NONCURRENT_ASSET_1YEAR OTHER_CURRENT_ASSET OTHER_CURRENT_LIAB DERIVE_FINASSET TOTAL_PARENT_EQUITY PREFERRED_SHARES PERPETUAL_BOND TOTAL_ASSETS".split()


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
            peers = [a for a in doc["items"] if a["section"] == section and a["paired"]]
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
                or len({a["field"] for a in peers if a["status"] == "MATCHED"}) < 2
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


def depreciation(values, raw, keys):
    items = raw.get("document", {}).get("items", [])
    combined = [i for i in items if i["field"] == "COMBINED_DA"]
    if combined:
        if (
            len(combined) == 1
            and combined[0]["status"] == "MATCHED"
            and not any(k in values for k in keys[1:])
        ):
            return values.get(keys[0])
        if (
            len(combined) == 1
            and combined[0].get("value") == values.get(keys[0])
            and "使用权" in combined[0].get("label", "")
            and keys[-1] not in values
            and keys[1] in values
        ):
            return sum(values[k] for k in keys[:-1] if k in values)
        return None
    reported = [i for i in items if i["field"] == "SUPPLEMENT_DA"]
    if len(reported) == 1 and not any(k in values for k in keys[1:3]):
        base = reported[0]["value"]
        lease = reported[0]["lease"]
        if (base > 0 and lease >= 0 and values.get(keys[0], base) == base
                and values.get(keys[-1]) == lease):
            return base + lease
    # The provider's FA_IR_DEPR already includes investment property.
    if all(k in values for k in keys[:2]) and all(values.get(k, 0) >= 0 for k in keys):
        fa, ir = values.get("OILGAS_BIOLOGY_DEPR"), values.get("IR_DEPR")
        if fa is not None and ir is not None and abs(fa + ir - values[keys[0]]) > 0.02:
            return None
        return sum(values[k] for k in keys if k in values)
