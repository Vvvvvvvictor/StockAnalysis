import json
import sys
from unittest.mock import Mock

import pytest
import requests

from vrt.cli import main
from vrt.pipeline import plan, refresh_dates
from vrt.providers import PRICE, Provider
from vrt.snapshot import create, create_many
from vrt.store import ROOT, configure, connect, rows, save
from vrt.web import build, slug

CODES = set(
    """000333 600690 603195 600276 000915 000963 000999 000538 600566 600750
300760 002223 300832 300529 300015 600763 600406 000682 002028 600900
600025 601985 603288 605499 600887 688111 600570 300033 300059 300124
300012 002967 603259 603605 300896 002027 603444 002555 002558 600036
300750 600519 002415 002594 002920 601138 300274 603345 600398 600941""".split()
)


def test_workflow_pool(monkeypatch, capsys):
    cfg = configure(ROOT / "config")
    candidates = set(cfg["candidates"])
    watch = set(cfg["stocks"])
    assert candidates == {c["symbol"] for c in cfg["universe"]["candidates"] if c["enabled"]}
    assert {s.split(":")[1] for s in candidates | watch} == CODES
    disabled = {c["symbol"] for c in cfg["universe"]["candidates"] if not c["enabled"]}
    assert len(disabled) + len(candidates) == len(cfg["universe"]["candidates"])
    workflow = (ROOT / ".github/workflows/update_daily.yml").read_text()
    assert 'vrt update --universe --exclude-watchlist "${args[@]}"' in workflow

    def tasks(*args):
        monkeypatch.setattr(sys, "argv", ["vrt", *args, "--dry-run"])
        main()
        _, symbols, keys = json.loads(capsys.readouterr().out)
        return {(s, k) for s in symbols for k in keys}

    all_candidates = tasks("update", "--universe")
    assert len(all_candidates) == len(candidates) * 12
    for flags in ([], ["--full"]):
        first = tasks("update", "--universe", "--exclude-watchlist", *flags)
        second = tasks("pipeline", *flags)
        assert len(first) == len(candidates - watch) * 12
        assert first.isdisjoint(second)
        assert first | second == all_candidates | {
            (s, k) for s in watch for k in cfg["providers"]["datasets"]
        }
        assert disabled.isdisjoint(s for s, _ in first | second)
    with pytest.raises(SystemExit):
        tasks("update", "--universe", "--symbol", next(iter(disabled)))


def test_rebuild_and_reenable(tmp_path, monkeypatch):
    cfg = configure(ROOT / "config")
    removed = next(c for c in cfg["universe"]["candidates"] if not c["enabled"])
    s = removed["symbol"]
    db = connect(tmp_path, cfg)
    cfg["candidates"][s] = dict(removed, enabled=True)
    with db:
        for day, price in [("01", 10), ("02", 11)]:
            save(
                db,
                s,
                PRICE,
                "mock",
                [dict(period="2025-01-01", published="2025-01-01", price=price)],
                "2025-01-" + day,
            )
        create(db, cfg, s)
    del cfg["candidates"][s]
    db.close()
    db = connect(tmp_path, cfg)
    with pytest.raises(KeyError):
        create(db, cfg, s)
    from vrt.backtest import history

    validation = Mock(wraps=history)
    monkeypatch.setattr("vrt.snapshot.validation_history", validation)
    monkeypatch.setattr("vrt.web.validation_history", validation)
    with db:
        batch = list(create_many(db, cfg, cfg["stocks"]))
    assert len({h["date"] for h in batch}) == validation.call_count == 1
    site = tmp_path / "site"
    old = site / "stocks" / slug(s)
    old.mkdir(parents=True)
    (old / "index.html").write_text("obsolete")
    (site / ".vrt").touch()
    build(db, cfg, site)
    assert validation.call_count == 2
    assert {p.name for p in (site / "stocks").iterdir()} == {
        slug(k) for k in cfg["stocks"] | cfg["candidates"]
    }
    assert s not in (site / "index.html").read_text()
    assert (
        db.execute(
            "select count(*) from valuation_results where symbol=?", (s,)
        ).fetchone()[0]
        == 1
    )
    cfg["candidates"][s] = dict(removed, enabled=True)
    assert rows(db, s, PRICE, "2025-01-01")[0]["price"] == 10
    with db:
        assert create(db, cfg, s)["market_price"] == 11


def test_requests_and_batch_fallback(monkeypatch):
    p = Provider(configure(ROOT / "config")["providers"])
    monkeypatch.setattr("vrt.providers.time.sleep", lambda _: None)
    response = requests.Response()
    response.status_code = 200
    response._content = b'{"result":{"pages":2}}'
    monkeypatch.setattr(p.http, "get", Mock(side_effect=[requests.Timeout(), response]))
    p.prefetch("balance_sheets", ["SZSE:000333", "SSE:600690"])
    assert not p.batch
    assert p.counts["http_requests"] == 2
    assert p.counts["http_retries"] == p.counts["batch_failures"] == 1
    assert p.source_seconds["datacenter"] > 0


