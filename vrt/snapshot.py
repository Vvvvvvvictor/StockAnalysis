import json
from datetime import date, timedelta

from jsonschema import validate

from .backtest import history as validation_history
from .bank import enrich
from .filings import assess, reconcile
from .history import summarize
from .models import VERSION, evaluate, metrics
from . import operating
from .providers import PRICE, quality, report_events
from .qualification import implied, qualify
from .readiness import current
from .registry import selection
from .research import analyze
from .screen import assess as screen_company
from .store import digest, dump, now, rows, timed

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


def model_rows(models):
    result = {}
    for m, v in models.items():
        cases = v.get("cases", {})
        result[m] = dict(
            model_id=m,
            model_status=v["status"],
            confidence=v.get("readiness", {}).get("confidence"),
            grade=v.get("grade"),
            margin_of_safety=cases.get("BASE_CASE", {}).get("mos"),
            **{
                k + "_value": cases.get(k.upper() + "_CASE", {}).get("value")
                for k in ("bear", "base", "bull")
            },
        )
    return result


def repair_history(h, preferred, previous):
    # 8bbda3d compact summaries omitted preferences. Early summaries also omitted grades.
    fields = ("bear_value", "base_value", "bull_value", "margin_of_safety")
    saved = {
        m: row
        for m, row in h["models"].items()
        if row.get("grade") in (None, "C")
        and row["model_status"] == "REFERENCE_ONLY"
        and all(row.get(k) is not None for k in fields)
    }
    if not saved:
        return
    # 3.2 candidates all used forward_pe first (also first alphabetically
    # for the unassigned broker). Never consult today's company configuration.
    if h.get("compact") and "forward_pe" in saved:
        preferred = "forward_pe"
    model = (
        preferred
        if preferred in saved
        else min(saved, key=lambda m: (m == "pe_ttm", m))
    )
    h.update({k: saved[model][k] for k in fields})
    h.update(
        model=model,
        grade=saved[model].get("grade"),
        rank_eligible=False,
        valuation_status="REFERENCE_ONLY",
        repair_source=h["data_snapshot_id"],
    )
    if (
        previous
        and previous.get("model") == model
        and previous.get("base_value") is not None
    ):
        h["delta_base_value"] = h["base_value"] - previous["base_value"]


def history(db, s, at):
    # Extract only cases present in frozen snapshots, never rerun a historical model.
    result = []
    for raw, legacy, preferred, _ in db.execute(
        """
        select json_extract(snapshot,'$.valuation_history[0]') as h,
        case when json_type(snapshot,'$.valuation_history[0].models') is null
             then json_extract(snapshot,'$.valuation_models') end, json_extract(snapshot,'$.preferred_model'), at
        from valuation_results where symbol=? and at<=?
        union all select summary,null,null,at from candidate_history where symbol=? and at<=?
        order by at""",
        (s, at, s, at),
    ):
        h = json.loads(raw)
        if legacy:
            h["models"] = model_rows(json.loads(legacy))
        h.setdefault("valuation_date", h["date"][:10])
        h.setdefault("input_snapshot_id", h["data_snapshot_id"])
        h.setdefault("financial_data_version", h.get("financial_version"))
        if (
            h.get("model_version") == "3.2"
            and not h.get("model")
            and "rank_eligible" not in h
        ):
            repair_history(h, preferred, result[-1] if result else None)
        result.append(h)
    return result


def load(db, s, id=None):
    row = db.execute(
        "select snapshot from valuation_results where symbol=? and (? is null or id=?) order by at desc limit 1",
        (s, id, id),
    ).fetchone()
    if not row:
        raise ValueError("run vrt valuate for " + s)
    x = json.loads(row[0])
    check(x)
    if id is not None:
        return x
    x["valuation_history"] = history(db, s, x["generated_at"])
    h = x["valuation_history"][-1]
    if x.get("model_version") == "3.2" and "rank_eligible" not in x:
        # Derived view only. Keep the original file and its checksum addressable.
        x.update(selection(x["company"], x["valuation_models"]))
        x["valuation_scenarios"] = (
            x["valuation_models"][x["primary"]]["cases"] if x["primary"] else {}
        )
        h.update(grade=x["grade"], rank_eligible=x["rank_eligible"])
        h["source_snapshot_id"] = x["snapshot_id"]
        x["source_snapshot_id"] = x.pop("snapshot_id")
        h["data_snapshot_id"] = x["snapshot_id"] = digest(
            {k: v for k, v in x.items() if k != "valuation_history"}
        )
    return x


