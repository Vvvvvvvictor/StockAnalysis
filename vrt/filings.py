"""Reviewed disclosures. No approximations for missing line items."""

import re
from decimal import Decimal
from math import isclose, isfinite

from .readiness import current

SCOPES = ("consolidated", "parent")
CHECKS = {
    "total_assets": "TOTAL_ASSETS",
    "quarter_profit": "PARENTNETPROFIT_quarter",
    "equity": "TOTAL_EQUITY",
    "attributable": "PARENTNETPROFIT",
    "profit": "net_profit",
    "cfo": "NETCASH_OPERATE",
    "capex": "CONSTRUCT_LONG_ASSET",
    "deducted": "KCFJCXSYJLR",
    "revenue": "TOTALOPERATEREVE",
    "quarter_revenue": "TOTALOPERATEREVE_quarter",
    "pretax": "TOTAL_PROFIT",
    "tax": "INCOME_TAX",
}


def normalize(report: dict, quarterly=False) -> dict:
    if not re.fullmatch(
        r"https://[A-Za-z0-9.-]+/[A-Za-z0-9_./%-]+", report["url"]
    ) or not re.fullmatch("[a-f0-9]{64}", report["sha256"]):
        raise ValueError("invalid filing reference")
    if not report["period"].endswith(
        ("-03-31", "-06-30", "-09-30") if quarterly else "-12-31"
    ):
        raise ValueError("expected calendar FY")
    row = {k: report[k] for k in ("period", "published", "url", "sha256")}
    row.update(unit="元", currency="CNY", pages={}, scope="separate and consolidated")
    for scope in SCOPES:
        row[scope] = {}
        row["pages"][scope] = {}
        for key, pair in report[scope].items():
            if len(pair) not in (2, 3):
                raise ValueError("invalid cell")
            page, amount = pair[:2]
            scale = pair[2] if len(pair) == 3 else report["multiplier"]
            if (
                type(page) != int
                or page < 1
                or type(amount) not in (float, int)
                or not isfinite(amount)
                or scale not in (1, 10000, 1000000, 100000000)
            ):
                raise ValueError("invalid unit or page")
            row[scope][key] = (
                float(Decimal(str(amount)) * scale)
                if isinstance(amount, float) and scale != 1
                else amount * scale
            )
            row["pages"][scope][key] = page
        if not quarterly and not {"profit", "cash", "cfo"} <= row[scope].keys():
            raise ValueError("incomplete reviewed statement")
    if any(k.endswith("_pct") for k in row["consolidated"]):
        row["units"] = {
            k: "%" if k.endswith("_pct") else "元/股" if k == "ordinary_bvps" else "元"
            for k in row["consolidated"]
        }
    if "pillar" in report:
        supplement = normalize(report["pillar"], quarterly)
        if (
            supplement["period"] != row["period"]
            or supplement["published"] > row["published"]
        ):
            raise ValueError("pillar report period or disclosure mismatch")
        row["pillar"] = supplement
    return row


def reconcile(filing: dict, r: dict) -> dict:
    c = filing["consolidated"]
    conflicts = []
    missing = []
    for key, other in CHECKS.items():
        if key not in c:
            continue
        if r.get(other) is None:
            missing.append(other)
        elif not isclose(c[key], r[other], abs_tol=0.01, rel_tol=0):
            conflicts.append(other)
    supplemental = {
        "goodwill": "GOODWILL",
        "minority": "MINORITY_EQUITY",
        "cash": "END_CCE",
        "profit": "NETPROFIT",
        "interest_expense": "FE_INTEREST_EXPENSE",
        "minority_distributions": "SUBSIDIARY_PAY_DIVIDEND",
    }
    verified = []
    for key, other in supplemental.items():
        if key not in c or r.get(other) is None:
            continue
        if not isclose(c[key], r[other], abs_tol=0.01, rel_tol=0):
            conflicts.append(other)
        else:
            verified.append(other)
    result = dict(conflicts=conflicts, missing=missing, matched_detail_fields=verified)
    if "debt" in c:
        result["net_debt"] = c["debt"] - c["cash"]
    if (
        c.get("interest_expense") is not None
        and c["interest_expense"] > 0
        and "pretax" in c
    ):
        result["interest_coverage"] = (c["pretax"] + c["interest_expense"]) / c[
            "interest_expense"
        ]
    return result


