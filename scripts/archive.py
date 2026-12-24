"""Back up append-only rows to a dedicated PRIVATE history repository."""

import gzip
import json
import sqlite3
import sys
from pathlib import Path

tables = ("records", "attempts", "valuation_results", "pipeline_runs")


def archive(db, folder, restore):
    files = sorted(folder.glob("batch-*.json.gz"))
    if restore:
        with db:
            for i, path in enumerate(files):
                if path.name != f"batch-{i:07}.json.gz":
                    raise ValueError("history gap")
                with gzip.open(path, "rt") as f:
                    batch = json.load(f)
                for k in tables:
                    for row in batch[k]:
                        db.execute(
                            f"insert into {k} values(" + ",".join("?" * len(row)) + ")",
                            row,
                        )
                    if (
                        db.execute(f"select count(*) from {k}").fetchone()[0]
                        != batch["counts"][k]
                    ):
                        raise ValueError("archive mismatch")
    else:
        counts = {k: 0 for k in tables}
        if files:
            with gzip.open(files[-1], "rt") as f:
                counts = json.load(f)["counts"]
        batch = {
            k: db.execute(
                f"select * from {k} where rowid>? order by rowid", (counts[k],)
            ).fetchall()
            for k in tables
        }
        batch["counts"] = {k: counts[k] + len(batch[k]) for k in tables}
        with gzip.open(folder / f"batch-{len(files):07}.json.gz", "xt") as f:
            json.dump(batch, f, ensure_ascii=False)


if __name__ == "__main__":
    archive(sqlite3.connect(sys.argv[2]), Path(sys.argv[3]), sys.argv[1] == "restore")
