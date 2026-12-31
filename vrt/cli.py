import argparse

from .providers import PRICE, quality
from .store import ROOT, Path, configure, connect, dump, now


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "cmd",
        choices="init screen backfill pipeline update doctor valuate build serve export prompt research serve-api".split(),
    )
    parser.add_argument("--config", type=Path, default=ROOT / "config")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--symbol")
    parser.add_argument("--site", type=Path, default=ROOT / "site")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument(
        "--serial", action="store_true", help="按供应商串行执行网络任务"
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--universe", action="store_true")
    parser.add_argument(
        "--exclude-watchlist",
        action="store_true",
        help="仅更新非自选候选，配合后续 pipeline",
    )
    parser.add_argument("--years", type=int, default=10, choices=range(1, 11))
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int)
    g = parser.add_mutually_exclusive_group()
    for flag in [
        "quarterly",
        "valuation-history",
        "quotes-only",
        "financials",
        "full",
        "filings-only",
    ]:
        g.add_argument("--" + flag, action="store_true")
    parser.add_argument("--dataset", action="append", help="更新指定数据集，可重复")
    a = parser.parse_args()
    cfg = configure(a.config)
    if a.serial:
        cfg["providers"]["parallel_fetch"]["enabled"] = False
    from .providers import STATEMENTS

    pool = cfg["candidates"] if a.universe else cfg["stocks"]
    if a.exclude_watchlist:
        if a.cmd != "update" or not a.universe:
            parser.error("--exclude-watchlist requires update --universe")
        pool = {s: c for s, c in pool.items() if s not in cfg["stocks"]}
    if a.cmd == "backfill":
        a.valuation_history = True
        a.full = True
        a.cmd = "update"
    cfg["providers"]["years"] = a.years
    if a.symbol and a.symbol not in pool:
        parser.error("unknown symbol")
    symbols = [a.symbol] if a.symbol else list(pool)[a.offset :][: a.limit]
    if not symbols or a.offset < 0 or (a.limit is not None and a.limit < 1):
        parser.error("invalid batch")
    if a.dataset and set(a.dataset) - cfg["providers"]["datasets"].keys():
        parser.error("unknown dataset")
    keys = [
        k
        for k in cfg["providers"]["datasets"]
        if (not a.dataset or k in a.dataset)
        and (not a.filings_only or k in ("annual_filings", "quarterly_filings"))
        and (
            not a.quarterly
            or k
            in STATEMENTS | {"announcements", "quarterly_filings", "annual_filings"}
        )
        and (not a.valuation_history or k == "historical_valuation")
        and (
            not a.universe
            or a.dataset
            or a.valuation_history
            or k
            in STATEMENTS
            | {PRICE, "announcements", "historical_valuation", "dividends", "earnings_forecasts"}
        )
        and (not a.quotes_only or k == PRICE)
        and (not a.financials or k != PRICE)
    ]
    if not keys:
        parser.error("empty dataset selection")
    keys.sort(key=lambda k: k != "announcements")
    a.scheduled = not (
        a.full
        or a.dataset
        or a.quarterly
        or a.valuation_history
        or a.financials
        or a.quotes_only
        or a.filings_only
    )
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
    if a.cmd == "screen":
        from .screen import screen

        print(dump(screen(db, cfg, a.data_dir)))
        return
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
        from .snapshot import create_many

        with db:
            for result in create_many(db, cfg, symbols):
                print(dump(result))
        return
    for s in symbols:
        for k in keys:
            print(dump(quality(db, s, k, now(), cfg["data_quality"])), flush=True)
