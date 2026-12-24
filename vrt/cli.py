import argparse
from .store import ROOT, Path, configure, connect, now, dump
from .providers import Provider, PRICE, quality


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("cmd", choices="init update doctor valuate".split())
    parser.add_argument("--config", type=Path, default=ROOT / "config")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--symbol")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    g = parser.add_mutually_exclusive_group()
    for flag in ["quotes-only", "financials", "full"]:
        g.add_argument("--" + flag, action="store_true")
    a = parser.parse_args()
    cfg = configure(a.config)
    if a.symbol and a.symbol not in cfg["stocks"]:
        parser.error("unknown symbol")
    symbols = [a.symbol] if a.symbol else list(cfg["stocks"])
    keys = [
        k
        for k in cfg["providers"]["datasets"]
        if (not a.quotes_only or k == PRICE) and (not a.financials or k != PRICE)
    ]
    if a.dry_run:
        print(dump([a.cmd, symbols, keys]))
        return
    db = connect(a.data_dir, cfg)
    provider = Provider(cfg["providers"])
    if a.cmd == "init":
        return
    if a.cmd == "valuate":
        from .snapshot import create

        with db:
            for s in symbols:
                print(dump(create(db, cfg, s)))
        return
    for s in symbols:
        for k in keys:
            if a.cmd == "update":
                provider.update(db, s, k, a.full)
            print(dump(quality(db, s, k, now(), cfg["data_quality"])), flush=True)
