import json
from datetime import date, timedelta

from jsonschema import validate

from .models import VERSION, evaluate, metrics
from .providers import PRICE, quality
from .store import digest, dump, now, rows

OBJECTS = "company market_price financial_statements valuation_models valuation_parameters valuation_scenarios reverse_valuation sensitivity_analysis data_quality".split()
ARRAYS = "financial_metrics dividends industry_data macro_data earnings_forecasts valuation_history announcements sources warnings".split()
SCHEMA = {
    "type": "object",
    "required": OBJECTS + ARRAYS + ["schema_version", "snapshot_id", "generated_at"],
    "properties": {
        **{k: {"type": "object"} for k in OBJECTS},
        **{k: {"type": "array"} for k in ARRAYS},
        "schema_version": {"const": "1.0"},
        "company": {
            "type": "object",
            "required": ["symbol", "name", "industry", "type"],
        },
        "snapshot_id": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
    },
}


def check(x):
    validate(x, SCHEMA)
    dump(x)
    if (
        digest(
            {
                k: v
                for k, v in x.items()
                if k not in ("snapshot_id", "valuation_history")
            }
        )
        != x["snapshot_id"]
    ):
        raise ValueError("snapshot checksum")
    if (
        not x["valuation_history"]
        or x["valuation_history"][-1]["data_snapshot_id"] != x["snapshot_id"]
    ):
        raise ValueError("history mismatch")


def history(db, s, at):
    return [
        json.loads(r[0])
        for r in db.execute(
            "select json_extract(snapshot,'$.valuation_history[0]') from valuation_results where symbol=? and at<=? order by at",
            (s, at),
        )
    ]


def load(db, s, id=None):
    row = db.execute(
        "select snapshot from valuation_results where symbol=? and (? is null or id=?) order by at desc limit 1",
        (s, id, id),
    ).fetchone()
    if not row:
        raise ValueError("run vrt valuate for " + s)
    x = json.loads(row[0])
    check(x)
    x["valuation_history"] = history(db, s, x["generated_at"])
    return x


def create(db, cfg, s):
    at = now()
    c = cfg["stocks"][s]
    conf = cfg["valuation_models"]
    data = {k: rows(db, s, k, at) for k in cfg["providers"]["datasets"]}
    q = {k: quality(db, s, k, at, cfg["data_quality"]) for k in data}
    quote = next(iter(data[PRICE]), {})
    models, grids, rev = evaluate(c, data, q, conf, at)
    fin = metrics(data)
    dividends = data["dividends"]
    for d in dividends:
        if d["PRETAX_BONUS_RMB"] is not None:
            d["dps"] = d["PRETAX_BONUS_RMB"] / 10
            if d["TOTAL_SHARES"]:
                d["total"] = d["dps"] * d["TOTAL_SHARES"]
    for r in fin:
        if not r["period"].endswith("12-31"):
            continue
        paid = [
            a
            for a in dividends
            if a["period"][:4] == r["period"][:4]
            and a.get("dps")
            and a["EX_DIVIDEND_DATE"]
            and a["EX_DIVIDEND_DATE"][:10] <= at[:10]
        ]
        if paid:
            r["dps"] = sum(a["dps"] for a in paid)
            if r.get("EPSJB") and r["EPSJB"] > 0:
                r["payout"] = r["dps"] / r["EPSJB"]
            if r.get("fcf") is not None and all(a.get("total") for a in paid):
                r["fcf_coverage"] = r["fcf"] / sum(a["total"] for a in paid)
        if quote and r.get("fcf") != None and quote["shares"]:
            r["fcf_yield"] = r["fcf"] / (quote["shares"] * quote["price"])
    if quote:
        start = (date.fromisoformat(quote["period"]) - timedelta(days=365)).isoformat()
        trailing = [
            d["dps"]
            for d in dividends
            if d.get("dps")
            and d["EX_DIVIDEND_DATE"]
            and start < d["EX_DIVIDEND_DATE"][:10] <= quote["period"]
        ]
        if trailing:
            quote["yield"] = sum(trailing) / quote["price"]
        if quote.get("pb") is not None:
            pb = [r["pb"] for r in data[PRICE] if r.get("pb") is not None]
            if len(pb) > 1:
                quote["pb_percentile"] = sum(v <= quote["pb"] for v in pb) / len(pb)
    available = [m for m, v in models.items() if v["status"] == "REFERENCE_ONLY"]
    primary = available[0] if available else None
    cases = models[primary]["cases"] if primary else {}
    warnings = [k + " " + v["status"] for k, v in q.items() if v["status"] != "FRESH"]
    warnings += [
        "缺少母公司可支配现金、子公司上划和独立报表。合并现金不能证明分红能力。",
        "估值仅供研究，参数未经校准，未作投资建议。",
    ]
    params = dict(
        source=conf["source"],
        scenarios=conf["scenarios"],
        overrides=conf["overrides"].get(s, {}),
    )
    sources = list(
        dict.fromkeys(
            cfg["providers"]["providers"][a["provider"]]
            for a in q.values()
            if a.get("success_at") and a.get("provider")
        )
    )
    sources.append(
        "https://www.cninfo.com.cn/new/fulltextSearch?keyWord=" + s.split(":")[1]
    )
    x = dict(
        schema_version="1.0",
        generated_at=at,
        company=c,
        market_price=quote,
        financial_statements={
            k: data[k]
            for k in [
                "financial_ratios",
                "income_statements",
                "balance_sheets",
                "cash_flow_statements",
            ]
        },
        financial_metrics=fin,
        dividends=dividends,
        industry_data=data["industry_metrics"],
        macro_data=data["macro_data"],
        earnings_forecasts=data["earnings_forecasts"],
        announcements=data["announcements"],
        valuation_models=models,
        valuation_parameters=params,
        valuation_scenarios=cases,
        reverse_valuation=rev,
        sensitivity_analysis=grids,
        data_quality=q,
        sources=sources,
        warnings=warnings,
        primary=primary,
        model_version=VERSION,
    )
    id = x["snapshot_id"] = digest(x)
    h = dict(
        date=at,
        symbol=s,
        market_price=quote.get("price"),
        price_date=quote.get("period"),
        model=primary,
        model_version=VERSION,
        parameter_version=digest(params),
        data_snapshot_id=id,
        valuation_status="REFERENCE_ONLY" if cases else "INSUFFICIENT_DATA",
        margin_of_safety=cases.get("BASE_CASE", {}).get("mos"),
        kind="observed",
        financial_version=digest(x["financial_statements"]),
        forecast_version=digest(x["earnings_forecasts"]),
    )
    for k in ["bear", "base", "bull"]:
        h[k + "_value"] = cases.get(k.upper() + "_CASE", {}).get("value")
    old = history(db, s, at)
    h["changes"] = [
        k
        for k in (
            "market_price",
            "model",
            "model_version",
            "parameter_version",
            "financial_version",
            "forecast_version",
        )
        if old and old[-1][k] != h[k]
    ]
    for key in ["market_price", "base_value"]:
        if old and old[-1][key] != None and h[key] != None:
            h["delta_" + key] = h[key] - old[-1][key]
    x["valuation_history"] = [h]
    check(x)
    db.execute("insert into valuation_results values(?,?,?,?)", (s, at, id, dump(x)))
    return h
