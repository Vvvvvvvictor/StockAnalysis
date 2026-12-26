"""Event dates refer to the quarter of recognition, never the extraction window."""

import re
from datetime import date
from math import isclose, isfinite

FIELDS = """symbol report_period publication_date event_id accounting_item affected_asset
pretax_amount tax_effect attributable_amount cash_or_noncash operating_or_nonoperating
included_in_reported_profit included_in_statutory_adjusted_profit recurrence_probability
expected_recurring_amount source_url source_page document_hash review_status justification""".split()


def events(symbol, entries, rules, as_of):
    seen = set()
    for e in entries:
        if (
            e["symbol"] != symbol
            or max(e["publication_date"], e.get("updated_at", "")) > as_of
        ):
            continue
        if set(FIELDS) - e.keys() or e["review_status"] not in {
            "DETECTED",
            "PENDING_REVIEW",
            "APPROVED",
            "REJECTED",
        }:
            raise ValueError("invalid review record")
        period = e["report_period"]
        if not period.endswith(
            ("-03-31", "-06-30", "-09-30", "-12-31")
        ) or date.fromisoformat(period) > date.fromisoformat(e["publication_date"]):
            raise ValueError("event period")
        identity = (
            period,
            e["accounting_item"],
            e["affected_asset"],
            e["pretax_amount"],
        )
        if e["event_id"] in seen or identity in seen:
            raise ValueError("duplicate adjustment")
        seen.update([identity, e["event_id"]])
        if e["review_status"] == "APPROVED":
            if not e.get("reviewed_at") or e["reviewed_at"] < e["publication_date"]:
                raise ValueError("invalid review date")
            if e["reviewed_at"] > as_of:
                continue
            item = e["accounting_item"]
            if (
                item not in rules["eligible"]
                or item in rules["protected"]
                or e["operating_or_nonoperating"] != "nonoperating"
                or e["included_in_reported_profit"] is not True
                or type(e["included_in_statutory_adjusted_profit"]) is not bool
                or e["cash_or_noncash"] not in ("cash", "noncash")
                or not all(
                    e[k]
                    for k in (
                        "event_id",
                        "affected_asset",
                        "justification",
                        "reviewed_by",
                    )
                )
                or not e["source_url"].startswith("https://")
                or e["source_page"] < 1
                or not re.fullmatch("[0-9a-f]{64}", e["document_hash"])
            ):
                raise ValueError("unverified event")
            if item == "investment_impairment" and (
                e.get("asset_after_impairment", -1) < 0
                or e.get("future_investment_income") != 0
            ):
                raise ValueError("investment bridge required")
            keys = "pretax_amount tax_effect minority_effect attributable_amount expected_recurring_amount recurrence_probability".split()
            if not all(type(e.get(k)) in (float, int) and isfinite(e[k]) for k in keys):
                raise ValueError("missing tax or minority")
            p, t, m, a, r, prob = [e[k] for k in keys]
            if not (
                0 <= prob <= 1
                and p * t <= 0
                and abs(t) <= abs(p)
                and m * (p + t) >= 0
                and abs(m) <= abs(p + t)
                and isclose(p + t - m, a, abs_tol=0.01, rel_tol=0)
                and (prob or r == 0)
            ):
                raise ValueError("attribution mismatch")
        yield e


def normalize(fin, entries):
    for row in fin:
        end = row["period"]
        year = int(end[:4])
        for suffix, start in [
            ("", str(year - 1) + "-12-31"),
            ("_ttm", str(year - 1) + end[4:]),
            (
                "_quarter",
                str(year - 1) + "-12-31"
                if end.endswith("03-31")
                else end[:5]
                + {"06-30": "03-31", "09-30": "06-30", "12-31": "09-30"}.get(
                    end[5:], ""
                ),
            ),
        ]:
            raw = row.get("PARENTNETPROFIT" + suffix)
            row["reported_earnings" + suffix] = raw
            row["statutory_adjusted_earnings" + suffix] = row.get(
                "KCFJCXSYJLR" + suffix
            )
            active = [
                e
                for e in entries
                if start < e["report_period"] <= end
                and e["review_status"] == "APPROVED"
            ]
            row["normalized_operating_earnings" + suffix] = (
                raw
                + sum(
                    e["expected_recurring_amount"] - e["attributable_amount"]
                    for e in active
                )
                if raw is not None
                else None
            )
            row["adjustments" + suffix] = [e["event_id"] for e in active]
            row["recurring_earnings" + suffix] = row[
                "statutory_adjusted_earnings" + suffix
            ]
            row["adjusted_earnings" + suffix] = row[
                "normalized_operating_earnings" + suffix
            ]
            sales = row.get("TOTALOPERATEREVE" + suffix)
            costs = [
                row.get(k + suffix)
                for k in "OPERATE_COST SALE_EXPENSE MANAGE_EXPENSE RESEARCH_EXPENSE OPERATE_TAX_ADD".split()
            ]
            # Core contribution before financing, impairment and investment income.
            core = (
                sales - sum(costs)
                if sales and sales > 0 and None not in costs
                else None
            )
            row["core_profit" + suffix] = core
            row["core_margin" + suffix] = core / sales if core is not None else None
