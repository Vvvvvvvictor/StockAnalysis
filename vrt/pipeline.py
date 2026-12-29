import os
import time
import uuid
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime

from .completeness import BANK_FIELDS, window
from .network import group
from .providers import (
    PRICE,
    STATEMENTS,
    Provider,
    commit,
    due,
    prepare,
    quality,
    report_events,
    revision_reviews,
    signature,
)
from .snapshot import create_many
from .store import atomic, dump, now, rows, timed
from .web import build


def plan(db, cfg, s, k, scheduled, full):
    if (
        scheduled
        and not full
        and k
        in (
            PRICE,
            "historical_valuation",
            "announcements",
            "macro_data",
            "earnings_forecasts",
        )
    ):
        at = now()
        last = db.execute(
            "select at,status from attempts where symbol=? and dataset=? order by at desc limit 1",
            (s, k),
        ).fetchone()
        if last and last["status"] in ("SUCCESS", "MISSING"):
            if (
                k == "earnings_forecasts"
                and datetime.fromisoformat(last["at"]).isocalendar()[:2]
                == datetime.fromisoformat(at).isocalendar()[:2]
            ):
                return None
            if last["at"][:10] == at[:10] and (
                k in ("announcements", "macro_data")
                or quality(db, s, k, at, cfg["data_quality"])["freshness"] == "FRESH"
            ):
                return None
    if (
        full
        or not scheduled
        or k not in STATEMENTS | {"industry_metrics", "dividends", "earnings_forecasts"}
    ):
        return full
    at = now()
    data = rows(db, s, k, at)
    info = quality(
        db, s, k, at, cfg["data_quality"], data, kind=cfg["providers"]["types"].get(s)
    )
    if mapping_gaps(k, data, cfg["providers"]["types"].get(s)):
        return True
    if k in STATEMENTS and data and info["revision_reviews"]:
        end = max(info["required_period"], info["period"])
        indexed = {r["period"]: r for r in data}
        if revision_dates(db, s, k, indexed, at, end, info["revision_reviews"]):
            return True
    if cfg["providers"]["types"].get(s) == "bank" and k in BANK_FIELDS:
        if bank_upgrade(k, data):
            return False
    success = info.get("success_at")
    if k == "industry_metrics":
        income = next(iter(rows(db, s, "income_statements", at)), {})
        if income.get("retrieved", "") > (success or ""):
            return True
        if success and info["status"] == "FRESH":
            return None
    if (
        k in STATEMENTS
        and info.get("attempt_status") in ("MISSING", "PARTIAL")
        and info["freshness"] != "STALE"
        and info["required_period"] <= due(info["at"])
        and (datetime.fromisoformat(at) - datetime.fromisoformat(info["at"])).days < 30
    ):
        return None
    if k in STATEMENTS and info.get("schema_gap"):
        return True
    if (
        not success
        or datetime.fromisoformat(success).isocalendar()[:2]
        != datetime.fromisoformat(at).isocalendar()[:2]
    ):
        return True
    if k in STATEMENTS:
        if info["status"] != "FRESH":
            return True
        if k == "financial_ratios" and success[:10] != at[:10]:
            return False
        current = quality(db, s, "financial_ratios", at, cfg["data_quality"])
        if current["period"] != info["period"]:
            return False
    return None


