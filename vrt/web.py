import gzip
import json
import os
import re
import shutil
import tempfile
import time
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, Undefined

from plugins.llm.service import TASKS, prompt

from .backtest import history as validation_history
from .bank import TABLES
from .disclosures import archive
from .fields import FIELD_NAMES, SCREEN, field_page, gap
from .history import monthly
from .industry import study
from .dynamic import research
from . import fundamentals
from scripts.dynamic_daily import sources
from .overview import FIELDS, values
from .screen import overview, research_pool
from .snapshot import check, history, load, snapshot
from .store import ROOT, digest, dump, rows
from .terms import INPUT_UNITS, NAMES, TASK_NAMES, substitution


def translate(text):
    if text is True:
        return "是"
    if text is False:
        return "否"
    return re.sub(
        r"(?<![A-Za-z0-9_])[a-zA-Z][a-zA-Z_0-9]*(?![a-zA-Z_0-9])",
        lambda m: NAMES.get(m[0], FIELD_NAMES.get(m[0], SCREEN.get(m[0],(m[0],))[0])),
        str(text),
    )


def fmt(v, percent=False):
    if isinstance(v, (Undefined, type(None))):
        return "数据缺失"
    if isinstance(v, (float, int)):
        if percent:
            return f"{v:.1%}"
        if abs(v) >= 1e7:
            return f"{v / 1e8:,.2f} 亿"
        return f"{v:,.2f}"
    return str(v)


def slug(s):
    return s.replace(":", "-")


def annual_profits(x):
    return [
        {"period": r["period"], "PARENTNETPROFIT": r.get("PARENTNETPROFIT")}
        for r in x["financial_metrics"]
        if r["period"].endswith("12-31")
    ][:10]


def chart_rows(x):
    keys = {
        "period",
        "bank",
        "reported_earnings_ttm",
        "statutory_adjusted_earnings_ttm",
        "normalized_operating_earnings_ttm",
        "SALE_EXPENSE_rate",
        "MANAGE_EXPENSE_rate",
        "RESEARCH_EXPENSE_rate",
    }
    for field in ("PARENTNETPROFIT", "TOTALOPERATEREVE", "NETCASH_OPERATE", "fcf"):
        keys.update(field + suffix for suffix in ("", "_quarter", "_ttm"))
    return [{k: r[k] for k in keys.intersection(r)} for r in x["financial_metrics"]]


def report(x):
    return (
        "# "
        + x["company"]["name"]
        + " · "
        + x["company"]["symbol"]
        + "\n\n"
        + x["generated_at"]
        + "\n\n"
        + "\n\n".join(
            "## "
            + k
            + "\n\n```json\n"
            + json.dumps(
                v,
                ensure_ascii=False,
                indent=2
                if k not in ("financial_statements", "financial_metrics")
                else None,
                separators=(",", ":"),
            )
            + "\n```"
            for k, v in x.items()
        )
    )


def validate_site(site, stocks):
    for f in [site / "index.html", site / "style.css", site / "app.js"]:
        if not f.stat().st_size:
            raise ValueError(f.name)
    for s in stocks:
        folder = site / "stocks" / slug(s)
        for f in [
            "index.html",
            "research.html",
            "filings.html",
            "announcements.html",
            "fields.html",
            "research.json",
            "research.md",
            "prompt.txt",
        ]:
            if not (folder / f).stat().st_size:
                raise ValueError(f)

        snapshot = json.loads((folder / "research.json").read_text())
        check(snapshot)
        if snapshot["company"]["symbol"] != s:
            raise ValueError("stock mismatch")
    secrets = [
        v
        for k, v in os.environ.items()
        if k.startswith("VRT_") and ("KEY" in k or "TOKEN" in k) and v
    ]
    for path in site.rglob("*"):
        if path.is_symlink():
            raise ValueError("symlink in site")
        if path.is_file():
            if (
                path.suffix not in (".html", ".json", ".md", ".txt", ".js", ".css")
                and path.name != ".vrt"
            ):
                raise ValueError("unexpected asset")
            t = path.read_text()
            if any(
                symbol.replace("-", ":") not in stocks
                for symbol in re.findall(r"(?:SSE|SZSE)[:-]\d{6}", t)
            ):
                raise ValueError(f"inactive symbol in {path.name}")
            if path.suffix == ".json":
                obj = json.loads(t)
                dump(obj)
                if path.parent.parent.name == "stocks" and path.name != "research.json":
                    check(obj)
                    if (
                        path.stem != obj["snapshot_id"]
                        or slug(obj["company"]["symbol"]) != path.parent.name
                    ):
                        raise ValueError("invalid historical id")
            if any(v in t for v in secrets) or re.search(
                r"(?:sk-|ghp_|AIza)[A-Za-z0-9_-]{24,}", t
            ):
                raise ValueError("possible secret in site")


