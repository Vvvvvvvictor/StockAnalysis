"""Append-only private history. The manifest authenticates content within trusted Git."""

import fcntl
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

tables = (
    "records",
    "attempts",
    "valuation_results",
    "pipeline_runs",
    "candidate_history",
)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def signature(db):
    schema = db.execute(
        "select name,sql from sqlite_master where type='table' order by name"
    )
    return hashlib.sha256(json.dumps([tuple(r) for r in schema]).encode()).hexdigest()


def state(db):
    counts, marks = {}, {}
    for k in tables:
        counts[k], marks[k] = db.execute(
            f"select count(*),coalesce(max(rowid),0) from {k}"
        ).fetchone()
    return dict(counts=counts, watermarks=marks)


def verify(db, expected):
    if (
        db.execute("pragma integrity_check").fetchone()[0] != "ok"
        or state(db) != expected
    ):
        raise ValueError("archive mismatch")


@contextmanager
def publish(path, replace=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        yield tmp
        if replace:
            os.replace(tmp, path)
        else:
            os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read(path):
    with gzip.open(path, "rt") as f:
        return json.load(f)


def metadata(batch):
    # Older batches predate compact candidate history.
    return dict(
        counts={"candidate_history": 0, **batch["counts"]},
        watermarks={"candidate_history": 0, **batch.get("watermarks", batch["counts"])},
    )


def replay(db, files):
    with db:
        for path in files:
            batch = read(path)
            for k in tables:
                rows = batch.get(k, []) if k == "candidate_history" else batch[k]
                if not rows:
                    continue
                marks = batch.get("ids", {}).get(k)
                if marks is None:
                    last = batch["counts"][k]
                    marks = range(last - len(rows) + 1, last + 1)
                db.executemany(
                    f"insert into {k}(rowid,"
                    + ",".join(r[1] for r in db.execute(f"pragma table_info({k})"))
                    + ") values("
                    + ",".join("?" * (len(rows[0]) + 1))
                    + ")",
                    ((i, *row) for i, row in zip(marks, rows, strict=True)),
                )
            if state(db) != metadata(batch):
                raise ValueError("archive mismatch")


def prefix(hashes):
    return hashlib.sha256("".join(hashes).encode()).hexdigest()


def restore_history(db, files, hashes, cp, tmp, expected):
    if any(state(db)["counts"].values()):
        raise ValueError("restore requires an empty initialized history")
    stage_path = tmp / "stage"
    offset = 0
    if cp:
        try:
            offset = cp["last"] + 1
            if (
                not 0 < offset <= len(files)
                or cp["prefix"] != prefix(hashes[:offset])
                or cp["schema"] != signature(db)
                or cp["version"] != db.execute("pragma user_version").fetchone()[0]
            ):
                raise ValueError("incompatible checkpoint")
            path = files[0].parent / f"checkpoint-{offset - 1:07}.sqlite.gz"
            if sha(path) != cp["sha256"]:
                raise ValueError("checkpoint digest")
            with gzip.open(path) as f, stage_path.open("wb") as out:
                shutil.copyfileobj(f, out)
            if sha(stage_path) != cp["sqlite_sha256"]:
                raise ValueError("database digest")
            with closing(sqlite3.connect(stage_path)) as snap:
                if signature(snap) != signature(db) or state(snap) != metadata(cp):
                    raise ValueError("checkpoint state")
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, EOFError):
            print("[ARCHIVE] checkpoint rejected, replaying all batches", flush=True)
            stage_path.unlink(missing_ok=True)
            offset = 0
    with closing(sqlite3.connect(stage_path)) as stage:
        if not offset:
            db.backup(stage)
        replay(stage, files[offset:])
        verify(stage, expected)
        with stage:
            stage.execute("delete from watchlists")
            stage.execute("delete from companies")
            for k in ("companies", "watchlists"):
                stage.executemany(
                    f"insert into {k} values("
                    + ",".join("?" * (2 if k == "companies" else 1))
                    + ")",
                    db.execute(f"select * from {k}"),
                )
        stage.backup(db)
    return offset


