"""Annual cash flows and prior completed month ends. Independent of the model selector."""

from math import expm1, log, isfinite
from statistics import median
from itertools import combinations

from .dynamic import dcf
from .operating import number, sub
from .screen import div

WINDOWS = (1, 3, 5, 10, 20)


def med(xs):
    xs = [x for x in xs if number(x)]
    return median(xs) if xs else None


def quantiles(xs):
    a = sorted(x for x in xs if number(x) and x > 0)
    out = {}
    for p in (5, 10, 20, 25, 50, 75, 80, 90, 95):
        if a:
            i = (len(a) - 1) * p / 100
            out[str(p)] = a[int(i)] + (i - int(i)) * (
                a[min(len(a) - 1, int(i) + 1)] - a[int(i)]
            )
    return out


def month(day):
    return int(day[:4]) * 12 + int(day[5:7])


def distribution(series, day, current, troughs=()):
    out = {}
    for w in WINDOWS:
        entries = [
            (d, v)
            for d, v in sorted(series.items())
            if 0 < month(day) - month(d) <= 12 * w
        ]
        valid = [(d, v) for d, v in entries if number(v) and v > 0]
        n = len(valid)
        q = quantiles(v for d, v in valid)
        rank = (
            sum((v < current) + 0.5 * (v == current) for d, v in valid) / n
            if n and number(current) and current > 0
            else None
        )
        lows = {d: v for d, v in valid if d[:7] in troughs}
        longest = run = last = 0
        for d, v in valid:
            run = (run + 1 if last + 1 == month(d) else 1) if v <= q["20"] else 0
            longest = max(run, longest)
            last = month(d)
        out[str(w)] = dict(
            q=q,
            n=n,
            observed=len(entries),
            coverage=div(n, len(entries)),
            rank=rank,
            first=valid[0][0] if n else None,
            last=valid[-1][0] if n else None,
            lows=lows,
            bottom=med(lows.values()),
            duration=longest,
        )
    return out


def slope(series, window):
    """Theil–Sen annual log slope. Never bridge a loss with log interpolation."""
    if not series:
        return
    end = max(series)
    points = [
        (y, v) for y, v in sorted(series.items()) if y > end - window and number(v)
    ]
    if len(points) < 3 or min(v for y, v in points) <= 0:
        return
    return expm1(
        median(log(b / a) / (j - i) for (i, a), (j, b) in combinations(points, 2))
    )


def trend(series):
    series = {int(y): v for y, v in series.items() if number(v)}
    fits = {str(w): slope(series, w) for w in WINDOWS[1:]}
    errors = []
    for y, v in sorted(series.items()):
        if y - 1 not in series or series[y - 1] <= 0:
            continue
        prior = {t: k for t, k in series.items() if t < y}
        gs = {str(w): slope(prior, w) for w in WINDOWS[1:]}
        errors.append(
            (
                y,
                {
                    k: abs(series[y - 1] * (1 + g) - v) / series[y - 1]
                    for k, g in dict(gs, flat=0).items()
                    if g is not None
                },
            )
        )
    # Compare each window to the same flat forecasts, reserving the latest observation.
    gain = {"flat": 0}
    for k, v in fits.items():
        paired = [e["flat"] - e[k] for _, e in errors[:-1] if k in e]
        if v is not None and len(paired) >= 3:
            gain[k] = median(paired)
    best = max(gain, key=gain.get)
    fitted = {}
    if series and best == "flat":
        fitted = {y: series[y - 1] for y in series if y - 1 in series}
    if best != "flat":
        sample = {
            y: v for y, v in series.items() if y > max(series) - int(best) and v > 0
        }
        g = fits[best]
        level = med(v / (1 + g) ** (y - min(sample)) for y, v in sample.items())
        fitted = {y: level * (1 + g) ** (y - min(sample)) for y in sample}
    return dict(
        fitted=fitted,
        residuals={y: series[y] - v for y, v in fitted.items()},
        series=series,
        fits=fits,
        model=best,
        growth=fits.get(best, 0) if series else None,
        gains=gain,
        test=errors[-1] if errors else None,
    )