def waterfall(bridge):
    labels = dict(
        TOTALOPERATEREVE="收入",
        OPERATE_COST="营业成本",
        SALE_EXPENSE="销售费用",
        MANAGE_EXPENSE="管理费用",
        RESEARCH_EXPENSE="研发费用",
        CREDIT_IMPAIRMENT_INCOME="信用减值",
        ASSET_IMPAIRMENT_INCOME="资产减值",
        INVEST_INCOME="投资收益",
        INCOME_TAX="所得税",
        MINORITY_INTEREST="少数股东损益",
        SALES_SERVICES="销售收现",
        BUY_SERVICES="采购付现",
        PAY_STAFF_CASH="职工付现",
        PAY_ALL_TAX="税费付现",
        RECEIVE_OTHER_OPERATE="其他经营流入",
        PAY_OTHER_OPERATE="其他经营流出",
        NETCASH_OPERATE="经营活动",
        NETCASH_INVEST="投资活动",
        NETCASH_FINANCE="筹资活动",
        RATE_CHANGE_EFFECT="汇率影响",
    )
    parts = [*bridge["parts"].items(), ("残差", bridge["residual"])]
    levels = [0]
    for _, v in parts:
        levels.append(levels[-1] + v)
    lo = min(levels)
    scale = 100 / (max(levels) - lo or 1)
    for (name, v), start in zip(
        parts + [("合计", bridge["change"])], levels[:-1] + [0]
    ):
        yield (
            labels.get(name, name),
            (min(start, start + v) - lo) * scale,
            abs(v) * scale,
            v,
        )


