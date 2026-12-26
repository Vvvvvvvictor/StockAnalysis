"""Read built snapshots offline. Emit one CSV row per active issuer."""

import argparse
import csv
import json
import sys
from pathlib import Path

from vrt.completeness import CORE
from vrt.store import ROOT, configure


def coverage(health, prefix):
    n = sum(health[k][prefix + "_available"] for k in CORE)
    d = sum(health[k][prefix + "_required"] for k in CORE)
    return f"{n}/{d}"


def audit(snapshot, before=None):
    company = snapshot["company"]
    q = snapshot["data_quality"]
    models = snapshot["valuation_models"]
    r = q["financial_ratios"]
    latest = max((q[k] for k in CORE), key=lambda i: i.get("period") or "")
    row = {
        "代码": company["symbol"],
        "名称": company["name"],
        "报告期": latest["period"],
        "公告日": latest["published"],
        "当期核心": coverage(q, "core"),
        "历史适用": coverage(q, "history"),
    }
    for k in CORE:
        info = q[k]
        row[k] = "/".join(
            [info["fetch_status"], info["freshness"], info["schema_status"]]
        )
    for k in ("annual_filings", "quarterly_filings"):
        row[k] = q[k].get("review_status", q[k]["status"])
    conflicts = set()
    actions = set()
    for k in ("forward_pe", "pb_roe", "fcff", "fcfe", "ddm", "normalized_pe", "sotp"):
        v = models.get(k)
        if not v:
            row[k] = "未配置"
            continue
        check = v["readiness"]
        conflicts.update(check["source_conflicts"])
        reason = check["blocking_reason"]
        if check["status"] == "BLOCKED":
            if "股本" in reason:
                actions.add("核对股本变动")
            if "结构变化" in reason:
                actions.add("复核经营结构")
            if k == "pb_roe" and any(
                name.startswith("bank.") for name in check["missing_required_fields"]
            ):
                actions.add("同步同季监管摘录")
            if k == "fcff":
                actions.add("复核桥接并审批")
            if k == "ddm":
                actions.add("核实母公司支付与参数")
            if (
                not r["period"]
                or r.get("missing_fields")
                and "TOTAL_SHARE" in r["missing_fields"]
            ):
                actions.add("定点补指标后复查")
            if q["daily_prices"]["status"] != "FRESH":
                actions.add("补当日行情后复查")
        row[k] = check["status"] + " " + (reason or check.get("path", ""))
    row["关键冲突"] = "|".join(sorted(conflicts)) or "未检出"
    row["处理建议"] = "|".join(sorted(actions)) or (
        "无需补采" if snapshot["primary"] else "需适配模型"
    )
    if before is not None:
        row["原主模型"] = before.get("primary") or "无"
        row["同输入变化"] = (
            "|".join(
                k + " " + old["status"] + " → " + models[k]["status"]
                for k, old in before["valuation_models"].items()
                if k in models and old["status"] != models[k]["status"]
            )
            or "无"
        )
    row["主模型"] = snapshot["primary"] or "无"
    return row


def export(snapshots, stream, baseline=None):
    writer = None
    for s, x in snapshots.items():
        row = audit(x, baseline[s] if baseline else None)
        if writer is None:
            writer = csv.DictWriter(stream, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    args = parser.parse_args()
    cfg = configure(ROOT / "config")
    export(
        {
            s: json.loads(
                (
                    args.site / "stocks" / s.replace(":", "-") / "research.json"
                ).read_text()
            )
            for s in cfg["providers"]["types"]
        },
        sys.stdout,
    )