def create_many(db, cfg, symbols):
    # Freeze validation before this batch so ordering cannot affect confidence.
    at = now()
    validation = validation_history(db, at)
    for s in symbols:
        yield create(db, cfg, s, validation, at)


def create(db, cfg, s, validation=None, at=None):
    x = snapshot(db, cfg, s, validation, at)
    db.execute(
        "insert into valuation_results values(?,?,?,?)",
        (s, x["generated_at"], x["snapshot_id"], dump(x)),
    )
    return x["valuation_history"][0]


def reconcile_cancellation(data, event, at):
    """Reconcile an H-share cancellation with a lagging quote and restated ratio denominator."""
    if not event or "h_after" not in event:
        return
    quote = next(iter(data[PRICE]), {})
    ratios = next(iter(data["financial_ratios"]), {})
    balance = next(iter(data["balance_details"]), {})
    if (
        event["published"] <= at[:10]
        and event["period"] < event["effective"] <= quote.get("period", "") <= at[:10]
        and ratios.get("period") == balance.get("period") == event["period"]
        and balance.get("SHARE_CAPITAL")
        == event["before"]
        == event["mainland"] + event["h_before"]
        and ratios.get("TOTAL_SHARE")
        == event["after"]
        == event["mainland"] + event["h_after"]
        and event["before"] + event["delta"] == event["after"]
        and quote.get("shares") in (event["before"], event["after"])
        and len(event["prior_sha256"]) == len(event["sha256"]) == 64
        and event["prior_source"].startswith("https://")
    ):
        data[PRICE][0] = dict(
            quote,
            reported_shares=quote["shares"],
            shares=event["after"],
            share_event=event,
        )


