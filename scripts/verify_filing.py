"""Check a locally downloaded PDF against the reviewed field map. No database writes."""

import argparse
import hashlib
import re
import subprocess
import tempfile
from pathlib import Path

import requests

from vrt.store import ROOT, configure


def verify(path: Path, report: dict):
    if hashlib.sha256(path.read_bytes()).hexdigest() != report["sha256"]:
        raise ValueError("PDF digest changed: review revision before importing")
    pages = (
        subprocess.check_output(
            ["pdftotext", "-layout", str(path.resolve()), "-"], timeout=60
        )
        .decode()
        .split("\f")
    )
    count = 0
    for scope in ["consolidated", "parent"]:
        for key, (page, value, *_) in report[scope].items():
            text = pages[page - 1].replace(",", "")
            if key == "debt" and value == 0:
                matched = "无有息负债" in text
            else:
                matched = re.search(
                    r"(?<![0-9.])"
                    + re.escape(
                        f"{value:.2f}" if isinstance(value, float) else str(value)
                    )
                    + r"(?![0-9.])",
                    text,
                )
            if not matched:
                raise ValueError((scope, key, page, value))
            count += 1
    return count


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("symbol")
    p.add_argument("period")
    p.add_argument(
        "pdf", type=Path, nargs="?", help="omit to download the configured report"
    )
    p.add_argument("--pillar", action="store_true")
    args = p.parse_args()
    report = next(
        f
        for f in configure(ROOT / "config")[
            "filings" if args.period.endswith("12-31") else "quarterly"
        ][args.symbol]
        if f["period"] == args.period
    )
    if args.pillar:
        report = report["pillar"]
    with tempfile.TemporaryDirectory() as folder:
        path = args.pdf
        if not path:
            response = requests.get(report["url"], timeout=60)
            response.raise_for_status()
            path = Path(folder) / "report.pdf"
            path.write_bytes(response.content)
        print(args.symbol, verify(path, report), "page values matched")