def value(g, roe, ke, phi, cap):
    if not all(map(number, (g, roe, ke, phi, cap))) or min(roe, ke) <= 0:
        return {}
    terminal = min(cap, roe * 0.8, ke * 0.8)
    if terminal <= -1:
        return {}
    initial = max(-0.8, min(g, roe))
    phi = phi if 0 < phi < 1 else 0
    years = next(
        (i for i in range(1, 21) if abs(initial - terminal) * phi**i < 0.001), 20
    )
    pe = dcf(1, roe, ke, terminal, initial, phi, years)
    if not pe or not isfinite(pe) or pe <= 0:
        return {}
    return dict(
        pe=pe,
        roe=roe,
        ke=ke,
        g=initial,
        terminal=terminal,
        phi=phi,
        decay=-log(phi) if phi else None,
        half=log(0.5) / log(phi) if phi else None,
        path=[terminal + (initial - terminal) * phi**i for i in range(years)]
        + [terminal],
    )


def scenarios(point, history, cap):
    """Reprice intact annual operating states. No market multiples enter."""
    if not point:
        return {}
    observed = []
    for year, row in history.items():
        v = value(row.get("growth"), row.get("roe"), point["ke"], point["phi"], cap)
        if v:
            observed.append([year, v["pe"]])
    q = quantiles(v for y, v in observed)
    defensive = min(point["pe"], q["25"]) if len(observed) >= 5 else None
    # Zero net expansion and 25% earnings impairment, plus 300 bp cost shock.
    stress = value(0, point["roe"] * 0.75, point["ke"] + 0.03, 0, min(0, cap))
    if stress:
        stress["pe"] *= 0.75
    return dict(states=observed, q=q, defensive=defensive, stress=stress.get("pe"))


def sectors(cfg, archive, rf, ops):
    result = {}
    for name, p in cfg["parameters"].items():
        board = cfg["boards"][name]
        b = archive["boards"][board]
        beta = b["beta"] if b["beta"] is not None and p[5] else p[3]
        normal = 0.025 + beta * cfg["erp"]
        ke = normal if rf is None else rf + beta * cfg["erp"]
        cap = min(0.025, p[6], b["normal"])
        phi = (
            b["coef"][1] ** 0.5
            if b["model"] == "hierarchy" and 0 < b["coef"][1] < 1
            else 0
        )
        proxy = not b["current"] or b["current"] <= 0
        current = b["groups"]["profit"]["roe"] if proxy else b["current"]
        base = value(b["normal"], b["roe"], normal, phi, cap)
        point = value(b["growth"], current, ke, phi, cap)
        steps = [
            base,
            value(b["growth"], b["roe"], normal, phi, cap),
            value(b["growth"], current, normal, phi, cap),
            point,
        ]
        annual = [
            r
            for op in ops.values()
            if op["industry"] == name and not op["bank"]
            for r in op["rows"]
            if r["kind"] == "TTM" and r["period"].endswith("12-31")
        ]
        us = cfg["us"][board]
        series = archive["us"].get(us, {})
        result[name] = dict(
            board=board,
            proxy=proxy,
            manual=p[1],
            assumptions=p,
            base=base,
            point=point,
            cap=cap,
            beta=beta,
            rf=rf,
            erp=cfg["erp"],
            wacc=p[5],
            roic=med(r.get("roic") for r in annual),
            correction=div(point.get("pe"), base.get("pe")),
            contributions=[
                sub(j.get("pe"), i.get("pe")) for i, j in zip(steps, steps[1:])
            ],
            sensitivity=[
                value(b["growth"], current, ke + delta, phi, cap).get("pe")
                for delta in (-0.01, 0, 0.01)
            ],
            us=us,
            usSeries=series,
            usQ=quantiles(series.values()),
            **scenarios(point, b["history"], cap),
        )
    return result


