"""Signed contributions. Missing components stay in the residual."""

PROFIT = "TOTALOPERATEREVE -OPERATE_COST -OPERATE_TAX_ADD -SALE_EXPENSE -MANAGE_EXPENSE -RESEARCH_EXPENSE -FINANCE_EXPENSE ASSET_IMPAIRMENT_INCOME CREDIT_IMPAIRMENT_INCOME INVEST_INCOME FAIRVALUE_CHANGE_INCOME ASSET_DISPOSAL_INCOME OTHER_INCOME NONBUSINESS_INCOME -NONBUSINESS_EXPENSE -INCOME_TAX -MINORITY_INTEREST"
DIRECT = "SALES_SERVICES -BUY_SERVICES -PAY_STAFF_CASH -PAY_ALL_TAX RECEIVE_OTHER_OPERATE -PAY_OTHER_OPERATE RECEIVE_TAX_REFUND"
INDIRECT = "NETPROFIT ASSET_IMPAIRMENT credit_addback FA_IR_DEPR IA_AMORTIZE LPE_AMORTIZE USERIGHT_ASSET_AMORTIZE INVENTORY_REDUCE OPERATE_RECE_REDUCE OPERATE_PAYABLE_ADD INVEST_LOSS FAIRVALUE_CHANGE_LOSS DISPOSAL_LONGASSET_LOSS DT_ASSET_REDUCE DT_LIAB_ADD OTHER"


def bridge(a, b, key, fields, suffix):
    def delta(k):
        k += suffix
        if a.get(k) is not None and b.get(k) is not None:
            return a[k] - b[k]

    change = delta(key)
    if change is None:
        return {"reason": "缺少同期总额"}
    parts = {}
    missing = []
    for f in fields.split():
        k = f.lstrip("-")
        v = delta(k)
        if v is None:
            missing.append(k)
        else:
            parts[k] = -v if f.startswith("-") else v
    return dict(
        change=change,
        parts=parts,
        missing=missing,
        residual=change - sum(parts.values()),
    )


def attribution(fin, bank=False):
    index = {r["period"]: r for r in fin}
    result = {}
    for d, a in index.items():
        old = str(int(d[:4]) - 1) + d[4:]
        if old not in index:
            continue
        b = index[old]
        for mode, suffix in [
            ("FY" if d.endswith("12-31") else "YTD", ""),
            ("quarter", "_quarter"),
            ("TTM", "_ttm"),
        ]:
            if mode in result:
                continue
            profit = (
                "TOTALOPERATEREVE -BUSINESS_MANAGE_EXPENSE -CREDIT_IMPAIRMENT_LOSS -ASSET_IMPAIRMENT_LOSS -INCOME_TAX -MINORITY_INTEREST"
                if bank
                else PROFIT
            )
            rec = dict(period=d, prior=old)
            for name, key, fields in [
                ("profit", "PARENTNETPROFIT", profit),
                ("direct", "NETCASH_OPERATE", DIRECT),
                ("indirect", "NETCASH_OPERATE", INDIRECT),
                (
                    "cash",
                    "CCE_ADD",
                    "NETCASH_OPERATE NETCASH_INVEST NETCASH_FINANCE RATE_CHANGE_EFFECT",
                ),
            ]:
                rec[name] = bridge(a, b, key, fields, suffix)
                if name == "indirect" and not any(
                    k in rec[name].get("parts", {})
                    for k in (
                        "FA_IR_DEPR",
                        "INVENTORY_REDUCE",
                        "ASSET_IMPAIRMENT",
                        "OPERATE_RECE_REDUCE",
                    )
                ):
                    rec[name] = dict(reason="缺少可比间接法调节表")
            if not bank and all(
                r.get("TOTALOPERATEREVE" + suffix)
                and r.get("OPERATE_COST" + suffix) is not None
                for r in (a, b)
            ):
                rec["gross_margin_change"] = (
                    b["OPERATE_COST" + suffix] / b["TOTALOPERATEREVE" + suffix]
                    - a["OPERATE_COST" + suffix] / a["TOTALOPERATEREVE" + suffix]
                )
            result[mode] = rec
        if len(result) == 4:
            break
    return result