def tasks(db, cfg, a, symbols, keys, name, p, summary):
    begun = time.monotonic()
    stats = Counter(tasks=len(symbols) * len(keys), cached=0, done=0)
    for k in keys:
        pending = []
        with timed(db.seconds, "planning"):
            for s in symbols:
                refresh = plan(db, cfg, s, k, getattr(a, "scheduled", False), a.full)
                if refresh is None:
                    stats["cached"] += 1
                    stats["done"] += 1
                    summary["scheduled_skips"] += 1
                    summary["datasets_cached"] += 1
                    continue
                job = prepare(db, s, k, refresh)
                # For legacy mappings use the provider's existing 40-row batch path.
                upgrade = mapping_gaps(k, job[4], cfg["providers"]["types"].get(s))
                if len(upgrade) >= 10:
                    job = (s, k, True, None, *job[4:])
                elif k in STATEMENTS and not a.full and job[4]:
                    dates = refresh_dates(
                        db, s, k, job[4], now(), cfg["providers"]["types"][s]
                    )
                    job = (s, k, False, dates, *job[4:])
                pending.append(job)
        for i in range(0, len(pending), 10):
            jobs = pending[i : i + 10]
            if k in STATEMENTS:
                for bank in (False, True):
                    batch = [
                        s
                        for s, _, full, _, old, *_ in jobs
                        if (full or not old) and (p.cfg["types"][s] == "bank") == bank
                    ]
                    # MAINFINADATA rejects multi-code filters even with columns=ALL.
                    if len(batch) > 1 and k != "financial_ratios":
                        yield p.prefetch, (k, batch)
            for job in jobs:
                result = (
                    p.collect(*job) if name == "reviewed" else (yield p.collect, job)
                )
                status = commit(db, result, job[3])
                stats["done"] += 1
                stats["cached"] += int(status == "SKIPPED")
                summary["datasets_updated"] += int(status == "SUCCESS")
                summary["datasets_cached"] += int(status == "SKIPPED")
                summary["ttl_hits"] += int(status == "SKIPPED")
                if a.verbose:
                    print(
                        dump(dict(symbol=job[0], module=k, status=status)), flush=True
                    )
                if stats["done"] % 10 == 0 or name == "baostock":
                    print(
                        f"[FETCH] {name} | {stats['done']}/{stats['tasks']} tasks | {stats['cached']} cached | {p.counts['http_retries'] + p.counts['bao_retries']} retries | elapsed {time.monotonic() - begun:.1f}s",
                        flush=True,
                    )
            p.batch.clear()
            p.partial.clear()
    stats["wall_seconds"] = round(time.monotonic() - begun, 4)
    if stats["tasks"]:
        print(
            f"[FETCH] {name} | {stats['done']}/{stats['tasks']} tasks | {stats['cached']} cached | elapsed {stats['wall_seconds']:.1f}s",
            flush=True,
        )
    summary["providers"][name] = dict(stats)


def fetch_all(db, cfg, a, symbols, keys, summary, clients):
    settings = cfg["providers"]["parallel_fetch"]
    lanes = {}
    for k in sorted(
        keys,
        key=lambda k: {
            "announcements": 0,
            "financial_ratios": 1,
            "industry_metrics": 3,
        }.get(k, 2),
    ):
        name = group(cfg["providers"]["datasets"][k][0])
        lanes.setdefault(name, []).append(k)
    workers = settings["max_workers"] if settings["enabled"] else 1
    futures = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:

        def advance(stream, value=None):
            try:
                fn, args = stream.send(value)
            except StopIteration:
                return
            futures[pool.submit(fn, *args)] = stream

        for name, modules in lanes.items():
            clients[name] = Provider(cfg["providers"])
            advance(tasks(db, cfg, a, symbols, modules, name, clients[name], summary))
        while futures:
            done, _ = wait(futures, timeout=20, return_when=FIRST_COMPLETED)
            if not done:
                print(f"[FETCH] waiting on {len(futures)} providers", flush=True)
            for future in done:
                advance(futures.pop(future), future.result())


def mapping_gaps(k, old, kind):
    """Upgrade historical statement columns once. Explicit nulls count as mapped."""
    if not old or kind == "bank" or k not in ("balance_details", "cash_details"):
        return set()
    start = window(old[0]["period"])[-1]
    return {
        r["period"]
        for r in old[:40]
        if r["period"] >= start and not signature(k, r, kind)
    }


def bank_upgrade(k, old):
    fields = set(BANK_FIELDS.get(k, "").split())
    return {r["period"] for r in old[:40] if fields - r.keys()}


def revision_dates(db, s, k, indexed, at, end, reviews):
    recent = set(window(end)[:25])
    pending = [
        (r["period"], r["notice"])
        for r in reviews
        if r["period"] in recent
        and r["period"] in indexed
        and indexed[r["period"]].get("retrieved", "")[:10] < r["notice"]
    ]
    if not pending:
        return set()
    checked = {r["period"]: r["checked"][:10] for r in rows(db, s, "refresh_" + k, at)}
    return {d for d, notice in pending if checked.get(d, "") < notice}


