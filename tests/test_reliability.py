import gzip
import json
import threading
import time
from types import SimpleNamespace

import pytest
import requests

from vrt.completeness import window
from vrt.pipeline import pipeline
from vrt.providers import FIELDS, Provider, now
from vrt.store import ROOT, configure, connect, rows


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setattr("vrt.network.tempfile.gettempdir", lambda: str(tmp_path))
    config = configure(ROOT / "config")
    for policy in config["providers"]["parallel_fetch"]["groups"].values():
        policy.update(interval=0.025, retries=0)
    return config


def response(value, code=200):
    r = requests.Response()
    r.status_code = code
    r._content = json.dumps(value).encode()
    return r


def test_parallel(cfg, tmp_path, monkeypatch):
    from vrt.providers import due

    dates = window(due(now()))
    symbols = ["SZSE:000333", "SSE:600690", "SSE:600566"]
    keys = ["historical_valuation", "daily_prices", "income_statements"]
    active = set()
    starts = {}
    lock = threading.Lock()
    overlap = []

    def get(self, url, **kwargs):
        with lock:
            assert url not in active
            active.add(url)
            starts.setdefault(url, []).append(time.monotonic())
            overlap.append(len(active))
        time.sleep(0.25)
        with lock:
            active.remove(url)
        return response({})

    def fetch(self, p, k, s, old, full):
        if p == "baostock":
            self.transports[p].call(lambda timeout: get(self, "mock-bao"))
        else:
            self.get(self.cfg["providers"][p])
        if k == "income_statements":
            return [
                dict.fromkeys(FIELDS[k].split(), 0)
                | dict(period=dates[0], published=dates[0], v=s)
            ]
        from vrt.providers import session

        d = session(now()[:10], int(now()[11:13]) >= 15)
        return [dict(period=d, published=d, v=s)]

    monkeypatch.setattr(requests.Session, "get", get)
    monkeypatch.setattr(Provider, "fetch", fetch)
    results = []
    for enabled in (False, True):
        starts.clear()
        overlap.clear()
        cfg["providers"]["parallel_fetch"]["enabled"] = enabled
        d = tmp_path / str(enabled)
        db = connect(d, cfg)
        from vrt.store import save

        with db:
            for s in symbols:
                save(
                    db,
                    s,
                    "income_statements",
                    "mock",
                    [dict(period=dates[1], published=dates[1])],
                    dates[1],
                )
        a = SimpleNamespace(full=False, cmd="update", verbose=False, data_dir=d)
        assert pipeline(db, cfg, a, symbols, keys) == 0
        summary = json.loads((d / "pipeline_summary.json").read_text())
        assert (
            summary["http_requests"] == 6
            and summary["bao_attempts"] == 3
            and summary["http_retries"] == 0
        )
        assert max(overlap) == (3 if enabled else 1)
        assert all(
            y - x >= 0.024
            for times in starts.values()
            for x, y in zip(times, times[1:])
        )
        results.append(
            [
                tuple(r)
                for r in db.execute(
                    "select symbol,dataset,period,revision,payload from records order by symbol,dataset"
                )
            ]
        )
        pipeline(db, cfg, a, symbols, keys)
        warm = json.loads((d / "pipeline_summary.json").read_text())
        assert warm["datasets_cached"] == 9 and warm["http_requests"] == 0
        print("BENCH", enabled, summary["seconds"], warm["seconds"])
    assert len(results[0]) == 12 and results[0] == results[1]


def test_batch(cfg, monkeypatch, tmp_path):
    a, b = "SZSE:000333", "SSE:600690"
    p = Provider(cfg["providers"])
    k = "cash_details"

    def record(s, d):
        return dict.fromkeys(FIELDS[k].split(), 0) | dict(
            CURRENCY="CNY",
            ORG_TYPE="通用",
            NOTICE_DATE=d,
            REPORT_DATE=d,
            SECUCODE=s[5:] + ".SZ" if s == a else "600690.SH",
        )

    from vrt.providers import due

    dates = window(due(now()))
    calls = []

    def get(url, **params):
        calls.append(params)
        if len(calls) == 1:
            return response(
                {
                    "result": {
                        "pages": 1,
                        "data": [record(a, d) for d in dates]
                        + [record(b, d) for d in dates[1:]],
                    }
                }
            )
        return response({"result": {"pages": 1, "data": [record(b, d) for d in dates]}})

    monkeypatch.setattr(p, "get", get)
    p.prefetch(k, [a, b])
    assert p.partial == {b}
    db = connect(tmp_path, cfg)
    for s in (a, b):
        assert p.update(db, s, k, True) == "SUCCESS"
        assert len(rows(db, s, k, now())) == 40
    assert len(calls) == 2 and "600690" in calls[1]["filter"]
    assert p.update(db, b, k, targets={dates[-1]: []}) == "INVALID"
    assert dates[-1] in calls[-1]["filter"]
    assert len(rows(db, b, k, now())) == 40


