"""Offline estimation. All dates are Shanghai dates. Never append a forward label to features."""

import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from vrt.store import ROOT

FEATURES = ["roe", "growth"]
METRICS = ["pe", "pb", "ps", "roe", "growth", "margin", "gross", "cash", "volatility"]
BOUNDS = {"roe": (-0.5, 0.5), "growth": (-1, 1)}
METHODS = ("ridge", "huber", "q10", "q50", "q90")


def read(path):
    with gzip.open(path) as f:
        return json.load(f)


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


def solve(x, y, method):
    # Penalize slopes only. IRLS fits Huber and smoothed pinball loss.
    w = np.ones(len(x))
    for _ in range(1 if method == "ridge" else 35):
        a = x.T * w
        beta = np.linalg.solve(a @ x + np.diag([0] + [5] * (x.shape[1] - 1)), a @ y)
        err = y - x @ beta
        if method == "huber":
            w = np.minimum(1, 0.35 / np.maximum(abs(err), 1e-6))
        elif method.startswith("q"):
            tau = int(method[1:]) / 100
            w = np.where(err >= 0, tau, 1 - tau) / np.maximum(abs(err), 0.001)
    return beta


def design(frame):
    return np.column_stack(
        [np.ones(len(frame))] + [frame[k].clip(*BOUNDS[k]) for k in FEATURES]
    )


def valid(frame):
    return frame[frame.pe.between(1, 300)].dropna(subset=FEATURES)


def model(frame, parent):
    n = frame.SECUCODE.nunique()
    w = n / (n + 20)
    x = design(frame)
    y = np.log(frame.pe.to_numpy())
    params = {k: w * solve(x, y, k) + (1 - w) * parent[k] for k in METHODS}
    params["median"] = np.median(y)
    return params


def predict(frame, params):
    x = design(frame)
    return {
        k: np.exp(np.clip(v if k == "median" else x @ v, 0, np.log(300)))
        for k, v in params.items()
    }


def trends(frame):
    series = frame.groupby("month").growth.median().dropna()
    normal = series.median()
    end = frame.month.max()
    return {
        str(n): series.loc[end - n + 1 : end].mean() - normal for n in (1, 3, 6, 12)
    }


def stats(frame):
    out = {}
    for years in (3, 5, 10):
        f = frame[frame.month > frame.month.max() - 12 * years]
        out[years] = {}
        for k in METRICS:
            a = f[k].dropna()
            if k in ("pe", "pb", "ps"):
                a = a[a > 0]
            if len(a):
                out[years][k] = [len(a), *a.quantile([0.1, 0.5, 0.9])]
    return out


def persistence(frame):
    # Same fiscal period a year later. Both endpoints must already be in training.
    f = frame.sort_values("day").copy()
    f["sector"] = f.groupby("day").growth.transform("median")
    f = f.drop_duplicates(["SECUCODE", "period"]).copy()
    f["year"] = f.period.str[:4].astype(int)
    f["quarter"] = f.period.str[5:]
    future = f.copy()
    future["year"] -= 1
    pairs = f.merge(future, on=["SECUCODE", "year", "quarter"], suffixes=("", "_next"))
    pairs = pairs[pairs.day < pairs.day_next]
    result = {}
    for key in ("growth", "margin", "cash"):
        z = pairs.dropna(subset=[key + "_next", key])
        if len(z) < 30:
            continue
        inputs = np.column_stack(
            [np.ones(len(z)), z[key].clip(-2, 2), z.sector.clip(-1, 1)]
        )
        beta = solve(inputs, z[key + "_next"].clip(-2, 2).to_numpy(), "huber")
        result[key] = {"n": len(z), "beta": beta.tolist()}
    return result


def evaluation(x, cfg):
    # Every fifth security and every research company stay out of all fits.
    code = x.SECUCODE.str[:6]
    held = code.isin(cfg["companies"]) | (code.str[-1].isin(["0", "5"]))
    train = valid(x[~held])
    test = valid(x[held])
    current = {}
    back = []
    end = x.month.max()
    for cut in [*range(end - 83, end, 12), end + 1]:
        past = train[train.month.between(cut - 60, cut - 1)]
        if past.month.nunique() < 24:
            continue
        market = past[~past.board.isin(["银行Ⅱ", "证券Ⅱ"])]
        parent = {
            k: solve(design(market), np.log(market.pe.to_numpy()), k) for k in METHODS
        }
        for board in sorted(set(cfg["boards"].values())):
            f = past[past.board == board]
            if len(f) < 15:
                continue
            p = model(
                f,
                parent
                if board not in ("银行Ⅱ", "证券Ⅱ")
                else {k: solve(design(f), np.log(f.pe.to_numpy()), k) for k in METHODS},
            )
            if cut > end:
                all_years = train[train.board == board]
                companies = f.groupby("SECUCODE").pe.median()
                rng = np.random.default_rng(85)
                ci = np.quantile(
                    np.median(rng.choice(companies, (500, len(companies))), axis=1),
                    [0.025, 0.975],
                )
                history = persistence(all_years)
                decay = history.get("growth", {}).get("beta", [0, 0.5])[1]
                current[board] = {
                    "history": history,
                    "decay": float(np.clip(decay, 0, 0.95)),
                    "n": len(f),
                    "firms": len(companies),
                    "start": f.day.min(),
                    "end": f.day.max(),
                    "stats": stats(all_years),
                    "params": {k: v.tolist() for k, v in p.items()},
                    "ci": ci.tolist(),
                    "trend": trends(f),
                    "roe": f.roe.median(),
                    "growth": f.growth.median(),
                    "mae": np.median(abs(predict(f, p)["huber"] / f.pe - 1)),
                }
                continue
            sample = test[
                (test.board == board) & test.month.between(cut, cut + 11)
            ].copy()
            if sample.empty:
                continue
            for k, v in predict(sample, p).items():
                sample[k] = v
            sample["cut"] = cut
            sample["intercept"] = p["huber"][0]
            sample["conditional"] = sample.roe.gt(f.roe.median()).map(
                f.groupby(f.roe.gt(f.roe.median())).pe.median()
            )
            sample["fixed"] = np.median(
                [
                    cfg["parameters"][s][1]
                    for s, b in cfg["boards"].items()
                    if b == board
                ]
            )
            back.append(sample)
    return current, pd.concat(back) if back else pd.DataFrame()


