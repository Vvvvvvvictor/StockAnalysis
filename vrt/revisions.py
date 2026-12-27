"""Interpret archived notices without rewriting the source or its publication date."""

import re

from .completeness import window

# Only explicit financial subjects narrow the scope. Unspecified corrections
# require review for consumed periods, never a change to dataset freshness.
SUBJECTS = {
    "归母盈利": "PARENTNETPROFIT PARENT_NETPROFIT EPSJB ROEJQ",
    "净利润": "PARENTNETPROFIT PARENT_NETPROFIT NETPROFIT EPSJB ROEJQ",
    "扣非": "KCFJCXSYJLR DEDUCT_PARENT_NETPROFIT EPSKCJB",
    "每股收益": "EPSJB EPSKCJB",
    "股本": "TOTAL_SHARE SHARE_CAPITAL EPSJB BPS",
    "营业总收入": "TOTALOPERATEREVE TOTAL_OPERATE_INCOME",
    "营业利润": "OPERATE_PROFIT",
    "营业成本": "OPERATE_COST",
    "营业收入": "TOTALOPERATEREVE TOTAL_OPERATE_INCOME",
    "经营现金流": "NETCASH_OPERATE",
    "经营活动现金流": "NETCASH_OPERATE",
    "其他权益工具": "OTHER_EQUITY_TOOL",
    "优先股": "PREFERRED_SHARES",
    "永续债": "PERPETUAL_BOND",
    "净资产": "BPS TOTAL_PARENT_EQUITY ROEJQ TOTAL_EQUITY",
    "存货": "INVENTORY",
    "总资产": "TOTAL_ASSETS",
    "所得税": "INCOME_TAX",
}

PROFIT = set("PARENTNETPROFIT PARENT_NETPROFIT NETPROFIT EPSJB".split())
QUALITY = set("KCFJCXSYJLR DEDUCT_PARENT_NETPROFIT NETCASH_OPERATE EPSKCJB".split())
TREND = set(
    "TOTALOPERATEREVE TOTAL_OPERATE_INCOME OPERATE_COST SALE_EXPENSE MANAGE_EXPENSE RESEARCH_EXPENSE OPERATE_TAX_ADD".split()
)


def classify(e):
    title = e.get("title", "")
    if re.search("募集说明书|保荐书|公司章程|股东大会资料", title):
        return "普通公告", set()
    # 2023-058, p.1, shareholder type only. Original PDF and digest in docs/PAGES10.md.
    if (e.get("id"), e["report_period"], e["notice_date"]) == (
        "AN202310231602745683",
        "2023-09-30",
        "2023-10-24",
    ):
        return "文字更正", set()
    fields = {
        f for name, keys in SUBJECTS.items() if name in title for f in keys.split()
    }
    if "会计政策" in title:
        return "会计政策调整", None
    if (
        re.search(
            "重述|会计差错|追溯调整|财务数据|财务报表|现金流量表|利润表|资产负债表",
            title,
        )
        or fields
    ):
        return "财务数字待核", fields or None
    if re.search("文字|错别字|笔误|股东性质", title):
        return "文字更正", set()
    if re.search("格式|排版|页码", title):
        return "格式修订", set()
    if "补充" in title and not re.search("更正|修订", title):
        return "补充披露", set()
    return "修订范围待核", None


def review(e, row, columns, at):
    kind, fields = classify(e)
    if fields is not None:
        fields = fields.intersection(columns)
        if not fields:
            return
    notice = e["notice_date"]
    published = row.get("published", "")[:10]
    updated = (row.get("updated") or "")[:10]
    if notice > at[:10] or any(notice <= d <= at[:10] for d in (published, updated)):
        return
    return dict(
        period=e["report_period"],
        notice=notice,
        url=e.get("url"),
        kind=kind,
        fields=sorted(fields) if fields else ["*"],
        published=published,
        updated=updated or None,
    )


def ttm(period):
    if period.endswith("12-31"):
        return {period}
    year = str(int(period[:4]) - 1)
    return {period, year + "-12-31", year + period[4:]}


def blockers(m, path, periods, health):
    latest = periods["latest"]
    if not latest:
        return []
    rolling = ttm(latest)
    sample = periods.get("sample", [])
    quarters = window(latest)
    # Each quarter in the internal forecast also consumes the previous
    # cumulative period, and current earnings use the exact TTM bridge.
    quarterly = set(sample) if path == "internal" else set()
    for d in list(quarterly):
        if not d.endswith("03-31"):
            quarterly.add(window(d)[1])
    issues = set()
    for dataset, info in health.items():
        for r in info.get("revision_reviews", []):
            p = r["period"]
            keys = set(r["fields"])
            unknown = "*" in keys
            affects = (
                p == latest
                and dataset == "financial_ratios"
                and (unknown or "TOTAL_SHARE" in keys)
            )
            if path in ("ttm", "ordinary_eps", "historical_pe", "pe_ttm", "internal"):
                affects |= p in rolling and (unknown or bool(keys & PROFIT))
            if path in ("historical_pe", "pe_ttm", "internal"):
                affects |= p in rolling and (unknown or bool(keys & QUALITY))
                affects |= p == latest and bool(
                    keys & {"OTHER_EQUITY_TOOL", "PREFERRED_SHARES", "PERPETUAL_BOND"}
                )
                affects |= p in quarters[:25] and (unknown or bool(keys & TREND))
            if path == "internal":
                affects |= p in quarterly | rolling and (
                    unknown or bool(keys & (PROFIT | QUALITY | TREND))
                )
            if m == "historical_pe":
                # The first historic multiple can still use the previous year's TTM.
                affects |= p in quarters[:17] and (
                    unknown or bool(keys & (PROFIT | {"TOTAL_SHARE"}))
                )
            if m == "pb_roe":
                affects |= p == latest and (unknown or bool(keys & {"BPS", "ROEJQ"}))
            if path in ("annual", "ttm", "ordinary_eps", "internal"):
                affects |= p in quarters[:18] and bool(
                    keys
                    & {"OPERATE_PROFIT", "TOTALOPERATEREVE", "TOTAL_OPERATE_INCOME"}
                )
            if path == "annual":
                affects |= p == periods.get("annual") and (
                    unknown or bool(keys & {"EPSJB", "TOTAL_SHARE"})
                )
            if (
                path in ("reviewed_annual", "unreviewed_annual", "reviewed_quarter")
                or m == "rim"
            ):
                affects |= p in {periods.get("reviewed"), periods.get("annual")} or (
                    path == "reviewed_quarter" and p in rolling
                )
            if m == "dividend_reference":
                affects |= p in {f"{item['year']}-12-31" for item in sample} and (
                    unknown or bool(keys & (PROFIT | {"TOTAL_SHARE"}))
                )
            if affects:
                issues.add(f"{p} {dataset} {','.join(sorted(keys))} {r['kind']}")
    return sorted(issues)
