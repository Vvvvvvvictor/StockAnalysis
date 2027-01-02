"""Offline estimation & full diagnostics. All dates are Shanghai dates.
Never append a forward label to features. Never overwrite manual valuation anchors."""

import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from statistics import median
from hashlib import sha256
from vrt.fundamentals import distribution, trend
from vrt.store import ROOT


def read(path):
    with gzip.open(path) as f:
        return json.load(f)


def clean_float(v):
    if v is None:
        return None
    f = float(v)
    return f if np.isfinite(f) else None


def clean_obj(obj):
    if isinstance(obj, dict):
        return {str(k): clean_obj(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean_obj(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        return clean_float(obj)
    if isinstance(obj, (np.integer, int)):
        return int(obj)
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if obj is None or isinstance(obj, str):
        return obj
    if pd.isna(obj):
        return None
    return obj


def panel(root):
    def frame(pattern):
        return pd.concat(
            [pd.DataFrame(read(p)) for p in sorted(root.glob(pattern))],
            ignore_index=True,
        )

    m = frame("datacenter-web-*.json.gz").rename(
        columns={
            "PE_TTM": "pe",
            "PB_MRQ": "pb",
            "PS_TTM": "ps",
            "BOARD_NAME": "board",
            "CLOSE_PRICE": "price",
            "TOTAL_SHARES": "shares",
        }
    )
    m["day"] = m.TRADE_DATE.str[:10]
    m["month"] = m.day.str[:4].astype(int) * 12 + m.day.str[5:7].astype(int)
    m = m.sort_values("day").drop_duplicates(["SECUCODE", "month"], keep="last")
    q = frame("datacenter-2*.json.gz")
    q = q.dropna(subset=["NOTICE_DATE", "UPDATE_DATE"]).copy()
    q["known"] = q[["NOTICE_DATE", "UPDATE_DATE"]].max(axis=1).str[:10]
    q["period"] = q.REPORTDATE.str[:10]
    q = q[q.period <= q.known].sort_values(["known", "period"])
    q["roe"] = q.WEIGHTAVG_ROE * 0.12 / q.period.str[5:7].astype(int)
    q["growth"] = q.YSTZ / 100
    q["gross"] = q.XSMLL / 100
    q["margin"] = q.PARENT_NETPROFIT / q.TOTAL_OPERATE_INCOME.where(
        q.TOTAL_OPERATE_INCOME > 0
    )
    q["cash"] = q.MGJYXJJE / q.BASIC_EPS.where(q.BASIC_EPS > 0)
    # A delayed revision to an older period cannot replace a newer published period.
    q = q[
        q.period.eq(
            q.period.astype("datetime64[ns]")
            .groupby(q.SECUCODE)
            .cummax()
            .dt.strftime("%Y-%m-%d")
        )
    ].copy()
    q["volatility"] = q.groupby("SECUCODE").margin.transform(
        lambda s: s.rolling(8, min_periods=4).std()
    )
    m["stamp"] = pd.to_datetime(m.day)
    q["stamp"] = pd.to_datetime(q.known)
    x = pd.merge_asof(
        m,
        q,
        on="stamp",
        by="SECUCODE",
        allow_exact_matches=False,
        tolerance=pd.Timedelta(days=215),
    )
    assert (x.known.dropna() < x.loc[x.known.notna(), "day"]).all()
    x["historical"] = (
        x.pe.where(x.pe > 0)
        .groupby(x.SECUCODE)
        .transform(lambda s: s.shift().rolling(36, min_periods=24).median())
    )
    return x


def solve(x, y, method, sample_weight=None, penalty=5.0, huber_k=0.35, trace=None):
    # Penalize slopes only. IRLS fits Huber and smoothed pinball loss.
    base_w = (
        np.ones(len(x), dtype=float)
        if sample_weight is None
        else np.asarray(sample_weight, dtype=float)
    )
    w = base_w.copy()
    pen = np.diag([0.0] + [penalty] * (x.shape[1] - 1))
    iters = 1 if method == "ridge" else 35
    for step in range(iters):
        a = x.T * w
        try:
            beta = np.linalg.solve(a @ x + pen, a @ y)
        except np.linalg.LinAlgError:
            beta = np.linalg.lstsq(a @ x + pen, a @ y, rcond=None)[0]
        err = y - x @ beta
        if trace is not None:
            if method == "huber":
                ae = np.abs(err)
                loss = np.where(
                    ae <= huber_k, 0.5 * ae**2, huber_k * (ae - 0.5 * huber_k)
                )
                obj = float(
                    np.sum(base_w * loss) + 0.5 * penalty * np.sum(beta[1:] ** 2)
                )
            else:
                obj = float(np.sum(base_w * err**2))
            trace.append(obj)
        if method == "huber":
            w = base_w * np.minimum(1.0, huber_k / np.maximum(np.abs(err), 1e-6))
        elif method.startswith("q"):
            tau = int(method[1:]) / 100.0
            w = (
                base_w
                * np.where(err >= 0, tau, 1.0 - tau)
                / np.maximum(np.abs(err), 0.001)
            )
    return beta


def archives(root):
    import xlrd

    us = {}
    for path in sorted((root / "us").glob("pedata??.xls")):
        workbook = xlrd.open_workbook(path)
        for sheet in workbook.sheets():
            for i in range(min(sheet.nrows, 12)):
                header = sheet.row_values(i)
                col = next(
                    (
                        j
                        for j, k in enumerate(header)
                        if str(k).strip() in ("Trailing PE", "Price/Trailing EPS")
                    ),
                    None,
                )
                if col is None:
                    continue
                for j in range(i + 1, sheet.nrows):
                    v = sheet.cell(j, col)
                    if v.ctype == xlrd.XL_CELL_NUMBER and v.value > 0:
                        us.setdefault(str(sheet.cell_value(j, 0)).strip(), {})[
                            2000 + int(path.stem[-2:])
                        ] = v.value
                break
    return us


def annual(root):
    a = pd.concat(
        [
            pd.DataFrame(read(p))
            for p in sorted(root.glob("datacenter-????-12-31.json.gz"))
        ],
        ignore_index=True,
    )
    a = a.dropna(subset=["NOTICE_DATE", "UPDATE_DATE"]).copy()
    a["known"] = a[["NOTICE_DATE", "UPDATE_DATE"]].max(axis=1).str[:10]
    a["year"] = a.REPORTDATE.str[:4].astype(int)
    a["roe"] = a.WEIGHTAVG_ROE / 100
    a["growth"] = a.YSTZ / 100
    a["margin"] = a.PARENT_NETPROFIT / a.TOTAL_OPERATE_INCOME.where(
        a.TOTAL_OPERATE_INCOME > 0
    )
    a["cash"] = a.MGJYXJJE / a.BASIC_EPS.where(a.BASIC_EPS > 0)
    # Annual June cut. Late restatements are not treated as first filings.
    return a[a.known > a.REPORTDATE.str[:10]]


def forecast(a):
    # A year is a single block. Each target comes from a new filing.
    b = a.sort_values("year")
    m = b.groupby("year")[
        [
            "growth",
            "margin",
            "cash",
            "roe",
            "TOTAL_OPERATE_INCOME",
            "PARENT_NETPROFIT",
            "MGJYXJJE",
        ]
    ].median()
    x = b[["SECUCODE", "year", "growth", "margin", "roe", "known"]].dropna().copy()
    x["sector"] = x.year.map(m.growth)
    y = (
        b[["SECUCODE", "year", "growth", "known", "NOTICE_DATE"]]
        .dropna()
        .rename(columns={"growth": "next", "known": "label_date"})
    )
    y["year"] -= 2
    z = x.merge(y, on=["SECUCODE", "year"])

    def fit(t):
        X = np.column_stack(
            [np.ones(len(t)), t.growth - t.sector, t.sector, t.margin, t.roe]
        )
        return solve(X, t.next.to_numpy(), "huber", huber_k=0.1)

    errors = {}
    for year in sorted(z.year.unique()):
        cut = f"{year + 2}-07-01"
        train = z[(z.year < year) & (z.known < cut) & (z.label_date < cut)].copy()
        train["sector"] = train.groupby("year").growth.transform("median")
        if train.year.nunique() < 3:
            continue
        test = z[
            (z.year == year)
            & (z.known < cut)
            & (z.NOTICE_DATE >= cut)
            & (z.year + 2 <= b.year.max())
        ].copy()
        if len(test) < 5:
            continue
        test["sector"] = x.loc[(x.year == year) & (x.known < cut), "growth"].median()
        p = fit(train)
        pred = (
            p[0]
            + p[1] * (test.growth - test.sector)
            + p[2] * test.sector
            + p[3] * test.margin
            + p[4] * test.roe
        )
        candidates = {
            "flat": 0,
            "last": test.growth,
            "mean": train.next.median(),
            "hierarchy": pred,
        }
        errors[year + 2] = {
            k: float((test.next - v).abs().median()) for k, v in candidates.items()
        }
    validation = list(errors.values())[:-1]
    model = (
        min(validation[0], key=lambda k: median([e[k] for e in validation]))
        if len(validation) >= 3
        else "mean"
    )
    coefs = fit(z) if len(z) else np.zeros(5)
    last = m.iloc[-1]
    g = {
        "flat": 0,
        "last": last.growth,
        "mean": m.growth.median(),
        "hierarchy": coefs[0]
        + coefs[2] * last.growth
        + coefs[3] * last.margin
        + coefs[4] * last.roe,
    }[model]
    # Company-block interval on typical firm ROE, independent of current prices.
    firms = b.groupby("SECUCODE").roe.median().dropna().to_numpy()
    draws = np.random.default_rng(43).choice(firms, size=(500, len(firms)))
    ci = np.quantile(np.median(draws, axis=1), [0.025, 0.975]).tolist()
    prof = b[b.PARENT_NETPROFIT > 0]
    groups = {
        "all": b,
        "profit": prof,
        "top": prof[prof.roe >= prof.groupby("year").roe.transform("quantile", q=0.75)],
        "leader": b[
            b.TOTAL_OPERATE_INCOME
            == b.groupby("year").TOTAL_OPERATE_INCOME.transform("max")
        ],
    }
    stable = prof.sort_values(["SECUCODE", "year"])
    groups["stable"] = stable[
        stable.year - stable.groupby("SECUCODE").year.shift(2) == 2
    ]
    return dict(
        roeCI=ci,
        history=m.to_dict("index"),
        n=len(b),
        firms=b.SECUCODE.nunique(),
        model=model,
        errors=errors,
        coef=coefs.tolist(),
        growth=g,
        groups={
            k: dict(
                n=len(v), **v[["roe", "margin", "growth", "cash"]].median().to_dict()
            )
            for k, v in groups.items()
        },
        trends={
            k: trend(m[k].to_dict())
            for k in ("TOTAL_OPERATE_INCOME", "PARENT_NETPROFIT", "MGJYXJJE")
        },
        roe=m.roe.median(),
        cash=m.cash.median(),
        normal=m.growth.median(),
        current=last.roe,
    )


def market(x):
    x = x.sort_values(["SECUCODE", "month"]).copy()
    prev = x.groupby("SECUCODE")[["month", "price", "shares"]].shift()
    x["ret"] = (x.price / prev.price - 1).where(
        (x.month - prev.month == 1) & (x.shares == prev.shares)
    )
    market = x.groupby("day").ret.median()
    x["benchmark"] = x.day.map(market)
    pe = x.pe.where(x.pe > 0).groupby(x.day).median()
    index = (1 + market.dropna()).cumprod()
    dd = index / index.cummax() - 1
    bear = (dd < -0.2) & (pe < pe.expanding(12).median())
    troughs = [v.idxmin()[:7] for _, v in dd[bear].groupby((~bear).cumsum())]
    return x, troughs


def main(root, out):
    cfg = yaml.safe_load((ROOT / "config/industry_valuation.yaml").read_text())
    paths = sorted([*root.glob("datacenter*.json.gz"), *(root / "us").glob("*.xls")])
    meta = {
        p.name: sha256(p.read_bytes()).hexdigest()
        for p in paths
        + [
            Path(__file__),
            ROOT / "vrt/fundamentals.py",
            ROOT / "config/industry_valuation.yaml",
        ]
    }
    if out.exists() and json.loads(out.read_text()).get("inputs") == meta:
        return
    us = archives(root)
    a = annual(root)
    x, troughs = market(panel(root))
    day = x.day.max()
    a = a[a.known <= day]
    boards = {}
    for board in sorted(set(cfg["boards"].values())):
        t = x[x.board == board]
        pe = t.pe.where(t.pe > 0).groupby(t.day).median()
        r = t.groupby("day")[["ret", "benchmark"]].median().dropna()
        beta = r.ret.cov(r.benchmark) / r.benchmark.var() if len(r) >= 24 else None
        b = a[a.BOARD_NAME == board]
        if b.empty:
            continue
        boards[board] = dict(
            **forecast(b),
            beta=beta,
            months=len(pe),
            pe=pe.to_dict(),
            windows=distribution(pe.to_dict(), day, pe.iloc[-1], troughs),
        )
    data = dict(
        version="F1",
        asof=day,
        annual=len(a),
        months=x.day.nunique(),
        troughs=troughs,
        boards=boards,
        us=us,
        inputs=meta,
    )
    out.write_text(
        json.dumps(
            clean_obj(data), ensure_ascii=False, allow_nan=False, separators=(",", ":")
        )
    )
    print(len(a), len(boards), len(us), troughs)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