def test_no_core(cfg, tmp_path, monkeypatch):
    db = connect(tmp_path, cfg)
    p = Provider(cfg["providers"])
    s, k = "SZSE:000333", "financial_ratios"
    monkeypatch.setattr(
        p,
        "fetch",
        lambda *args: [
            dict(
                period="2025-03-31", published="2025-04-30", scope="consolidated", LD=2
            )
        ],
    )
    assert p.update(db, s, k) == "INVALID"
    assert not rows(db, s, k, now())
    assert db.execute("select success_at from attempts").fetchone()[0] is None


def test_cooldown(cfg, tmp_path, monkeypatch):
    def get(self, url, **kw):
        r = response({}, 429 if "eastmoney" in url else 200)
        r.headers["Retry-After"] = "90"
        return r

    monkeypatch.setattr(requests.Session, "get", get)
    p = Provider(cfg["providers"])
    with pytest.raises(requests.HTTPError):
        p.get(p.cfg["providers"]["datacenter"])
    q = Provider(cfg["providers"])
    from vrt.network import CircuitOpen

    with pytest.raises(CircuitOpen):
        q.get(q.cfg["providers"]["notices"])
    assert q.get(q.cfg["providers"]["tencent"]).ok
    ts = time.time()
    monkeypatch.setattr("vrt.network.time.time", lambda: ts + 101)
    with pytest.raises(requests.HTTPError):
        q.get(q.cfg["providers"]["reports"])