def report(x, b):
    if b.empty:
        return {}
    b = b.copy()
    b["pettm"] = 16.0
    b["mos"] = 1 - b.pe / b.huber
    b["group"] = np.ceil(5 * b.groupby("month").mos.rank(pct=True))
    b["eps"] = b.price / b.pe
    b["in_range"] = b.pe.between(b.q10, b.q90)
    errors = {
        k: float((b[k] / b.pe - 1).abs().median())
        for k in [*METHODS, "median", "conditional", "fixed", "pettm", "historical"]
    }
    matched = b.dropna(subset=list(errors))
    comparison = (
        {k: float((matched[k] / matched.pe - 1).abs().median()) for k in errors}
        if len(matched)
        else {}
    )
    results = {}
    for h in [1, 6, 12, 36]:
        label = x[["month", "SECUCODE", "price", "shares", "pe"]].copy()
        label.month -= h
        z = b.merge(label, on=["month", "SECUCODE"], suffixes=("", "_next"))
        z = z[z.shares.eq(z.shares_next) & (z.price > 0) & (z.price_next > 0)].copy()
        if z.empty:
            continue
        z["ret"] = z.price_next / z.price - 1
        z["excess"] = z.ret - z.groupby(["board", "month"]).ret.transform("mean")
        z["ic"] = z.groupby("month").mos.rank()
        z["rank"] = z.groupby("month").ret.rank()
        ic = z.groupby("month")[["ic", "rank"]].corr().loc[(slice(None), "ic"), "rank"]
        groups = z.groupby(["month", "group"])[["ret", "excess"]].mean()
        nav = (1 + groups.ret.unstack()).cumprod()
        results[h] = {
            "n": len(z),
            "months": z.month.nunique(),
            "ic": ic.mean(),
            "groups": groups.groupby("group").mean().to_dict(),
            "drawdown": (nav / nav.cummax().clip(lower=1) - 1).min().to_dict()
            if h == 1
            else None,
        }
        if h == 12:
            future = z.price_next / z.pe_next.where(z.pe_next != 0)
            results[h]["eps_flat_median_error"] = (z.eps / future - 1).abs().median()
            results[h]["eps_growth_median_error"] = (
                (z.eps * (1 + z.growth.clip(-1, 1)) / future - 1).abs().median()
            )
    return {
        "n": len(b),
        "start": b.day.min(),
        "end": b.day.max(),
        "errors": errors,
        "matched_n": len(matched),
        "comparison": comparison,
        "interval": b.in_range.mean(),
        "returns": results,
        "stability": b.groupby(["board", "cut"])
        .intercept.first()
        .groupby(level=0)
        .diff()
        .abs()
        .median()
        if b.cut.nunique() > 1
        else None,
    }


def main(root, out):
    cfg = yaml.safe_load((ROOT / "config/industry_valuation.yaml").read_text())
    x = panel(root)
    fits, b = evaluation(x, cfg)
    # Preserve a locally queryable panel including every observed membership, even losses.
    x[
        [
            "day",
            "SECUCODE",
            "BOARD_CODE",
            "board",
            "period",
            "known",
            "price",
            "TOTAL_MARKET_CAP",
            "shares",
            *METRICS,
        ]
    ].to_csv(root / "panel.csv.gz", index=False)
    result = {
        "asof": x.day.max(),
        "months": x.month.nunique(),
        "companies": x.SECUCODE.nunique(),
        "rows": len(x),
        "matched": int(x.known.notna().sum()),
        "fits": fits,
        "backtest": report(x, b),
    }
    out.mkdir(exist_ok=True, parents=True)
    (out / "fit.json").write_text(
        json.dumps(result, ensure_ascii=False, allow_nan=False, default=int)
    )
    print({k: v for k, v in result.items() if k != "fits"})


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