def bridge(filing: dict, wacc: float) -> dict:
    """Operating cash flow excludes interest paid. Remove its tax shield, not interest twice."""
    c = filing["consolidated"]
    if c["pretax"] <= 0 or not 0 <= c["tax"] < c["pretax"]:
        raise ValueError("无法采用有效税率")
    tax = c["tax"] / c["pretax"]

    def investments(prefix):
        return sum(
            c[prefix + k]
            for k in (
                "debt_investments",
                "long_equity",
                "other_equity",
                "other_financial",
            )
        )

    def capital(prefix):
        return (
            c[prefix + "equity"]
            + c[prefix + "debt"]
            - c[prefix + "cash"]
            - investments(prefix)
        )

    invested = (capital("opening_") + capital("")) / 2
    if invested <= 0:
        raise ValueError("平均投入资本非正")
    nopat = (
        c["pretax"]
        + c["interest_expense"]
        - c["interest_income"]
        - c["investment_income"]
    ) * (1 - tax)
    shield = c["interest_expense"] * tax
    cash_interest = c["cfo_interest_received"] * (1 - tax)
    fcff = c["cfo"] - c["capex"] - shield - cash_interest
    return dict(
        tax_rate=tax,
        interest_tax_shield=shield,
        cash_interest_after_tax=cash_interest,
        fcff=fcff,
        net_debt=c["debt"] - c["cash"],
        non_operating=investments(""),
        minority=c["minority"],
        dividends_payable=c["payable_dividends"],
        average_capital=invested,
        nopat=nopat,
        roic=nopat / invested,
        roic_spread=nopat / invested - wacc,
        wacc=wacc,
    )


def assess(data: dict, metrics: list, health: dict, config: dict, symbol: str) -> list:
    reports = data.get("annual_filings", [])
    periods = {r["period"]: r for r in metrics}
    for f in reports:
        f.pop("reference_bridge", None)
        row = periods.get(f["period"], {})
        f["reconciliation"] = reconcile(f, row)
        if row:
            row["published"] = f["published"]
        approval = config.get("fcff_filings", {}).get(symbol)
        if not approval:
            # A separate indicative route. Never use a rejected revision, PDF search hit
            # or partially populated bridge to stand in for a reviewed calculation.
            rec = f["reconciliation"]
            if (
                not data.get("bank")
                and not data.get("broker")
                and not rec["missing"]
                and not rec["conflicts"]
                and {"END_CCE", "MINORITY_EQUITY", "FE_INTEREST_EXPENSE"}
                <= set(rec["matched_detail_fields"])
                and f.get("currency") == "CNY"
                and f.get("unit") == "元"
                and f.get("revision")
                and f.get("sha256")
                and all(
                    current(health.get(k, {}))
                    for k in (
                        "annual_filings",
                        "cash_flow_statements",
                        "income_statements",
                        "balance_sheets",
                        "cash_details",
                        "income_details",
                        "balance_details",
                        "financial_ratios",
                    )
                )
                and all(
                    row.get(k) is not None
                    for k in (
                        "NETCASH_OPERATE",
                        "CONSTRUCT_LONG_ASSET",
                        "TOTAL_PROFIT",
                        "INCOME_TAX",
                    )
                )
                and all(
                    k in f["consolidated"] for k in ("cfo", "capex", "pretax", "tax")
                )
            ):
                try:
                    f["reference_bridge"] = bridge(
                        f, config["scenarios"]["BASE_CASE"]["wacc"]
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    f["blocked"] = "未复核参考桥接缺项或无效 " + str(exc)
            continue
        if f["revision"] != approval:
            f["blocked"] = "年报摘录版本未经模型复核"
            continue
        if f["reconciliation"]["missing"] or f["reconciliation"]["conflicts"]:
            f["blocked"] = "年报与财务摘要缺项或不符"
            continue
        if any(
            not current(health[k])
            for k in [
                "annual_filings",
                "cash_flow_statements",
                "income_statements",
                "balance_sheets",
                "financial_ratios",
            ]
        ):
            f["blocked"] = "年报或复核数据未通过时效检查"
            continue
        try:
            f["bridge"] = bridge(f, config["scenarios"]["BASE_CASE"]["wacc"])
        except (KeyError, ValueError) as e:
            f["blocked"] = "缺少可核实的现金流桥接项 " + str(e)
    return reports