def test_archive(cfg, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from scripts.archive import archive, tables

    folder = tmp_path / "history"
    folder.mkdir()
    db = connect(tmp_path / "source", cfg)
    batch = {k: [] for k in tables}
    batch["pipeline_runs"] = [["a", "{}"]]
    batch["counts"] = {k: len(batch[k]) for k in tables}
    with gzip.open(folder / "batch-0000000.json.gz", "wt") as f:
        json.dump(batch, f)
    archive(db, folder, True)
    with db:
        db.execute("insert into pipeline_runs(rowid,id,summary) values(9,'b','{}')")
    archive(db, folder, False, every=2)
    with db:
        db.execute("insert into pipeline_runs values('c','{}')")
    archive(db, folder, False)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    archive(db, folder, False)
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    removed = cfg["stocks"].pop("SSE:600036")
    for tag, cp in [("delta", 1), ("bad", 0)]:
        target = connect(tmp_path / tag, cfg)
        if not cp:
            next(folder.glob("checkpoint*")).write_bytes(b"oops")
        assert archive(target, folder, True) == cp * 2
        assert [
            tuple(x)
            for x in target.execute("select rowid,* from pipeline_runs order by rowid")
        ] == [(1, "a", "{}"), (9, "b", "{}"), (10, "c", "{}")]
        assert "SSE:600036" not in {
            x[0] for x in target.execute("select * from watchlists")
        }
    cfg["stocks"]["SSE:600036"] = removed
    target = connect(tmp_path / "interrupted", cfg)

    def stop(db, files):
        db.execute("insert into pipeline_runs values('d','{}')")
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr("scripts.archive.replay", stop)
        with pytest.raises(KeyboardInterrupt):
            archive(target, folder, True)
    assert not target.execute("select * from pipeline_runs").fetchall()
    archive(target, folder, True)
    (folder / "batch-0000002.json.gz").unlink()
    with pytest.raises(ValueError):
        archive(connect(tmp_path / "gap", cfg), folder, True)


def test_audit_resume_and_revision(cfg, tmp_path, monkeypatch):
    from vrt.audit import inspect
    from vrt.pipeline import refresh_dates
    from vrt.store import save

    s = "SZSE:000333"
    k = "financial_ratios"
    cfg["stocks"] = {s: cfg["stocks"][s]}
    cfg["candidates"] = {}
    db = connect(tmp_path, cfg)
    p = Provider(cfg["providers"])
    at = "2026-11-15T16:00:00+08:00"
    monkeypatch.setattr("vrt.providers.now", lambda: "2026-11-13T16:00:00+08:00")
    dates = window("2026-09-30")
    report, plan = inspect(db, cfg, at)
    assert report["details"][0]["history"][dates[0]]["status"] == "NEVER_FETCHED"
    assert len(plan[0]["targets"]) == 40
    data = [
        dict.fromkeys(FIELDS[k].split(), 0)
        | dict(period=d, published=d, scope="consolidated")
        for d in dates
    ]
    data[2]["EPSJB"] = None
    monkeypatch.setattr(p, "fetch", lambda *args: data)
    assert p.update(db, s, k, targets=plan[0]["targets"]) == "PARTIAL"
    report, plan = inspect(db, cfg, at)
    assert plan[0]["targets"] == {dates[2]: ["EPSJB"]} and plan[0]["wait_seconds"] > 0
    assert report["coverage"][k]["complete_periods"] == 39
    with db:
        save(
            db,
            s,
            "announcements",
            "notices",
            [
                dict(
                    period="2026-11-14",
                    published="2026-11-14",
                    events=[
                        dict(
                            kind="REVISION",
                            report_period=dates[8],
                            notice_date="2026-11-14",
                        )
                    ],
                )
            ],
            "2026-11-14",
        )
    assert set(refresh_dates(db, s, k, rows(db, s, k, at), at, "consumer")) == {
        dates[8]
    }
    after, _ = inspect(db, cfg, at)
    item = after["details"][0]["history"][dates[8]]
    assert item["status"] == "PENDING_REVIEW"
    assert item["revision_reviews"][0]["updated"] is None


def test_sina_quarantine(cfg, tmp_path, monkeypatch):
    from vrt.store import save

    s = "SZSE:000333"
    k = "cash_details"
    cfg["providers"]["fallback_providers"][k] = ["sina"]
    p = Provider(cfg["providers"])
    db = connect(tmp_path, cfg)
    with db:
        save(
            db,
            s,
            "cash_flow_statements",
            "datacenter",
            [dict(period="2025-03-31", published="2025-04-30", NETCASH_OPERATE=3)],
            "2025-04-30",
        )

    def get(self, url, **kw):
        if "sina" in url:
            return response(
                dict(
                    result=dict(
                        data=dict(
                            report_list={
                                "20250331": dict(
                                    rType="合并期末",
                                    rCurrency="CNY",
                                    data_source="定期报告",
                                    publish_date="20250430",
                                    update_time=1745971200,
                                    data=[
                                        dict(
                                            item_title="经营活动产生的现金流量净额",
                                            item_source="llb",
                                            item_value="2",
                                        )
                                    ],
                                )
                            }
                        )
                    )
                )
            )
        return response(dict(message="返回数据为空"))

    monkeypatch.setattr(requests.Session, "get", get)
    assert p.update(db, s, k) == "MISSING"
    error = db.execute("select error from attempts").fetchone()[0]
    assert "API_EMPTY" in error and "SOURCE_CONFLICT" in error
    assert not rows(db, s, k, now())


def test_derived_invalidation(cfg, tmp_path):
    from vrt.store import cached

    db = connect(tmp_path, cfg)
    assert cached(db, "test", ["v1", 1], lambda: 2) == 2
    assert cached(db, "test", ["v1", 1], lambda: 3) == 2
    assert cached(db, "test", ["v1", 2], lambda: 4) == 4
    db.code_version = "upgrade"
    assert cached(db, "test", ["v1", 2], lambda: 5) == 5


def test_dual_listing_issued_shares():
    from vrt.providers import hk_capital, SchemaError

    fields = [""] * 76
    fields[2], fields[3], fields[30] = "01234", "20", "2020/01/02 16:00:00"
    fields[69], fields[70], fields[75] = "1000", "700", "HKD"
    calc = hk_capital(fields, "01234", "2020-01-02", 1000, 10, 0.8)
    assert calc["cap"] == 300 * 10 + 700 * 20 * 0.8
    for day, shares in [("2020-01-03", 1000), ("2020-01-02", 700)]:
        with pytest.raises(SchemaError):
            hk_capital(fields, "01234", day, shares, 10, 0.8)
