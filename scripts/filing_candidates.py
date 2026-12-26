"""Discover formal announcements and cross-check a supplied PDF. No approval or DB writes."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

from vrt.filings import CHECKS


def discover(snapshot, period):
    symbol = snapshot["company"]["symbol"].split(":")[1]
    for day in snapshot["announcements"]:
        for event in day["events"]:
            if (
                event["kind"] not in ("FORMAL", "REVISION")
                or event["report_period"] != period
            ):
                continue
            if any(t in event["title"] for t in ("摘要", "图解", "一图读懂", "解读")):
                continue
            match = re.fullmatch(
                r"https://data.eastmoney.com/notices/detail/"
                + symbol
                + r"/(AN[0-9]+)\.html",
                event["url"],
            )
            if match:
                yield dict(
                    event,
                    pdf_candidate="https://pdf.dfcfw.com/pdf/H2_" + match[1] + "_1.pdf",
                )


def inspect_pdf(snapshot, period, pdf):
    candidates = list(discover(snapshot, period))
    if not candidates:
        raise ValueError("no matching formal announcement")
    raw = pdf.read_bytes()
    pages = (
        subprocess.run(
            ["pdftotext", "-layout", "-", "-"],
            input=raw,
            capture_output=True,
            check=True,
            timeout=45,
        )
        .stdout.decode()
        .split("\f")
    )
    code = snapshot["company"]["symbol"].split(":")[1]
    title = {
        "03-31": "第一季度",
        "06-30": "半年度",
        "09-30": "第三季度",
        "12-31": "年度",
    }[period[5:]]
    cover = "".join(pages[0].split())
    if code not in cover or period[:4] + "年" + title + "报告" not in cover:
        raise ValueError("check issuer and report period")
    row = next(r for r in snapshot["financial_metrics"] if r["period"] == period)
    fields = {}
    for key, metric in {
        **CHECKS,
        "interest_expense": "FE_INTEREST_EXPENSE",
        "cash": "END_CCE",
        "minority": "MINORITY_EQUITY",
        "shares": "TOTAL_SHARE",
    }.items():
        value = row.get(metric)
        if value is None:
            continue
        # Locate exact yuan amounts only. Never infer scale, column or group scope.
        amount = f"{abs(value):,.2f}"
        matches = []
        for n, page in enumerate(pages, 1):
            for line in page.splitlines():
                if re.search(r"(?<![\d,.])" + re.escape(amount) + r"(?![\d,.])", line):
                    matches.append(dict(page=n, line=line.strip()))
        corroboration = {}
        for dataset, records in snapshot.get("financial_statements", {}).items():
            for record in records:
                if record["period"] == period and record.get(metric) is not None:
                    corroboration[dataset] = dict(
                        value=record[metric],
                        revision=record.get("revision"),
                        published=record.get("published"),
                        matches=record[metric] == value,
                    )
        fields[key] = dict(
            metric=metric, expected=value, hits=matches, cross_checks=corroboration
        )
    return dict(
        status="PENDING_REVIEW",
        symbol=snapshot["company"]["symbol"],
        period=period,
        announcements=candidates,
        sha256=hashlib.sha256(raw).hexdigest(),
        fields=fields,
        warnings=[
            "核对原文来源、披露日、单位、符号、合并与母公司、累计与单季、重复命中。未经审核不得入模。"
        ],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("period")
    parser.add_argument("--pdf", type=Path)
    args = parser.parse_args()
    snapshot = json.loads(args.snapshot.read_text())
    result = (
        inspect_pdf(snapshot, args.period, args.pdf)
        if args.pdf
        else list(discover(snapshot, args.period))
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
