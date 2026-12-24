import pytest
import requests

from vrt.providers import PRICE, Provider, quality, session
from vrt.store import ROOT, configure, connect, dump, now, rows


def test_retention(tmp_path, monkeypatch):
    cfg = configure(ROOT / "config")
    db = connect(tmp_path, cfg)
    p = Provider(cfg["providers"])
    p.cfg["datasets"][PRICE] = ["tencent", "eastmoney"]
    s = next(iter(cfg["stocks"]))

    def fetch(src, *args):
        if src == "tencent":
            raise requests.Timeout
        return [dict(price=10, period="2024-06-14", published="2024-06-14")]

    monkeypatch.setattr(p, "fetch", fetch)
    assert p.update(db, s, PRICE) == "SUCCESS"
    assert p.update(db, s, PRICE) == "SKIPPED"
    monkeypatch.setattr(p, "fetch", lambda *args: fetch("tencent"))
    assert p.update(db, s, PRICE, True) == "FAILED"
    assert quality(db, s, PRICE, now(), cfg["data_quality"])["retained"]
    assert rows(db, s, PRICE, now())[0]["price"] == 10
    assert not rows(db, s, PRICE, "2024-06-15")
    with pytest.raises(RuntimeError), db:
        db.execute("delete from records")
        raise RuntimeError
    assert len(rows(db, s, PRICE, now())) == 1


def test_calendar():
    assert session("2024-10-02") == "2024-09-30"
    assert session("2024-10-08", False) == "2024-09-30"
    with pytest.raises(ValueError):
        dump(float("nan"))