def test_financial_schedule(tmp_path, monkeypatch):
    cfg = configure(ROOT / "config")
    db = connect(tmp_path, cfg)
    p = Provider(cfg["providers"])
    s = next(iter(cfg["stocks"]))
    at = "2026-11-09T16:00:00+08:00"
    monkeypatch.setattr("vrt.providers.now", lambda: at)
    monkeypatch.setattr(
        p, "fetch", lambda *args: [dict(period="2026-09-30", published="2026-10-20")]
    )
    for k in ("financial_ratios", "income_details"):
        assert p.update(db, s, k) == "SUCCESS"
    monkeypatch.setattr("vrt.pipeline.now", lambda: "2026-11-10T16:00:00+08:00")
    assert plan(db, cfg, s, "financial_ratios", True, False) is False
    assert plan(db, cfg, s, "income_details", True, False) is None
    assert plan(db, cfg, s, "income_details", True, True) is True

    k = "income_details"
    today = "2026-11-10T16:00:00+08:00"
    prior = dict(period="2025-09-30", published="2025-10-20", updated=None)
    with db:
        save(db, s, k, "mock", [prior], at)

    def announce(day, titles, hour=10):
        events = [
            dict(kind="REVISION", report_period="2025-09-30", notice_date=day, title=t)
            for t in titles
        ]
        with db:
            save(
                db,
                s,
                "announcements",
                "mock",
                [dict(period=day, published=day, events=events)],
                f"{day}T{hour}:00:00+08:00",
            )

    announce(
        "2026-11-10",
        [
            "2025年第三季度报告文字更正",
            "2025年第三季度报告存货更正",
            "2000年度报告净利润更正",
        ],
    )
    assert plan(db, cfg, s, k, True, False) is None
    announce("2026-11-10", ["2025年第三季度报告净利润更正"], 11)
    assert plan(db, cfg, s, k, True, False) is True
    monkeypatch.setattr("vrt.providers.now", lambda: "2026-11-10T12:00:00+08:00")
    assert p.update(db, s, k, targets={"2026-09-30": None}) == "SUCCESS"
    assert plan(db, cfg, s, k, True, False) is True
    targets = refresh_dates(db, s, k, rows(db, s, k, today), today, "growth")
    assert targets == {"2025-09-30": None}
    monkeypatch.setattr("vrt.providers.now", lambda: today)
    monkeypatch.setattr(p, "fetch", lambda *args: [prior])
    assert p.update(db, s, k, targets=targets) == "SUCCESS"
    assert plan(db, cfg, s, k, True, False) is None
    announce("2026-11-11", ["2025年第三季度报告净利润再次更正"])
    monkeypatch.setattr("vrt.pipeline.now", lambda: "2026-11-12T16:00:00+08:00")
    assert plan(db, cfg, s, k, True, False) is True
    with db:
        save(db, s, k, "mock", [dict(prior, updated="2026-11-11")], "2026-11-12")
    assert plan(db, cfg, s, k, True, False) is None
    announce("2026-11-12", ["2026年第三季度报告（更正版）"])
    assert plan(db, cfg, s, k, True, False) is True
    tomorrow = "2026-11-12T16:00:00+08:00"
    assert refresh_dates(db, s, k, rows(db, s, k, tomorrow), tomorrow, "growth") == {
        "2026-09-30": None
    }


def test_removed_forecast_keeps_first_release(tmp_path):
    from vrt.backtest import history
    from vrt.store import dump

    cfg = configure(ROOT / "config")
    db = connect(tmp_path, cfg)
    s = next(c["symbol"] for c in cfg["universe"]["candidates"] if not c["enabled"])
    for year, revenue in [(2024, 10), (2025, 12), (2026, 50)]:
        stamp = f"{year}-10-20"
        period = f"{min(year, 2025)}-09-30"
        row = dict(
            period=period,
            published=stamp,
            retrieved=stamp,
            TOTALOPERATEREVE_ttm=revenue,
        )
        cases = {
            name: [dict(revenue=12, fcf=1)]
            for name in ("BEAR_CASE", "BASE_CASE", "BULL_CASE")
        }
        x = dict(
            model_version="3.0",
            financial_metrics=[row],
            financial_statements={"income_statements": [row]},
            valuation_models={},
            analysis=dict(
                operations=dict(cases=cases if year == 2024 else {}),
                parameters={"growth": dict(value=0.2, estimated_at=stamp)},
                events=[],
            ),
        )
        db.execute(
            "insert into valuation_results values(?,?,?,?)", (s, stamp, stamp, dump(x))
        )
    assert history(db, "2025-10-19")["status"] == "INSUFFICIENT_DATA"
    assert history(db, "2026-10-20")["company_error"] == {s: 0}