def append(db, folder, files, hashes, cp, tmp, every, size, previous):
    snapshot = tmp / "current"
    with closing(sqlite3.connect(snapshot)) as snap:
        db.backup(snap)
        latest = state(snap)
        batch = dict(latest, ids={})
        for k in tables:
            watermark = previous["watermarks"][k] if previous else 0
            count = previous["counts"][k] if previous else 0
            data = snap.execute(
                f"select rowid,* from {k} where rowid>? order by rowid", (watermark,)
            ).fetchall()
            if count + len(data) != latest["counts"][k]:
                raise ValueError("non-append history")
            batch[k] = [r[1:] for r in data]
            batch["ids"][k] = [r[0] for r in data]
        index = len(files)
        path = folder / f"batch-{index:07}.json.gz"
        with publish(path) as out:
            with gzip.open(out, "wt", compresslevel=4) as f:
                json.dump(batch, f, ensure_ascii=False)
        hashes.append(sha(path))
        files.append(path)
        start = cp["last"] + 1 if cp else 0
        if (
            len(files) - start >= every
            or sum(p.stat().st_size for p in files[start:]) >= size
        ):
            verify(snap, latest)
            cp = dict(
                latest,
                last=index,
                prefix=prefix(hashes),
                schema=signature(snap),
                version=snap.execute("pragma user_version").fetchone()[0],
                created=datetime.now(timezone.utc).isoformat(),
            )
    if cp and cp["last"] == index:
        path = folder / f"checkpoint-{index:07}.sqlite.gz"
        with publish(path) as out:
            with (
                snapshot.open("rb") as f,
                gzip.open(out, "wb", compresslevel=3) as target,
            ):
                shutil.copyfileobj(f, target)
        cp.update(sha256=sha(path), sqlite_sha256=sha(snapshot))
    with publish(folder / "manifest.json", True) as out:
        out.write_text(
            json.dumps(
                dict(
                    version=2,
                    batches=hashes,
                    checkpoint=cp,
                    state=latest,
                    tail=prefix(hashes + [json.dumps(latest, sort_keys=True)]),
                )
            )
        )


def archive(db, folder, restore, every=30, size=64 << 20):
    restore_mode = restore
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as scratch:
        fd = os.open(folder, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            files = sorted(folder.glob("batch-*.json.gz"))
            if any(p.name != f"batch-{i:07}.json.gz" for i, p in enumerate(files)):
                raise ValueError("history gap")
            path = folder / "manifest.json"
            manifest = json.loads(path.read_text()) if path.exists() else {}
            hashes = [sha(p) for p in files]
            known = manifest.get("batches", [])
            if known != hashes[: len(known)] or (
                known
                and manifest["tail"]
                != prefix(known + [json.dumps(manifest["state"], sort_keys=True)])
            ):
                raise ValueError("history digest or tail mismatch")
            expected = (
                manifest.get("state") if hashes == known else metadata(read(files[-1]))
            )
            if expected:
                expected = metadata(expected)
            cp = manifest.get("checkpoint")
            offset = 0
            if restore_mode:
                if files:
                    offset = restore_history(
                        db, files, hashes, cp, Path(scratch), expected
                    )
                elif path.exists():
                    raise ValueError("empty archive")
            elif not known or hashes != known or state(db) != expected:
                append(
                    db, folder, files, hashes, cp, Path(scratch), every, size, expected
                )
        finally:
            os.close(fd)
    print(
        f"[ARCHIVE] restore={restore_mode} batches={len(files)} checkpoint_batches={offset} elapsed={time.monotonic() - started:.3f}s"
    )
    return offset


if __name__ == "__main__":
    if sys.argv[1] not in ("restore", "save"):
        raise ValueError("archive mode")
    with closing(
        sqlite3.connect(Path(sys.argv[2]).resolve().as_uri() + "?mode=rw", uri=True)
    ) as db:
        archive(
            db,
            Path(sys.argv[3]),
            sys.argv[1] == "restore",
            int(os.getenv("VRT_CHECKPOINT_BATCHES") or 30),
            int(os.getenv("VRT_CHECKPOINT_BYTES") or 64 << 20),
        )
