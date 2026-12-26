import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parents[1]
CN = ZoneInfo("Asia/Shanghai")


def now() -> str:
    return datetime.now(CN).isoformat()


def dump(x) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True, allow_nan=False)


def digest(x) -> str:
    return hashlib.sha256(dump(x).encode()).hexdigest()


def atomic(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf8"
    ) as f:
        f.write(text)
    os.replace(f.name, path)


def configure(folder: Path) -> dict:
    cfg = {f.stem: yaml.safe_load(f.read_text()) for f in folder.glob("*.yaml")}
    stocks = {}
    for c in cfg["watchlist"]["watchlist"]:
        s = c["symbol"]
        if (
            not re.fullmatch(
                r"(SSE|SZSE):\d{6}|HKEX:\d{5}|(?:NYSE|NASDAQ):[A-Z.]{1,10}", s
            )
            or s in stocks
        ):
            raise ValueError("invalid/duplicate symbol")
        if c.get("enabled", True):
            stocks[s] = {
                k: c[k]
                for k in ["name", "symbol", "industry", "type", "valuation_models"]
            }
            if "preferred_model" in c:
                stocks[s]["preferred_model"] = c["preferred_model"]
    if not stocks:
        raise ValueError("empty watchlist")
    cfg["providers"]["types"] = {s: c["type"] for s, c in stocks.items()}
    cfg["providers"]["filings"] = cfg.get("filings", {})
    cfg["providers"]["quarterly"] = cfg.get("quarterly", {})
    candidates = {}
    for c in cfg.get("universe", {}).get("candidates", []):
        s = c["symbol"]
        if (
            not re.fullmatch("SSE:6[0-9]{5}|SZSE:[03][0-9]{5}", s)
            or s in candidates
            or c["exchange"] != s.split(":")[0]
            or (s in stocks and c["name"] != stocks[s]["name"])
        ):
            raise ValueError("invalid candidate " + s)
        if c["enabled"]:
            candidates[s] = c
            cfg["providers"]["types"].setdefault(s, c["business_type"])
    cfg["providers"]["listed"] = {
        s: c["listed"] for s, c in candidates.items() if c.get("listed")
    }
    cfg["candidates"] = candidates
    cfg["stocks"] = stocks
    return cfg


@contextmanager
def timed(seconds, key):
    start = time.monotonic()
    try:
        yield
    finally:
        seconds[key] += time.monotonic() - start


# Time SQLite calls only. Iteration must exclude work done between rows.
class Cursor(sqlite3.Cursor):
    def fetchone(self):
        with (
            timed(self.connection.seconds, "sqlite"),
            timed(self.connection.seconds, "sqlite_read"),
        ):
            return super().fetchone()

    def __next__(self):
        with (
            timed(self.connection.seconds, "sqlite"),
            timed(self.connection.seconds, "sqlite_read"),
        ):
            return super().__next__()


class Connection(sqlite3.Connection):
    def execute(self, sql, parameters=()):
        with (
            timed(self.seconds, "sqlite"),
            timed(
                self.seconds,
                "sqlite_read"
                if sql.lstrip().lower().startswith("select")
                else "sqlite_write",
            ),
        ):
            return self.cursor(Cursor).execute(sql, parameters)

    def __exit__(self, *args):
        with timed(self.seconds, "sqlite"), timed(self.seconds, "sqlite_write"):
            return super().__exit__(*args)


def connect(path: Path, cfg: dict) -> sqlite3.Connection:
    path.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path / "vrt.sqlite", timeout=30, factory=Connection)
    db.seconds = Counter()
    db.cache = path / "derived"
    db.code_version = digest(
        {p.name: p.read_text() for p in sorted(Path(__file__).parent.glob("*.py"))}
    )
    db.row_factory = sqlite3.Row
    db.executescript(Path(__file__).with_name("schema.sql").read_text())
    with db:
        db.execute("delete from watchlists")
        for s, c in cfg["stocks"].items():
            db.execute("insert or replace into companies values(?,?)", (s, dump(c)))
            db.execute("insert into watchlists values(?)", (s,))
        for k in cfg["providers"]["datasets"]:
            if not re.fullmatch("[a-z_]+", k):
                raise ValueError(k)
            db.execute(
                f"create view if not exists {k} as select * from records where dataset='{k}'"
            )
    return db


def rows(db, s, k, at):
    q = """SELECT *,row_number() over(partition by period order by retrieved desc) as n
 FROM records WHERE symbol=? and dataset=? and retrieved<=? and published<=?"""
    return [
        dict(
            json.loads(r["payload"]),
            provider=r["provider"],
            retrieved=r["retrieved"],
            revision=r["revision"],
        )
        for r in db.execute(
            "select * from (" + q + ") where n=1 order by period desc",
            (s, k, at, at[:10]),
        )
    ]


def save(db, s, k, provider, items, at):
    old = {r["period"]: r for r in rows(db, s, k, at)}
    for item in items:
        h = digest(item)
        if old.get(item["period"], {}).get("revision") != h:
            db.execute(
                "insert into records values(?,?,?,?,?,?,?,?)",
                (s, k, item["period"], item["published"], at, provider, h, dump(item)),
            )


def cached(db, slot, inputs, compute):
    """Local derived results only. Excluded from history and site."""
    key = digest([db.code_version, inputs])
    path = db.cache / (slot + ".json")
    if path.exists():
        entry = json.loads(path.read_text())
        if entry["key"] == key:
            db.seconds["analysis_hits"] += 1
            return entry["result"]
    result = compute()
    atomic(path, dump(dict(key=key, result=result)))
    return result
