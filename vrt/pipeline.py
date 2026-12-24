import os
import time
import uuid

from .providers import PRICE, Provider, quality
from .snapshot import create
from .store import atomic, dump, now
from .web import build


def pipeline(db, cfg, a, symbols, keys):
    start = time.monotonic()
    summary = dict(
        run_id=uuid.uuid4().hex,
        started_at=now(),
        stocks_processed=len(symbols),
        datasets_cached=0,
        stocks_succeeded=0,
        stocks_failed=0,
        datasets_updated=0,
        datasets_stale=[],
        provider_errors=[],
        valuation_errors=[],
        build_status="SKIPPED",
        status="FAILED",
    )
    report = {}
    p = Provider(cfg["providers"])
    try:
        for s in symbols:
            for k in keys:
                status = p.update(db, s, k, a.full)
                summary["datasets_updated"] += int(status == "SUCCESS")
                summary["datasets_cached"] += int(status == "SKIPPED")
                if a.verbose:
                    print(dump(dict(symbol=s, module=k, status=status)), flush=True)
            report[s] = {
                k: quality(db, s, k, now(), cfg["data_quality"])
                for k in cfg["providers"]["datasets"]
            }
            for k, v in report[s].items():
                if k not in keys:
                    continue
                if v.get("error"):
                    summary["provider_errors"].append([s, k, v["error"]])
                if v["freshness"] == "STALE" or v["retained"]:
                    summary["datasets_stale"].append([s, k])
            required = set(keys) & {PRICE, "financial_ratios"}
            if required:
                ok = all(report[s][k]["status"] == "FRESH" for k in required)
            else:
                ok = any(report[s][k]["status"] == "FRESH" for k in keys)
            summary["stocks_succeeded" if ok else "stocks_failed"] += 1
        if a.cmd == "pipeline":
            with db:
                for s in cfg["stocks"]:
                    h = create(db, cfg, s)
                    if not h["model"]:
                        summary["valuation_errors"].append(s)

        summary["status"] = (
            "FAILED"
            if not summary["stocks_succeeded"]
            else "PARTIAL_SUCCESS"
            if any(
                summary[k]
                for k in (
                    "stocks_failed",
                    "provider_errors",
                    "datasets_stale",
                    "valuation_errors",
                )
            )
            else "SUCCESS"
        )
        if a.cmd == "update" and summary["datasets_cached"] == len(symbols) * len(keys):
            summary["status"] = "SKIPPED"
        if a.cmd == "pipeline":
            summary["build_status"] = "FAILED"
            build(db, cfg, a.site, dict(summary, build_status="SUCCESS"))
            summary["build_status"] = "SUCCESS"
    except Exception:
        summary["status"] = "FAILED"
        raise
    finally:
        summary.update(finished_at=now(), duration=round(time.monotonic() - start, 2))
        with db:
            db.execute(
                "insert into pipeline_runs values(?,?)",
                (summary["run_id"], dump(summary)),
            )
        atomic(a.data_dir / "pipeline_summary.json", dump(summary))
        atomic(a.data_dir / "data_quality_report.json", dump(report))
        if a.cmd == "pipeline":
            atomic(
                a.data_dir / "build_report.json",
                dump(dict(status=summary["build_status"], run_id=summary["run_id"])),
            )
            if summary["build_status"] == "SUCCESS":
                atomic(a.site / "pipeline_summary.json", dump(summary))
        print(dump(summary))
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
                f.write("### VRT\n\n```json\n" + dump(summary) + "\n```\n")
    return int(summary["status"] == "FAILED")
