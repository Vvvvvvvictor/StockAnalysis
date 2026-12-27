"""Durable page checkpoint. Merge into an isolated stock database after collection."""

import json
import sys
import time
from pathlib import Path

import requests

from vrt.disclosures import notices
from vrt.providers import event
from vrt.store import ROOT, atomic, configure, connect, dump, now, rows, save


def collect(folder, db=None, seconds=None):
    deadline = time.monotonic() + seconds if seconds else None
    cfg = configure(ROOT / "config")["providers"]
    http = requests.Session()

    def get(url, **params):
        time.sleep(0.75)
        r = http.get(url, params=params, timeout=15)
        r.raise_for_status()
        return r

    active = sorted(cfg["types"])
    while active:
        pending = []
        for s in active:
            path = folder / s.split(":")[1]
            state = path / "state.json"
            meta = (
                json.loads(state.read_text())
                if state.exists()
                else dict(page=1, since="")
            )
            if deadline and time.monotonic() >= deadline:
                return
            if db is not None and not state.exists():
                cursor = rows(db, s, "notice_cursor", now())
                if cursor:
                    meta = cursor[0]["cursor"]
                    if meta["done"]:
                        continue  # daily provider maintains the head
            try:
                page, items, total, done = next(
                    notices(
                        get,
                        cfg["providers"]["notices"],
                        path.name,
                        event,
                        meta["page"],
                        meta["since"],
                    )
                )
                if not items:
                    raise ValueError("空响应")
                latest = max([meta.get("latest", "")] + [d for d, _ in items])
                atomic(
                    path / f"{now()[:10]}-{page}-{items[0][1]['id']}.json", dump(items)
                )
                cursor = dict(
                    page=1 if done else page + 1,
                    since=latest if done else meta["since"],
                    latest=latest,
                    total=total,
                    done=done,
                )
                if db is not None:
                    persist(db, s, items, cursor)
                atomic(state, dump(cursor))
                print(s, page, len(items), total, done, flush=True)
                if not done:
                    pending.append(s)
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                print(s, str(exc)[:120], flush=True)
        active = pending


def persist(db, s, batch, cursor):
    at = now()
    items = {item["id"]: (d, item) for d, item in batch}
    days = {d for d, _ in items.values()}
    groups = {d: {} for d in days}
    seen = set()
    for row in rows(db, s, "notice_index", at):
        for old in row["events"]:
            seen.add(old["id"])
            if old["id"] in items and items[old["id"]][0] != row["period"]:
                groups.setdefault(row["period"], {})
        for old in row["events"]:
            if row["period"] in groups and old["id"] not in items:
                groups[row["period"]][old["id"]] = old
    for key, (d, item) in items.items():
        groups[d][key] = item
    if cursor["done"] and len(seen | items.keys()) < cursor["total"]:
        cursor.update(done=False, page=1, since="")
    with db:
        save(
            db,
            s,
            "notice_index",
            "notices",
            [
                dict(period=d, published=d, events=list(entries.values()))
                for d, entries in groups.items()
            ],
            at,
        )
        save(
            db,
            s,
            "notice_cursor",
            "notices",
            [dict(period="1990-01-01", published=at[:10], cursor=cursor)],
            at,
        )


def merge(folder, target):
    cfg = configure(ROOT / "config")
    db = connect(target, cfg)
    for s in cfg["providers"]["types"]:
        path = folder / s.split(":")[1]
        if not (path / "state.json").exists():
            continue
        meta = json.loads((path / "state.json").read_text())
        items = [
            pair
            for f in sorted(path.glob("2*.json"))
            for pair in json.loads(f.read_text())
        ]
        persist(db, s, items, meta)


if __name__ == "__main__":
    if sys.argv[1] == "--sync":
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            collect(
                Path(tmp),
                connect(Path(sys.argv[2]), configure(ROOT / "config")),
                int(sys.argv[3]) if len(sys.argv) > 3 else None,
            )
    elif len(sys.argv) == 2:
        collect(Path(sys.argv[1]))
    else:
        merge(Path(sys.argv[1]), Path(sys.argv[2]))
