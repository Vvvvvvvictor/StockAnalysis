"""Private completeness ledger and bounded repair queue."""

import argparse
import sqlite3
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from .completeness import CORE, missing, requirements, window
from .providers import Provider, due, report_events, statement_fields
from .revisions import review
from .store import ROOT, atomic, configure, connect, dump, now, rows


def cause(attempts):
    if not attempts:
        return "NEVER_FETCHED"
    a = attempts[-1]
    for tag in (
        "RATE_LIMITED",
        "CIRCUIT_OPEN",
        "NETWORK_ERROR",
        "API_EMPTY",
        "SCHEMA_MISMATCH",
        "BATCH_PARTIAL",
        "FIELD_MISSING",
        "HISTORY_INCOMPLETE",
        "SOURCE_CONFLICT",
    ):
        if tag in a["error"]:
            return tag
    if "circuit open" in a["error"]:
        return "CIRCUIT_OPEN"
    if "Timeout" in a["error"] or "ConnectionError" in a["error"]:
        return "NETWORK_ERROR"
    return {
        "MISSING": "API_EMPTY",
        "INVALID": "SCHEMA_MISMATCH",
        "SUCCESS": "HISTORY_INCOMPLETE",
    }.get(a["status"], "UNKNOWN")


def inspect(db, cfg, at, archive=None):
    details = []
    plan = []
    coverage = {k: Counter() for k in CORE}
    for s, c in (cfg["candidates"] | cfg["stocks"]).items():
        kind = cfg["providers"]["types"][s]
        listed = cfg["candidates"].get(s, {}).get("listed", "")
        events = report_events(db, s, at)
        data = {k: {r["period"]: r for r in rows(db, s, k, at)} for k in CORE}
        required = max(
            [
                due(at),
                *(e["report_period"] for e in events),
                *(p for table in data.values() for p in table),
            ]
        )
        periods = window(required)
        for k, table in data.items():
            attempts = [
                dict(a)
                for a in db.execute(
                    "select * from attempts where symbol=? and dataset=? and at<=? order by at",
                    (s, k, at),
                )
            ]
            revisions = [
                dict(r)
                for r in db.execute(
                    "select period,published,retrieved,provider,revision from records where symbol=? and dataset=? and retrieved<=? order by period,retrieved",
                    (s, k, at),
                )
            ]
            diff = None
            local_only = None
            if archive is not None:
                remote = {
                    tuple(r)
                    for r in archive.execute(
                        "select period,revision,retrieved,provider,published from records where symbol=? and dataset=? and retrieved<=?",
                        (s, k, at),
                    )
                }
                local = {
                    (
                        r["period"],
                        r["revision"],
                        r["retrieved"],
                        r["provider"],
                        r["published"],
                    )
                    for r in revisions
                }
                diff = sorted(remote - local)
                local_only = sorted(local - remote)
            history = {}
            targets = {}
            for p in periods:
                r = table.get(p, {})
                need, na = requirements(k, kind, p)
                fields = (set(statement_fields(k, kind)) | need) - na
                if p < listed:
                    history[p] = dict(
                        status="NOT_APPLICABLE",
                        reason="before_listing",
                        NOT_APPLICABLE=sorted(fields | na),
                        missing_core=[],
                        absent=[],
                        null=[],
                    )
                    continue
                absent = sorted(
                    (fields - r.keys()) | (need & set(r.get("absent_fields", [])))
                )
                null = sorted(
                    f
                    for f in fields
                    if f in r and r[f] is None and f not in r.get("absent_fields", [])
                )
                gaps = missing(r, need)
                reviews = [
                    issue
                    for e in events
                    if e["kind"] == "REVISION"
                    and e["report_period"] == p
                    and (issue := review(e, r, fields, at))
                ]
                stale = any(item["updated"] for item in reviews)
                status = (
                    "STALE"
                    if stale or (p == required and table and not r)
                    else cause(attempts)
                    if not table
                    else "HISTORY_INCOMPLETE"
                    if not r
                    else "FIELD_MISSING"
                    if gaps or absent
                    else "PENDING_REVIEW"
                    if reviews
                    else "COMPLETE"
                )
                history[p] = dict(
                    status=status,
                    revision_reviews=reviews,
                    source_absent=r.get("absent_fields", []),
                    missing_core=gaps,
                    absent=absent,
                    null=null,
                    NOT_APPLICABLE=sorted(na),
                    revision=r.get("revision"),
                    published=r.get("published"),
                    updated=r.get("updated"),
                )
                if status not in ("COMPLETE", "PENDING_REVIEW"):
                    targets[p] = (
                        sorted(set(absent + gaps)) if not stale else sorted(fields)
                    )
            stats = coverage[k]
            stats.update(
                raw=int(bool(revisions)),
                latest=int(
                    required in table and history[required]["status"] != "STALE"
                ),
                latest_core=int(not history[required]["missing_core"]),
                signature=int(not history[required]["absent"]),
                periods=sum(p in table for p in periods),
                complete_periods=sum(
                    x["status"] == "COMPLETE" for x in history.values()
                ),
                excluded_periods=sum(
                    x["status"] == "NOT_APPLICABLE" for x in history.values()
                ),
                complete=int(
                    not targets
                    and not any(
                        h["status"] == "PENDING_REVIEW" for h in history.values()
                    )
                ),
                applicable=sum(
                    len(requirements(k, kind, p)[0])
                    for p in periods
                    if history[p]["status"] != "NOT_APPLICABLE"
                ),
                missing=sum(len(x["missing_core"]) for x in history.values()),
            )
            details.append(
                dict(
                    symbol=s,
                    name=c["name"],
                    dataset=k,
                    required=required,
                    attempts=attempts,
                    revisions=revisions,
                    history=history,
                    archive="ARCHIVE_OUT_OF_SYNC"
                    if diff or local_only
                    else "UNVERIFIED"
                    if diff is None
                    else "MATCH",
                    missing_locally=diff,
                    local_only=local_only,
                    listed=listed,
                )
            )
            if targets:
                wait = 0
                if attempts:
                    last = attempts[-1]
                    delay = {
                        "API_EMPTY": 30,
                        "FIELD_MISSING": 30,
                        "SCHEMA_MISMATCH": 7,
                        "NETWORK_ERROR": 1,
                        "RATE_LIMITED": 1,
                        "HISTORY_INCOMPLETE": 7,
                    }.get(cause(attempts), 0)
                    if last["status"] == "SUCCESS":
                        delay = (
                            30
                            if all(
                                table.get(p, {}).get("revision")
                                and not history[p]["absent"]
                                and history[p]["status"] != "STALE"
                                for p in targets
                            )
                            else 0
                        )
                    if any(history[d]["status"] == "STALE" for d in targets):
                        delay = 0
                    wait = max(
                        0,
                        delay * 86400
                        - (
                            datetime.fromisoformat(at)
                            - datetime.fromisoformat(last["at"])
                        ).total_seconds(),
                    )
                plan.append(
                    dict(
                        symbol=s,
                        name=c["name"],
                        dataset=k,
                        targets=targets,
                        wait_seconds=int(wait),
                        archive_first=bool(diff),
                    )
                )
    plan.sort(key=lambda x: (list(CORE).index(x["dataset"]), -len(x["targets"])))
    return dict(at=at, coverage=coverage, details=details), plan


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--archive-db", type=Path)
    parser.add_argument("--symbol", action="append")
    parser.add_argument("--dataset", action="append", choices=CORE)
    parser.add_argument("--budget", type=int, default=0)
    a = parser.parse_args()
    cfg = configure(ROOT / "config")
    db = connect(a.data_dir, cfg)
    archive = None
    if a.archive_db:
        archive = sqlite3.connect(
            a.archive_db.resolve().as_uri() + "?mode=ro", uri=True
        )
        archive.row_factory = sqlite3.Row
    provider = Provider(cfg["providers"])
    provider.budget = a.budget
    for stage in ("before", "after"):
        start = time.monotonic()
        result, plan = inspect(db, cfg, now(), archive)
        atomic(
            a.data_dir / (f"audit-{stage}.json" if a.budget else "audit.json"),
            dump(result),
        )
        atomic(a.data_dir / "backfill-plan.json", dump(plan))
        print(
            stage,
            round(time.monotonic() - start, 3),
            len(plan),
            dump(result["coverage"]),
            flush=True,
        )
        if stage == "after" or not a.budget:
            break
        for task in plan:
            s, k = task["symbol"], task["dataset"]
            if (
                task["archive_first"]
                or task["wait_seconds"]
                or (a.symbol and s not in a.symbol)
                or (a.dataset and k not in a.dataset)
            ):
                continue
            if provider.counts["http_requests"] >= a.budget:
                break
            status = provider.update(db, s, k, False, targets=task["targets"])
            print(s, k, status, flush=True)
    print(
        dump(
            dict(
                counts=provider.counts,
                providers={
                    name: t.report()
                    for name, t in provider.transports.items()
                    if t.times
                },
            )
        )
    )


if __name__ == "__main__":
    main()