def accounts(x, op):
    annual = {
        int(r["period"][:4]): r
        for r in op["rows"]
        if r["kind"] == "TTM" and r["period"].endswith("12-31")
    }
    series = {
        k: {y: r.get(k) for y, r in annual.items()}
        for k in (
            "TOTAL_OPERATE_INCOME",
            "core",
            "core_da",
            "nopat",
            "NETCASH_OPERATE",
            "fcf",
            "fcff",
            "roic",
            "conversion",
            "nwc_ratio",
            "capex_sales",
            "leverage",
            "core_margin",
            "turnover",
        )
    }
    facts = {
        int(r["period"][:4]): r
        for r in x["financial_metrics"]
        if r["period"].endswith("12-31")
    }
    series["earnings"] = {y: r.get("recurring_earnings") for y, r in facts.items()}
    series["roe"] = {y: div(r.get("ROEJQ"), 100) for y, r in facts.items()}
    for y, r in facts.items():
        if number(r.get("TOTALOPERATEREVE")):
            series["TOTAL_OPERATE_INCOME"][y] = r["TOTALOPERATEREVE"]
    rates = {}
    for y, r in annual.items():
        rr = div(sub(r.get("CONSTRUCT_LONG_ASSET"), r.get("da")), r.get("nopat"))
        wc = div(sub(r.get("nwc"), annual.get(y - 1, {}).get("nwc")), r.get("nopat"))
        if None not in (rr, wc):
            rates[y] = rr + wc
    series["rr"] = rates
    series["da_rate"] = {
        y: div(r.get("da"), r.get("TOTAL_OPERATE_INCOME")) for y, r in annual.items()
    }
    series["fcfe"] = {
        y: r["fcf"] + r["RECEIVE_LOAN_CASH"] - r["PAY_DEBT_CASH"]
        for y, r in annual.items()
        if all(number(r.get(k)) for k in ("fcf", "RECEIVE_LOAN_CASH", "PAY_DEBT_CASH"))
    }
    dividends = {}
    for r in x.get("dividends", []):
        if number(r.get("total")) and r.get("ASSIGN_PROGRESS") == "实施分配":
            y = int(r["period"][:4])
            dividends[y] = dividends.get(y, 0) + r["total"]
    series["equity_rr"] = {
        y: 1 - ratio
        for y, r in annual.items()
        if (ratio := div(dividends.get(y), r.get("PARENT_NETPROFIT"))) is not None
    }
    for k in ("roic", "roe"):
        asset, profit = (
            ("capital", "nopat")
            if k == "roic"
            else ("TOTAL_PARENT_EQUITY", "PARENT_NETPROFIT")
        )
        inc = {}
        for y, r in annual.items():
            prior = annual.get(y - 3, {})
            change = sub(annual.get(y - 1, {}).get(asset), prior.get(asset))
            if (div(change, prior.get(asset)) or 0) > 0.05:
                inc[y] = div(
                    sub(r.get(profit), annual.get(y - 2, {}).get(profit)), change
                )
        series["incremental_" + k] = inc
    return {
        k: trend(v)
        if k
        in (
            "TOTAL_OPERATE_INCOME",
            "core",
            "core_da",
            "nopat",
            "NETCASH_OPERATE",
            "fcf",
            "fcff",
            "fcfe",
            "earnings",
        )
        else dict(series=v, median=med(v.values()))
        for k, v in series.items()
    }


def positions(records, fin, day, q, market, troughs):
    ends = {}
    for r in records:
        d = r["period"]
        if d[:7] < day[:7] and d > ends.get(d[:7], {}).get("period", ""):
            ends[d[:7]] = r
    by = {"ttm": {}, "pb": {}, "normal": {}}
    for r in ends.values():
        d = r["period"]
        pe = r.get("peTTM") if r["trading"] else None
        by["ttm"][d] = pe
        by["pb"][d] = r.get("pbMRQ") if r["trading"] else None
        known = next(
            (v for v in fin if (v.get("published") or "9999") < d and v["period"] <= d),
            {},
        )
        raw = known.get("reported_earnings_ttm")
        normalized = known.get("recurring_earnings_ttm")
        by["normal"][d] = (
            div(pe * raw, normalized)
            if number(pe) and number(raw) and pe > 0 and raw > 0
            else None
        )
    earnings = fin[0].get("recurring_earnings_ttm") if fin else None
    current = dict(ttm=q.get("pe_ttm"), pb=q.get("pb"), normal=div(market, earnings))
    return {
        k: dict(current=current[k], windows=distribution(v, day, current[k], troughs))
        for k, v in by.items()
    }