def refresh_dates(db, s, k, old, at, kind):
    indexed = {r["period"]: r for r in old}
    latest = old[0]["period"]
    dates = bank_upgrade(k, old) if kind == "bank" else mapping_gaps(k, old, kind)
    notices = report_events(db, s, at)
    dates.update(e["report_period"] for e in notices if e["report_period"] > latest)
    end = max([due(at), latest, *dates])
    if k != "financial_ratios":
        end = max(
            end, next(iter(rows(db, s, "financial_ratios", at)), {}).get("period", "")
        )
    reviews = revision_reviews(notices, indexed, k, kind, at)
    dates.update(revision_dates(db, s, k, indexed, at, end, reviews))
    if end.endswith("03-31"):
        annual = f"{int(end[:4]) - 1}-12-31"
        if annual not in indexed:
            dates.add(annual)
    dates.update(d for d in window(end) if d > latest)
    if not dates and not signature(k, old[0], kind):
        dates.add(latest)
    return dict.fromkeys(sorted(dates, reverse=True))


def pipeline(db, cfg, a, symbols, keys):
    start = time.monotonic()
    summary = dict(
        run_id=uuid.uuid4().hex,
        started_at=now(),
        stocks_processed=len(symbols),
        datasets_cached=0,
        scheduled_skips=0,
        ttl_hits=0,
        stocks_succeeded=0,
        stocks_failed=0,
        datasets_updated=0,
        datasets_stale=[],
        provider_errors=[],
        valuation_errors=[],
        valuation_unranked=[],
        build_status="SKIPPED",
        status="FAILED",
    )
    db.seconds.clear()
    errors = 0

    def progress(stage, done, total):
        print(
            f"{stage} stocks={done}/{total} elapsed={time.monotonic() - start:.1f}s errors={errors}",
            flush=True,
        )

    report = {}
    clients = {}
    summary["providers"] = {}
    try:
        with timed(db.seconds, "fetch"):
            fetch_all(db, cfg, a, symbols, keys, summary, clients)
        if a.cmd in ("pipeline", "update") and set(keys) & STATEMENTS:
            import requests
            from scripts.operating_backfill import collect

            targets = set(symbols)
            if a.cmd == "pipeline" and not a.symbol:
                targets.update(cfg["candidates"])
            with requests.Session() as http:
                for symbol in sorted(targets):
                    if rows(db, symbol, "report_index", now()):
                        collect(
                            db,
                            a.data_dir / "operating",
                            symbol,
                            http,
                            None,
                            kind=cfg["providers"]["types"][symbol],
                            events=cfg["reviewed_adjustments"],
                        )
        checked = time.monotonic()
        for s in symbols:
            report[s] = {
                k: quality(
                    db,
                    s,
                    k,
                    now(),
                    cfg["data_quality"],
                    kind=cfg["providers"]["types"].get(s),
                    listed=cfg["providers"]["listed"].get(s, ""),
                )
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
        db.seconds["integrity"] = time.monotonic() - checked
        if a.cmd == "pipeline":
            stocks = cfg["stocks"]
            progress("valuation", 0, len(stocks))
            with db:
                for i, h in enumerate(create_many(db, cfg, stocks), 1):
                    if h["valuation_status"] == "INSUFFICIENT_DATA":
                        summary["valuation_errors"].append(h["symbol"])
                        errors += 1
                    elif not h["rank_eligible"]:
                        summary["valuation_unranked"].append(h["symbol"])
                    progress("valuation", i, len(stocks))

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
            total = len(cfg["stocks"].keys() | cfg["candidates"].keys())
            progress("build", 0, total)
            with timed(db.seconds, "build"):
                build(db, cfg, a.site, dict(summary, build_status="SUCCESS"))
            progress("build", total, total)
            summary["build_status"] = "SUCCESS"
    except Exception:
        summary["status"] = "FAILED"
        raise
    finally:
        counts = Counter()
        elapsed = Counter()
        for name, p in clients.items():
            counts.update(p.counts)
            elapsed.update(p.source_seconds)
            stats = summary["providers"].setdefault(name, {})
            stats.update(
                {
                    key: v
                    for key, v in p.counts.items()
                    if key
                    not in (
                        "http_requests",
                        "http_retries",
                        "bao_attempts",
                        "bao_retries",
                    )
                }
            )
            for upstream, transport in p.transports.items():
                if upstream == name or transport.times:
                    summary["providers"].setdefault(upstream, {}).update(
                        transport.report()
                    )
        summary.update(
            analysis_hits=db.seconds["analysis_hits"],
            **counts,
            source_seconds={k: round(v, 4) for k, v in elapsed.items()},
            seconds={
                k: round(db.seconds[k], 4)
                for k in (
                    "fetch",
                    "planning",
                    "integrity",
                    "sqlite_read",
                    "sqlite_write",
                    "sqlite",
                    "phase3",
                    "backtest",
                    "build",
                )
            },
        )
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
