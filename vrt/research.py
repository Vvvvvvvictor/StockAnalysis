from .attribution import attribution
from .bank import compare
from .calibration import calibrate
from .forecast import forecast, segment
from .normalization import events, normalize
from .outlook import cash, classify, project
from .projects import enterprise
from .regime import detect


def exit_bridge(data):
    f = next(iter(data["annual_filings"]), {})
    q = next(iter(data["quarterly_filings"]), {})
    c = f.get("consolidated", {})
    t = q.get("consolidated", {})
    if "shuhe_impairment" not in c or "shuhe_received" not in t:
        return {}
    if any(r["reconciliation"]["conflicts"] for r in [f, q]):
        return dict(reason="报表冲突")
    return dict(
        period=q["period"],
        asset=0,
        future_income=0,
        cash_received=t["shuhe_received"],
        receivable=t["shuhe_receivable"],
        rounding=c["shuhe_carrying_value"]
        - t["shuhe_received"]
        - t["shuhe_receivable"],
        ytd_lease_adjusted_cfo=t["cfo"] - t["lease_payments"]
        if "lease_payments" in t
        else None,
        lease_adjusted_cfo=c["cfo"] - c["lease_principal_and_interest"],
        lease_adjusted_fcf=c["cfo"] - c["lease_principal_and_interest"] - c["capex"],
        zero_tax_sensitivity=c["deducted"] - c["shuhe_impairment"] - c["shuhe_income"],
    )


def analyze(c, data, cfg, at, db=None):
    symbol = c["symbol"]
    fin = data["metrics"]
    entries = list(
        events(symbol, cfg["reviewed_adjustments"], cfg["normalization_rules"], at[:10])
    )
    for e in entries:
        if e["review_status"] == "APPROVED" and not any(
            f["url"] == e["source_url"]
            and f["sha256"] == e["document_hash"]
            and not f["reconciliation"]["conflicts"]
            for f in data["annual_filings"] + data["quarterly_filings"]
        ):
            raise ValueError("approved event without matched filing")
    normalize(fin, entries)
    data["pending_investment"] = any(
        e["review_status"] in ("DETECTED", "PENDING_REVIEW") for e in entries
    )
    regime = data["regime"] = detect(fin)
    facts = cfg["valuation_models"].get("evidence", {}).get(symbol, {})
    if (
        not fin
        or facts.get("period") != fin[0]["period"]
        or max(facts.get("published", ""), facts.get("updated_at", "")) > at[:10]
    ):
        facts = {}
    if facts:
        for i, period in enumerate(("q3", "h1")):
            r = fin[i] if i < len(fin) else {}
            if any(
                r.get(k) is None or abs(r[k] - value) > 0.011
                for k, (_, value) in facts[period]["verified"].items()
            ):
                fin[0]["source_discrepancy"] = True
    quality = cash(fin, c["type"]) if fin else {}
    signal = {}
    outlook = dict(reason="无适用经营样本", cases={})
    if fin and not data["bank"] and not data.get("broker"):
        last = fin[0]["period"]
        active = [
            e
            for e in entries
            if str(int(last[:4]) - 1) + last[4:] < e["report_period"] <= last
            and e["review_status"] != "REJECTED"
        ]
        signal = classify(fin, regime, active, facts.get("scope_change"))
        outlook = project(fin, signal, active)
    data.update(outlook=outlook, signal=signal)
    params, config = calibrate(c, data, cfg, at)
    company = cfg["company_parameters"]
    recovery = company["recovery"].get(symbol)
    if db is None:
        operations = forecast(data, config, recovery)
    else:
        from .store import cached

        inputs = [fin, data["bank"], regime, data["annual_filings"], config, recovery]
        operations = cached(
            db,
            "forecast-" + symbol.replace(":", "-"),
            inputs,
            lambda: forecast(data, config, recovery),
        )
    if (
        regime["status"] != "STRUCTURAL_CHANGE"
        and operations.get("confidence") == "UNVERIFIED"
    ):
        profits = {
            name: years[0]["profit"] for name, years in operations["cases"].items()
        }
        if (
            profits["BEAR_CASE"] < profits["BASE_CASE"] < profits["BULL_CASE"]
            and profits["BASE_CASE"] > 0
        ):
            data["profit_factors"] = {
                name: v / profits["BASE_CASE"] for name, v in profits.items()
            }
    bank = compare(data, params, config, company["bank"].get(symbol))
    for r in fin:
        rev = r.get("TOTALOPERATEREVE_quarter")
        if rev:
            for k in (
                "SALE_EXPENSE",
                "MANAGE_EXPENSE",
                "RESEARCH_EXPENSE",
                "OPERATE_COST",
            ):
                if r.get(k + "_quarter") is not None:
                    r[k + "_rate"] = r[k + "_quarter"] / rev
    result = dict(
        symbol=symbol,
        regime=regime,
        events=entries,
        signal=signal,
        outlook=outlook,
        cash=quality,
        evidence=facts,
        attribution=attribution(fin, data["bank"]),
        parameters=params,
        operations=operations,
        bank=bank,
        enterprise=enterprise(operations, outlook, facts, config, fin),
        segment=segment(data, operations),
        exit=exit_bridge(data),
    )
    return result, config
