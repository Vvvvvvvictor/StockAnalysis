import json
from types import SimpleNamespace

import pytest

from vrt.pipeline import pipeline
from vrt.providers import session
from vrt.snapshot import create, load
from vrt.store import ROOT, configure, connect, rows, save
from vrt.web import build


def test_revision(tmp_path):
    cfg = configure(ROOT / "config")
    db = connect(tmp_path, cfg)
    r = dict(period="2024-12-31", published="2025-03-12", eps=2)
    for day, v in [("12", 2), ("13", 3)]:
        with db:
            save(
                db,
                "TEST",
                "financial_ratios",
                "fixture",
                [dict(r, eps=v)],
                "2025-03-" + day,
            )
    assert rows(db, "TEST", "financial_ratios", "2025-03-12")[0]["eps"] == 2
    assert rows(db, "TEST", "financial_ratios", "2025-03-13")[0]["eps"] == 3
    assert session("2027-02-14") == "2027-02-04"
    assert session("2027-01-03") == "2026-12-31"


def test_snapshot_and_build_failure(tmp_path, monkeypatch):
    cfg = configure(ROOT / "config")
    db = connect(tmp_path, cfg)
    site = tmp_path / "site"
    for s in cfg["stocks"]:
        with db:
            assert create(db, cfg, s)["valuation_status"] == "INSUFFICIENT_DATA"
    build(db, cfg, site)
    page = site / "index.html"
    before = page.read_text()
    assert "数据缺失" in before
    monkeypatch.setenv("VRT_LLM_API_KEY", "hidden-test-secret")
    assert all(
        "hidden-test-secret" not in f.read_text()
        for f in site.rglob("*")
        if f.is_file()
    )

    def broken(*args):
        raise RuntimeError("site failure")

    monkeypatch.setattr("vrt.web.validate_site", broken)
    a = SimpleNamespace(
        cmd="pipeline", data_dir=tmp_path, site=site, verbose=False, full=False
    )
    with pytest.raises(RuntimeError):
        pipeline(db, cfg, a, [s], [])
    assert (
        json.loads((tmp_path / "pipeline_summary.json").read_text())["status"]
        == "FAILED"
    )
    assert page.read_text() == before
    assert len(load(db, s)["valuation_history"]) == 2


@pytest.mark.parametrize("exported", [False, True])
def test_api(tmp_path, monkeypatch, exported):
    from fastapi.testclient import TestClient

    from plugins.llm.api import server
    from plugins.llm.service import TASKS

    cfg = configure(ROOT / "config")
    cfg["app"]["llm"]["enabled"] = True
    db = connect(tmp_path, cfg)
    with db:
        for s in cfg["stocks"]:
            create(db, cfg, s)
    build(db, cfg, tmp_path / "site")
    monkeypatch.setenv("VRT_ACCESS_TOKEN", "x" * 32)
    client = TestClient(server(cfg, tmp_path, tmp_path / "site"))
    assert client.post("/research").status_code == 401
    headers = {"Authorization": "Bearer " + "x" * 32}
    assert (
        client.post("/research", headers=headers, content=b"a" * 8200).status_code
        == 413
    )
    data = dict(symbol=s, task=next(iter(TASKS)), snapshot_id="bad")
    assert client.post("/research", headers=headers, json=data).status_code == 409
    snapshot = load(db, s)
    page = json.loads(
        (
            tmp_path / "site" / "stocks" / s.replace(":", "-") / "research.json"
        ).read_text()
    )
    assert page["source_snapshot_id"] == snapshot["snapshot_id"] != page["snapshot_id"]
    data["snapshot_id"] = (page if exported else snapshot)["snapshot_id"]

    def fail(*args):
        assert args[2]["snapshot_id"] == data["snapshot_id"]
        assert ("op2" in args[2]) == exported
        raise RuntimeError("private")

    monkeypatch.setattr("plugins.llm.api.research", fail)
    r = client.post("/research", headers=headers, json=data)
    assert r.status_code == 502 and "private" not in r.text
    assert (
        client.post("/research", headers=headers, json={**data, "history": True}).json()
        == []
    )
    assert client.post("/research", headers=headers, json=data).status_code == 429


def test_split_and_currency(tmp_path):
    from vrt.models import evaluate

    cfg = configure(ROOT / "config")
    s = next(iter(cfg["stocks"]))
    a = dict(period="2025-12-31", TOTAL_SHARE=100, EPSJB=2, currency="CNY")
    q = dict(price=12, shares=100, currency="CNY")
    d = dict(daily_prices=[q], financial_ratios=[a])
    health = {k: dict(status="FRESH") for k in d}

    def result():
        return evaluate(
            cfg["stocks"][s], d, health, cfg["valuation_models"], "2026-03-10"
        )[0]["forward_pe"]["status"]

    assert result() == "REFERENCE_ONLY"
    q["shares"] = 200
    assert result() == "INSUFFICIENT_DATA"
    q.update(shares=100, currency="USD")
    assert result() == "INSUFFICIENT_DATA"
