"""Period-level requirements. Optional nulls remain visible, never imputed."""

from .forecast import COSTS, WC

CORE = {
    "financial_ratios": "EPSJB BPS TOTALOPERATEREVE PARENTNETPROFIT KCFJCXSYJLR ROEJQ TOTAL_SHARE",
    "cash_details": "END_CCE BEGIN_CCE CCE_ADD PAY_STAFF_CASH PAY_ALL_TAX",
    "income_details": "NETPROFIT",
    "balance_details": "TOTAL_PARENT_EQUITY SHARE_CAPITAL",
    "income_statements": "TOTAL_OPERATE_INCOME PARENT_NETPROFIT DEDUCT_PARENT_NETPROFIT TOTAL_PROFIT INCOME_TAX OPERATE_PROFIT",
    "balance_sheets": "TOTAL_ASSETS TOTAL_LIABILITIES TOTAL_EQUITY",
    "cash_flow_statements": "NETCASH_OPERATE NETCASH_INVEST NETCASH_FINANCE",
}
BANK = {
    # NPL balance is a supplemental disclosure. Audit it after same-period PDF reconciliation.
    "balance_details": "LOAN_ADVANCE",
    "income_details": "INTEREST_NI FEE_COMMISSION_NI BUSINESS_MANAGE_EXPENSE",
}
BANK_FIELDS = {
    "financial_ratios": "GROSSLOANS TOTALDEPOSITS NONPERLOAN BLDKBBL HXYJBCZL FIRST_ADEQUACY_RATIO NEWCAPITALADER NET_INTEREST_MARGIN NET_INTEREST_SPREAD REVENUE_RATIO",
    "balance_details": "DEPOSIT_INTERBANK IOFI_DEPOSIT LOAN_PBC",
    "income_details": BANK["income_details"],
}
GENERAL = {
    "balance_sheets": WC[:2],
    "balance_details": WC[2:],
    "income_details": COSTS,
    "cash_flow_statements": ("CONSTRUCT_LONG_ASSET",),
    "cash_details": ("SALES_SERVICES", "BUY_SERVICES"),
}
EXCLUDED = {
    "financial_ratios": "ROIC LD XSMLL MLR INTEREST_COVERAGE_RATIO",
    "balance_details": "TOTAL_CURRENT_ASSETS TOTAL_CURRENT_LIAB SHORT_LOAN LONG_LOAN",
    "cash_details": "RECEIVE_LOAN_CASH PAY_DEBT_CASH",
}


def requirements(k, kind, period):
    need = set(CORE[k].split())
    excluded = set()
    general = set(GENERAL.get(k, ()))
    if kind == "bank":
        need.update(BANK.get(k, "").split())
        excluded.update(general | set(EXCLUDED.get(k, "").split()))
    elif kind != "broker":
        need.update(general)
        if k == "cash_details" and period.endswith("12-31"):
            need.update(["FA_IR_DEPR", "IA_AMORTIZE"])
    if kind != "bank" and k == "financial_ratios":
        excluded.add("NON_PERFORMING_LOAN")
    return need, excluded


def window(end):
    suffix = ["03-31", "06-30", "09-30", "12-31"]
    last = int(end[:4]) * 4 + suffix.index(end[5:])
    return [f"{i // 4}-{suffix[i % 4]}" for i in range(last, last - 40, -1)]


def missing(row, fields):
    return sorted(k for k in fields if type(row.get(k)) not in (float, int))
