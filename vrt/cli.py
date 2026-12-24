import argparse

from .providers import PRICE, quality
from .store import ROOT, Path, configure, connect, dump, now


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "cmd",
        choices="init pipeline update doctor valuate build serve export prompt research serve-api".split(),
    )
    parser.add_argument("--config", type=Path, default=ROOT / "config")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--symbol")
    parser.add_argument("--site", type=Path, default=ROOT / "site")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    g = parser.add_mutually_exclusive_group()
    for flag in ["quotes-only", "financials", "full", "filings-only"]:
        g.add_argument("--" + flag, action="store_true")
    parser.add_argument("--dataset", action="append", help="更新指定数据集，可重复")
    a = parser.parse_args()
    cfg = configure(a.config)
    if a.symbol and a.symbol not in cfg["stocks"]:
        parser.error("unknown symbol")
    symbols = [a.symbol] if a.symbol else list(cfg["stocks"])
    if a.dataset and set(a.dataset) - cfg["providers"]["datasets"].keys():
        parser.error("unknown dataset")
    keys = [
        k
        for k in cfg["providers"]["datasets"]
        if (not a.dataset or k in a.dataset)
        and (not a.filings_only or k == "annual_filings")
        and (not a.quotes_only or k == PRICE)
        and (not a.financials or k != PRICE)
    ]
    if a.dry_run:
        print(dump([a.cmd, symbols, keys]))
        return
    if a.cmd == "serve":
        from functools import partial
        from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

        ThreadingHTTPServer(
            ("127.0.0.1", a.port), partial(SimpleHTTPRequestHandler, directory=a.site)
        ).serve_forever()
    if a.cmd == "serve-api":
        import uvicorn

        from plugins.llm.api import server

        uvicorn.run(
            server(cfg, a.data_dir, a.site),
            host="127.0.0.1",
            port=a.port,
            access_log=False,
        )
        return
    db = connect(a.data_dir, cfg)
    if a.cmd in ("pipeline", "update"):
        from .pipeline import pipeline

        return pipeline(db, cfg, a, symbols, keys)
    if a.cmd in ("prompt", "research"):
        if not a.symbol:
            parser.error("--symbol required")
        from plugins.llm.service import prompt, research

        from .snapshot import load

        x = load(db, a.symbol)
        if a.cmd == "research":
            print(dump(research(cfg["app"], a.data_dir, x)))
        else:
            print(
                prompt(
                    x,
                    cfg["app"]["public_url"].rstrip("/")
                    + "/stocks/"
                    + a.symbol.replace(":", "-")
                    + "/research.html",
                )
            )
        return
    if a.cmd == "init":
        return
    if a.cmd in ("build", "export"):
        from .web import build

        build(db, cfg, a.site)
        print(a.site)
        return
    if a.cmd == "valuate":
        from .snapshot import create

        with db:
            for s in symbols:
                print(dump(create(db, cfg, s)))
        return
    for s in symbols:
        for k in keys:
            print(dump(quality(db, s, k, now(), cfg["data_quality"])), flush=True)