def snapshot(db, cfg, s, validation=None, at=None):
    at = at or now()
    if s in cfg["stocks"]:
        c = cfg["stocks"][s]
    else:
        candidate = cfg["candidates"][s]
        c = {
            k: candidate[k] for k in ("name", "symbol", "industry", "valuation_models")
        }
        c["type"] = candidate["business_type"]
        if "preferred_model" in candidate:
            c["preferred_model"] = candidate["preferred_model"]
    conf = cfg["valuation_models"]
    data = {k: rows(db, s, k, at) for k in cfg["providers"]["datasets"]}
    notices = report_events(db, s, at, data["announcements"])
    q = {
        k: quality(
            db,
            s,
            k,
            at,
            cfg["data_quality"],
            data[k],
            cfg["providers"]["types"].get(s),
            cfg["providers"]["listed"].get(s, ""),
            notices,
        )
        for k in data
    }
    reconcile_cancellation(data, conf.get("share_events", {}).get(s), at)
    quote = next(iter(data[PRICE]), {})
    market_cap = quote.get("hk", {}).get("cap")
    if market_cap is None and quote.get("price") and quote.get("shares"):
        market_cap = quote["price"] * quote["shares"]
    data["broker"] = c["type"] == "broker"
    data["bank"] = c["type"] == "bank"
    fin = data["metrics"] = metrics(data)
    for f in data["quarterly_filings"]:
        r = next((a for a in fin if a["period"] == f["period"]), {})
        f["reconciliation"] = reconcile(f, r)
        if f["reconciliation"]["conflicts"] and r:
            r["source_discrepancy"] = True
    hist = (
        summarize(data["historical_valuation"], quote, cfg["data_quality"])
        if q[PRICE]["status"] == "FRESH"
        else dict(windows=[], reason="缺少有效当日收盘价")
    )
    if not hist["windows"]:
        q["historical_valuation"]["error"] = hist["reason"]
        if q["historical_valuation"]["status"] == "FRESH":
            q["historical_valuation"]["status"] = "INVALID"

    filings = assess(data, fin, q, conf, s)
    if data["bank"]:
        enrich(
            fin,
            data["quarterly_filings"] + filings,
            cfg["company_parameters"]["bank"].get(s),
        )
        q["financial_ratios"]["bank_gaps"] = {
            r["period"]: r["bank_missing"] for r in fin
        }
        if fin:
            health = q["financial_ratios"]
            health["bank_coverage"] = {
                key: dict(
                    available=sum(r["bank"][key] is not None for r in fin),
                    applicable=sum(key not in r.get("bank_na", {}) for r in fin),
                )
                for key in fin[0]["bank"]
            }
            if {"npl_amount", "npl_pct"} & set(fin[0]["bank_missing"]) and health[
                "status"
            ] == "FRESH":
                health.update(
                    status="FIELD_MISSING", error="缺少同期不良贷款余额或比率"
                )
    with timed(db.seconds, "phase3"):
        research, conf = analyze(c, data, cfg, at, db)
    research["validation"] = validation or validation_history(db, at)
    if research["validation"]["status"] == "LOW_CONFIDENCE":
        research["operations"]["confidence"] = "LOW"
    if data["bank"] and (
        not current(q["financial_ratios"])
        or not fin
        or bool({"npl_amount", "npl_pct"} & set(fin[0]["bank_missing"]))
        or q["quarterly_filings"]["status"] != "FRESH"
        or research["regime"]["status"] == "STRUCTURAL_CHANGE"
    ):
        research["bank"] = dict(reason="银行报表未通过时效或结构审核")
    for f in filings:
        if f.get("bridge"):
            f["bridge"]["wacc"] = conf["scenarios"]["BASE_CASE"]["wacc"]
            f["bridge"]["roic_spread"] = f["bridge"]["roic"] - f["bridge"]["wacc"]
    data["bank_projection"] = research["bank"]
    data["bank_payout"] = research["parameters"]["payout"]["value"]
    data["historic_pe"] = next(
        (
            v["prior_levels"]
            for v in hist["windows"]
            if v["window"] == "3Y" and v["metric"] == "peTTM"
        ),
        None,
    )
    models, grids, rev = evaluate(c, data, q, conf, at)
    latest = next(iter(fin), {})
    if (
        data["regime"]["status"] != "STRUCTURAL_CHANGE"
        and latest.get("operating_margin_ttm") is not None
        and latest.get("TOTALOPERATEREVE_ttm")
        and q["income_statements"]["status"] == "FRESH"
    ):
        p = dict(revenue=latest["TOTALOPERATEREVE_ttm"], period=latest["period"])
        xs = [-0.1, -0.05, 0, 0.05, 0.1]
        ys = [latest["operating_margin_ttm"] * v / 10 for v in range(8, 13)]
        grids["operations"] = dict(
            x="revenue_growth",
            y="margin",
            xs=xs,
            ys=ys,
            inputs=p,
            values=[[p["revenue"] * (1 + x) * y / 1e8 for x in xs] for y in ys],
        )
    if any(r.get("source_discrepancy") for r in fin[:5]):
        q["income_statements"]["discrepancy"] = "归母利润与指标表存在差异，需复核"
        for entry in models.values():
            if entry["status"] in ("NOT_APPLICABLE", "CONFIG_ERROR"):
                continue
            entry["readiness"].update(
                status="BLOCKED",
                evidence="CONFLICT",
                confidence="NONE",
                blocking_reason="近期正式报表存在冲突",
            )
            entry.update(
                status="INSUFFICIENT_DATA",
                reason="近期正式报表存在冲突",
                cases={},
            )
        grids = {}
        rev = {}
        for key in ("bank", "operations", "segment", "enterprise", "outlook"):
            research[key] = dict(reason="近期正式报表存在冲突")
    dividends = data["dividends"]
    for d in dividends:
        d["payment_status"] = (
            "EX_DATE_PASSED_UNVERIFIED"
            if d.get("EX_DIVIDEND_DATE") and d["EX_DIVIDEND_DATE"][:10] <= at[:10]
            else "NOT_VERIFIED"
        )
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
            if (
                not data["bank"]
                and r.get("fcf") is not None
                and all(a.get("total") for a in paid)
            ):
                r["fcf_coverage"] = r["fcf"] / sum(a["total"] for a in paid)
        if not data["bank"] and quote and r.get("fcf") is not None and quote["shares"]:
            r["fcf_yield"] = r["fcf"] / market_cap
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

    research["implied"] = implied(quote, conf, q, c)
    warnings = [k + " " + v["status"] for k, v in q.items() if v["status"] != "FRESH"]
    if q["income_statements"].get("discrepancy"):
        warnings.append(q["income_statements"]["discrepancy"])
    for f in filings:
        if f["reconciliation"]["conflicts"]:
            warnings.append(f["period"] + " 年报与摘要不一致，详见财报")
        if f.get("blocked"):
            warnings.append(f["blocked"])
    warnings += [
        "母公司现金等价物不等于可分配现金。投资收益收现不等于子公司上划股息，仍需单独核实。"
        if filings
        else "缺少母公司独立报表与现金传递证据。",
        "估值仅供研究，参数未经校准，未作投资建议。",
    ]
    params = dict(
        calibration={
            k: {
                field: value
                for field, value in p.items()
                if field != "estimated_at" or p["validation_status"] == "VALIDATED"
            }
            for k, p in research["parameters"].items()
        },
        source=conf["source"],
        evidence=research["evidence"],
        events=research["events"],
        internal_periods=research["outlook"].get("periods"),
        scenarios=conf["scenarios"],
        overrides=conf["overrides"].get(s, {}),
        quarterly_approval=conf.get("quarterly_approval", {}).get(s),
        fcff_approval=conf.get("fcff_filings", {}).get(s),
    )
    sources = list(
        dict.fromkeys(
            cfg["providers"]["providers"][a["provider"]]
            for a in q.values()
            if a.get("success_at")
            and a.get("provider") in cfg["providers"]["providers"]
        )
    )
    sources.extend(f["url"] for f in filings + data["quarterly_filings"])
    sources.extend(
        f["pillar"]["url"] for f in data["quarterly_filings"] if "pillar" in f
    )
    sources.append(
        "https://www.cninfo.com.cn/new/fulltextSearch?keyWord=" + s.split(":")[1]
    )
    for item in research["evidence"].values():
        if isinstance(item, dict) and item.get("url"):
            sources.append(item["url"])
    parameter_version = digest(params)
    qualify(
        models, conf.get("validation", {}).get(s, {}), parameter_version, at, research
    )
    choice = selection(c, models)
    primary = choice["primary"]
    cases = models[primary]["cases"] if primary else {}
    for m, v in models.items():
        v.update(
            model_version=VERSION,
            parameter_version=parameter_version,
            unit="CNY/share",
            sources=sources,
            input_dates=v["readiness"]["data_periods"],
        )
        if v["readiness"].get("share_event"):
            event = v["readiness"]["share_event"]
            v["sources"] = [*sources, event["source"]]
            if "prior_source" in event:
                v["sources"].append(event["prior_source"])
                if v.get("cases"):
                    v["basis"] = (
                        v.get("basis", conf["source"])
                        + " · H 股注销后总股本折算，未重估期后现金及权益"
                    )
        if v.get("cases"):
            v.setdefault("basis", conf["source"])
    x = dict(
        schema_version="1.0",
        generated_at=at,
        company=c,
        market_price=quote,
        market_cap=market_cap,
        financial_statements={
            k: data[k]
            for k in [
                "financial_ratios",
                "income_statements",
                "balance_sheets",
                "cash_flow_statements",
                "income_details",
                "cash_details",
                "balance_details",
            ]
        },
        analysis=research,
        annual_filings=filings,
        quarterly_filings=data["quarterly_filings"],
        historical_valuation=hist,
        latest_quarter=latest,
        quality_screen=screen_company(
            fin, cfg["candidates"].get(s, c), cfg["screen"], q
        ),
        financial_metrics=fin,
        dividends=dividends,
        industry_data=data["industry_metrics"],
        macro_data=data["macro_data"],
        earnings_forecasts=data["earnings_forecasts"],
        announcements=data["announcements"],
        forecast_candidates=rows(db, s, "forecast_candidates", at),
        valuation_models=models,
        valuation_parameters=params,
        valuation_scenarios=cases,
        reverse_valuation=rev,
        sensitivity_analysis=grids,
        data_quality=q,
        sources=sources,
        warnings=warnings,
        **choice,
        model_version=VERSION,
    )
    # Quarter-end market capitalisation for operating history only.
    x["operating_prices"] = {}
    for report in data["financial_ratios"]:
        end=report["period"]
        shares=report.get("TOTAL_SHARE")
        if not shares or shares<=0:continue
        close=next((v for v in data["historical_valuation"] if v["period"]<=end and v["period"][:7]==end[:7] and v.get("trading") and v.get("close")),None)
        if close:x["operating_prices"][end]={"date":close["period"],"cap":close["close"]*shares}
    op_config = dict(cfg["operating"], filing_dir=db.cache.parent / "operating")
    periods = operating.banking(x) if operating.financial(c) else operating.history(x, op_config)[0]
    x["operating"] = next(iter(periods), {})
    id = x["snapshot_id"] = digest(x)
    h = dict(
        date=at,
        symbol=s,
        market_price=quote.get("price"),
        price_date=quote.get("period"),
        model=primary,
        preferred_model=choice["preferred_model"],
        fallback_reason=choice["fallback_reason"],
        grade=choice["grade"],
        rank_eligible=choice["rank_eligible"],
        model_version=VERSION,
        parameter_version=parameter_version,
        data_snapshot_id=id,
        valuation_status="VALIDATED"
        if choice["rank_eligible"]
        else "REFERENCE_ONLY"
        if cases
        else "INSUFFICIENT_DATA",
        margin_of_safety=cases.get("BASE_CASE", {}).get("mos"),
        kind="observed",
        financial_version=digest(x["financial_statements"]),
        forecast_version=digest(x["earnings_forecasts"]),
    )
    for k in ["bear", "base", "bull"]:
        h[k + "_value"] = cases.get(k.upper() + "_CASE", {}).get("value")
    h.update(
        models=model_rows(models),
        valuation_date=at[:10],
        input_snapshot_id=id,
        financial_data_version=h["financial_version"],
    )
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
    if old and not old[-1].get("compact"):
        previous = json.loads(
            db.execute(
                "select snapshot from valuation_results where id=?",
                (old[-1]["data_snapshot_id"],),
            ).fetchone()[0]
        )
        old_fin = next(iter(previous["financial_metrics"]), {})
        if old_fin.get("period") != latest.get("period"):
            h["changes"].append("new_filing")
        elif any(
            old_fin.get(k) != latest.get(k)
            for k in [
                "PARENTNETPROFIT",
                "TOTALOPERATEREVE",
                "TOTAL_SHARE",
                "NETCASH_OPERATE",
            ]
        ):
            h["changes"].append("statement_revision")
        if any(
            previous["valuation_parameters"].get(k) != params.get(k)
            for k in ["scenarios", "overrides", "fcff_approval"]
        ):
            h["changes"].append("assumptions")
        before = (
            previous["valuation_models"]
            .get(old[-1]["model"], {})
            .get("cases", {})
            .get("BASE_CASE", {})
            .get("inputs", {})
        )
        after = cases.get("BASE_CASE", {}).get("inputs", {})
        if before and after and old[-1]["model"] == primary:
            for field, category in [
                ("ke", "discount_rate"),
                ("wacc", "discount_rate"),
                ("pe", "multiple"),
                ("g", "terminal_growth"),
                ("growth", "growth"),
            ]:
                if (
                    before.get(field) != after.get(field)
                    and category not in h["changes"]
                ):
                    h["changes"].append(category)
        if [r["revision"] for r in previous.get("annual_filings", [])] != [
            r["revision"] for r in filings
        ]:
            h["changes"].append("annual_filing")
        if previous["industry_data"] != x["industry_data"]:
            h["changes"].append("industry")
        if previous["macro_data"] != x["macro_data"]:
            h["changes"].append("macro")
        if previous["dividends"] != x["dividends"]:
            h["changes"].append("dividend")
    for key in ["market_price", "base_value"]:
        if (
            old
            and (key == "market_price" or old[-1]["model"] == primary)
            and old[-1][key] is not None
            and h[key] is not None
        ):
            h["delta_" + key] = h[key] - old[-1][key]
    if s not in cfg["stocks"]:
        h["compact"] = True
    x["valuation_history"] = [h]
    check(x)
    return x