def build(db, cfg, site: Path, current=None):
    env = Environment(loader=FileSystemLoader(ROOT / "frontend"), autoescape=True)
    env.policies["json.dumps_kwargs"] = {"ensure_ascii": False, "allow_nan": False}
    env.filters.update(f=fmt, slug=slug, zh=translate)
    env.globals.update(
        screen_labels=SCREEN,task_names=TASK_NAMES,
        input_units=INPUT_UNITS,
        gap=gap,
        terms=cfg["terms"],
        names=NAMES,
        substitution=substitution,
    )
    app = cfg["app"]
    api = app.get("api_url") if app["llm"]["enabled"] else None
    if api and not re.fullmatch(
        r"https://[a-zA-Z0-9.:-]+(/[a-zA-Z0-9_/-]*)?|http://127[.]0[.]0[.]1:[0-9]+", api
    ):
        raise ValueError("invalid API URL")
    stocks = {s: load(db, s) for s in cfg["stocks"]}
    validation = validation_history(db, max(x["generated_at"] for x in stocks.values()))
    begun = time.monotonic()
    total = len(cfg["candidates"].keys() | stocks.keys())
    for s in cfg["candidates"]:
        if s not in stocks:
            x = stocks[s] = snapshot(db, cfg, s, validation)
            x["valuation_history"] = (
                history(db, s, x["generated_at"]) + x["valuation_history"]
            )
            if len(stocks) % 10 == 0:
                print(
                    f"[BUILD] Phase 3 | {len(stocks)}/{total} stocks | elapsed {time.monotonic() - begun:.1f}s",
                    flush=True,
                )
    policy = cfg["industry_valuation"]
    candidates, operating = research_pool(db, cfg, stocks)
    summary_keys = (
        "symbol",
        "name",
        "industry",
        "old",
        "total",
        "quality",
        "price",
        "coverage",
        "grade",
        "absolute",
        "relative",
        "growth",
        "safety",
        "pool_rank",
        "pool_size",
        "industry_rank",
        "industry_size",
        "business_model",
        "confidence",
        "risks",
    )
    summaries = [
        {**item["latest"], **{k: item[k] for k in summary_keys}}
        for item in operating.values()
    ]
    industries, points = overview(
        candidates, stocks, cfg.get("approved_composites", {})
    )
    rates = [
        r
        for x in stocks.values()
        for r in x["macro_data"]
        if r.get("EMM00166466") is not None
    ]
    cache = db.cache.parent / "industry_stats.json"
    if not cache.exists():
        cache = ROOT / "docs/industry/industry_stats.json"
    stats = json.loads(cache.read_text()) if cache.exists() else {}
    folder = db.cache.parent / "dynamic"
    fit = json.loads((ROOT / "docs/dynamic/fit.json").read_text())
    nbs = max(folder.glob("nbs-*.json"), default=ROOT / "docs/dynamic/nbs.json")
    official = json.loads(nbs.read_text())
    inputs=json.loads((ROOT / "docs/dynamic/annual.json").read_text())
    latest_day=max(x["market_price"].get("period") or x["generated_at"][:10] for x in stocks.values())
    latest_rate=max((r for r in rates if max(r["period"],r["published"])<=latest_day),key=lambda r:r["period"],default={})
    rf=latest_rate.get("EMM00166466")
    sectors=fundamentals.sectors(policy,inputs,rf/100 if rf is not None else None,operating)
    histories={}

    for symbol, x in stocks.items():
        op = operating[symbol]
        day = x["market_price"].get("period") or x["generated_at"][:10]
        rate = max(
            (
                r
                for r in rates
                if r["period"] <= day
                and r["published"] <= day
                and 0
                <= (date.fromisoformat(day) - date.fromisoformat(r["period"])).days
                <= 30
            ),
            key=lambda r: r["period"],
            default={},
        )
        x["op2"] = {k: op[k] for k in summary_keys}
        x["industry_research"] = study(
            x,
            op,
            policy,
            rate,
            stats.get("industries", {}) if stats.get("asof", "") <= day else {},
        )
        x["sotp"] = research(x, op, policy, fit, sources(folder,symbol[-6:]))
        records=rows(db,symbol,"historical_valuation",x["generated_at"])
        histories[symbol]=records
        earlier=folder/"bao"/(symbol[-6:]+".json.gz")
        if earlier.exists():
            with gzip.open(earlier) as raw:
                records=records+json.load(raw)
        sector=sectors[op["industry"]]
        x["fundamental"]=fundamentals.company(x,op,sector,inputs["boards"][sector["board"]],inputs,records)
    fundamentals.peers(stocks)
    for name, sector in sectors.items():
        for key in ("core", "core_da"):
            sector[key] = fundamentals.med(
                v["fundamental"]["implied"][key] for v in stocks.values()
                if v["fundamental"]["sector"] == name
            )
    for symbol,x in stocks.items():
        # The export includes same-build peers. Keep the original valuation addressable.
        h = x["valuation_history"][-1]
        if symbol in cfg["stocks"]:
            h.setdefault("source_snapshot_id", x["snapshot_id"])
            x.setdefault("source_snapshot_id", x["snapshot_id"])
        h["data_snapshot_id"] = x["snapshot_id"] = digest(
            {
                k: v
                for k, v in x.items()
                if k not in ("snapshot_id", "valuation_history")
            }
        )
    runs = [
        json.loads(r[0])
        for r in db.execute(
            "select summary from pipeline_runs order by rowid desc limit 8"
        )
    ]
    if current:
        runs.insert(0, current)
    for run in runs:
        for key in ("provider_errors", "datasets_stale", "valuation_errors"):
            if key in run:
                run[key] = [
                    row
                    for row in run[key]
                    if (row if isinstance(row, str) else row[0]) in stocks
                ]
    site.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=site.parent) as tmp:
        stage = Path(tmp) / "new"
        stage.mkdir()
        for f in ["app.js", "charts.js", "columns.js", "archive.js", "style.css", "operating.js", "sort.js", "industry.js", "calibration.js"]:
            shutil.copy(ROOT / "frontend" / f, stage / f)

        calibration=dict(**inputs,sectors=sectors,official=official)
        (stage/"calibration.html").write_text(env.get_template("calibration.html").render(**calibration))
        (stage/"calibration.json").write_text(dump(calibration))
        (stage / "operating").mkdir()
        (stage / "screen.json").write_text(dump(candidates))
        (stage / "operating.json").write_text(dump(summaries))

        def render(folder, x=None):
            recent = []
            if x:
                symbol = x["company"]["symbol"]
                archive_path = db.cache.parent / "operating" / "history" / (slug(symbol) + ".json")
                if archive_path.exists():
                    operating[symbol]["filing_history"] = [
                        row for row in json.loads(archive_path.read_text())["rows"]
                        if row["asof"] <= x["generated_at"][:10]
                    ]
                (stage / "operating" / (slug(symbol) + ".json")).write_text(dump(operating[symbol]))
                announcements, filings = archive(db, symbol, x["generated_at"])
                recent = announcements[:4]
                for name, title, entries in [
                    ("announcements", "公司公告", announcements),
                    ("filings", "财务报告", filings),
                ]:
                    (folder / (name + ".html")).write_text(
                        env.get_template("archive.html").render(
                            x=x,
                            title=title,
                            entries=entries,
                            filings=name == "filings",
                            listed=cfg["providers"]["listed"].get(symbol)
                            or x["historical_valuation"].get("listed"),
                        )
                    )
                field_page(env, folder, x)

            text = env.get_template("index.html").render(
                op=operating[x["company"]["symbol"]] if x else None,
                focus=cfg["valuation_models"]["research_focus"],
                fields=FIELDS,
                positions=[dict(symbol=s,name=v["company"]["name"],score=v["op2"]["total"],market=v["market_cap"],
                    price=v["market_price"].get("price"),**{k:f[k] for k in ("sector","positions","prices","premiums","manual")},
                    series=f["series"] if x else None) for s,v in stocks.items() if not x or s==x["company"]["symbol"]
                    for f in [v["fundamental"]]],
                overview=None if x else {s: values(v, operating[s]) for s, v in stocks.items()},
                op_list=summaries,
                policy=policy,
                op_config=cfg["operating"],
                charts=monthly(
                    histories[x["company"]["symbol"]],
                    x["historical_valuation"],
                    cfg["data_quality"],
                )
                if x and x.get("historical_valuation", {}).get("windows")
                else {},
                recent=recent,
                field_names=FIELD_NAMES,
                gap=gap,
                stocks=stocks,
                watchlist=cfg["stocks"],
                annual_profits=annual_profits,
                chart_rows=chart_rows,
                bank_tables=TABLES,
                bank_labels={
                    k: label + (" %" if k.endswith("_pct") else "")
                    for group in TABLES.values()
                    for k, (label, _) in group.items()
                }
                | {"payout": "分红比例"},
                candidates=candidates,
                industries=industries,
                points=points,
                rules=cfg["screen"],
                x=x,
                waterfall=waterfall,
                tasks=TASKS,
                api=api if x and x["company"]["symbol"] in cfg["stocks"] else None,
                prefix="../../" if x else "./",
                runs=runs,
            )
            (folder / "index.html").write_text(text)

        if runs:
            (stage / "pipeline_summary.json").write_text(dump(runs[0]))
        render(stage)
        for s, x in stocks.items():
            folder = stage / "stocks" / slug(s)
            folder.mkdir(parents=True)
            (folder / "research.json").write_text(dump(x))
            url = (
                os.getenv("VRT_PUBLIC_URL", app["public_url"]).rstrip("/")
                + "/stocks/"
                + slug(s)
                + "/research.html"
            )
            (folder / "prompt.txt").write_text(prompt(x, url))
            (folder / "research.md").write_text(report(x))
            (folder / "research.html").write_text(
                env.get_template("research.html").render(x=x)
            )
            for r in db.execute(
                "select id,snapshot from valuation_results where symbol=?", (s,)
            ):
                (folder / (r["id"] + ".json")).write_text(r["snapshot"])
            render(folder, x)
        validate_site(stage, stocks)
        old = Path(tmp) / "old"
        if site.exists():
            if any(site.iterdir()) and not (site / ".vrt").exists():
                raise ValueError("unmanaged output directory")
        try:
            with db:
                for s, x in stocks.items():
                    if s not in cfg["stocks"]:
                        db.execute(
                            "insert into candidate_history values(?,?,?,?)",
                            (
                                s,
                                x["generated_at"],
                                x["snapshot_id"],
                                dump(x["valuation_history"][-1]),
                            ),
                        )
            if site.exists():
                site.rename(old)
            (stage / ".vrt").touch()
            stage.rename(site)
        except BaseException:
            if old.exists():
                old.rename(site)
            raise