def company(x, op, sector, b, archive, records):
    q = x["market_price"]
    day = q.get("period") or x["generated_at"][:10]
    fin = [r for r in x["financial_metrics"] if (r.get("published") or "9999") <= day]
    last = fin[0] if fin else {}
    market = x["market_cap"]
    shares = q.get("shares")
    positions_by_basis = positions(records, fin, day, q, market, archive["troughs"])
    series = accounts(x, op)
    regime = (x.get("analysis") or {}).get("regime", {}).get("status")
    s = sector["point"]
    earnings = last.get("recurring_earnings_ttm")
    reported = last.get("reported_earnings_ttm")
    roe = series["roe"]["median"]
    if not roe or roe <= 0:
        roe = last.get("roe_ttm")
    # Fit shrinkage from between-year dispersion relative to the sector deviation.
    obs = [v for v in series["roe"]["series"].values() if number(v)]
    weight = 0
    if roe and obs:
        signal = (roe - b["roe"]) ** 2
        variance = sum((v - roe) ** 2 for v in obs) / len(obs) ** 2
        weight = div(signal, signal + variance) or 0
    normal = b["roe"] + weight * (roe - b["roe"]) if roe else b["roe"]
    growth = series["earnings"]["growth"]
    if regime == "STRUCTURAL_CHANGE" or growth is None:
        growth = b["growth"]
    point = value(growth, normal, s.get("ke"), s.get("phi"), sector["cap"])
    history = {}
    for y, r in series["roe"]["series"].items():
        profits = series["earnings"]["series"]
        g = sub(div(profits.get(y), profits.get(y - 1)), 1)
        if number(g) and g > -1:
            history[y] = dict(roe=r, growth=g)
    proxy = len(history) < 5
    risk = scenarios(point, b["history"] if proxy else history, sector["cap"])
    risk["proxy"] = proxy
    basis = earnings if number(earnings) and earnings > 0 else None
    fair = point.get("pe")
    if op["bank"] and point:
        book = last.get("TOTAL_PARENT_EQUITY")
        if op["industry"] == "银行":
            book = sub(book, last.get("OTHER_EQUITY_TOOL"))
        basis = book * normal if number(book) and book > 0 else basis
    amounts = {
        k: pe * basis if pe and basis else None
        for k, pe in dict(
            fair=fair, defensive=risk.get("defensive"), stress=risk.get("stress")
        ).items()
    }
    prices = {k: div(v, shares) for k, v in amounts.items()}
    premiums = {k: sub(div(market, v), 1) for k, v in amounts.items()}
    a = op["latest"]
    bridge = sub(a.get("market"), a.get("ev"))
    wacc = sector["wacc"]
    debt = a.get("debt")
    interest = a.get("FE_INTEREST_EXPENSE")
    tax = a.get("tax_rate")
    if wacc and point and number(debt) and debt >= 0 and number(market) and market > 0:
        if debt == 0:
            wacc = point["ke"]
        elif number(interest) and number(tax) and 0 <= tax < 1 and interest >= 0:
            wacc = (market * point["ke"] + interest * (1 - tax)) / (market + debt)
    roic = series["roic"]["median"]
    ev = None
    if not op["bank"] and point and roic and roic > 0 and wacc:
        ev = dcf(
            a.get("nopat"),
            roic,
            wacc,
            min(point["terminal"], roic * 0.8, wacc * 0.8),
            min(roic, point["g"]),
            point["phi"],
            len(point["path"]) - 1,
        )
    equity = ev + bridge if number(ev) and number(bridge) else None
    implied = {k: div(ev, a.get(k)) for k in ("core", "core_da", "nopat", "fcff")}
    er = series["equity_rr"]["median"]
    ie = series["incremental_roe"]["median"]
    rr = series["rr"]["median"]
    ir = series["incremental_roic"]["median"]
    return dict(
        basis=basis,
        earnings=earnings,
        reported=reported,
        positions=positions_by_basis,
        series=series,
        regime=regime,
        sector=op["industry"],
        manual=sector["manual"],
        base=sector["base"].get("pe"),
        sectorPE=s.get("pe"),
        sectorFactor=sector["correction"],
        companyFactor=div(fair, s.get("pe")),
        weight=weight,
        point=point,
        amounts=amounts,
        prices=prices,
        premiums=premiums,
        risk=risk,
        day=day,
        period=last.get("period"),
        sectorRank=b["windows"]["10"]["rank"],
        support=rr * ir if None not in (rr, ir) else None,
        equitySupport=er * ie if None not in (er, ie) else None,
        wacc=wacc,
        enterprise=ev,
        bridge=bridge,
        fcffPrice=div(equity, shares),
        implied=implied,
    )


def peers(stocks):
    for x in stocks.values():
        f = x["fundamental"]
        valid = [
            v["market_price"].get("pe_ttm")
            for v in stocks.values()
            if v["fundamental"]["sector"] == f["sector"]
        ]
        valid = [v for v in valid if number(v) and v > 0]
        pe = x["market_price"].get("pe_ttm")
        f["peers"] = len(valid)
        f["rank"] = 1 + sum(v < pe for v in valid) if number(pe) and pe > 0 else None
