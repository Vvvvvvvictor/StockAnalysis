"""Offline estimation & full diagnostics. All dates are Shanghai dates.
Never append a forward label to features. Never overwrite manual valuation anchors."""

import gzip
import json
import subprocess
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
SEED = 85
BOOT_SEED = 42

# Economically comparable parent groups for shrinkage diagnostics (instead of pooling
# low-multiple appliances/utilities with high-multiple software/biotech).
GROUPS = {
    "银行Ⅱ": "金融_银行",
    "证券Ⅱ": "金融_券商",
    "白色家电": "家电消费制造",
    "其他家电Ⅱ": "家电消费制造",
    "白酒Ⅱ": "食品饮料",
    "调味发酵品Ⅱ": "食品饮料",
    "饮料乳品": "食品饮料",
    "食品加工": "食品饮料",
    "服装家纺": "可选消费",
    "化妆品": "可选消费",
    "医疗美容": "医美器械",
    "医疗器械": "医美器械",
    "医疗服务": "医药健康",
    "化学制药": "医药健康",
    "中药Ⅱ": "医药健康",
    "医药商业": "医药流通",
    "软件开发": "科技软件",
    "计算机设备": "科技硬件",
    "消费电子": "科技硬件",
    "游戏Ⅱ": "传媒游戏",
    "广告营销": "传媒游戏",
    "自动化设备": "高端制造",
    "通用设备": "高端制造",
    "电网设备": "电力能源设备",
    "光伏设备": "电力能源设备",
    "电池": "电力能源设备",
    "乘用车": "汽车产业链",
    "汽车零部件": "汽车产业链",
    "电力": "公用事业",
    "通信服务": "电信运营",
    "物流": "交通物流",
    "专业服务": "专业服务",
}


def read(path):
    with gzip.open(path) as f:
        return json.load(f)


def git_sha():
    try:
        return (
            subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT)
            .decode()
            .strip()
        )
    except Exception:
        return "unknown"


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


def board_slug(index, board):
    return f"b{index:02d}"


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


def enrich(x):
    x = x.copy()
    if "month" not in x.columns:
        x["month"] = x.day.str[:4].astype(int) * 12 + x.day.str[5:7].astype(int)
    x["year"] = x.day.str[:4].astype(int)
    x["code"] = x.SECUCODE.str[:6]
    x["earnings"] = x.TOTAL_MARKET_CAP / x.pe.where(x.pe.notna() & (x.pe != 0))
    x["revenue"] = x.TOTAL_MARKET_CAP / x.ps.where(x.ps.notna() & (x.ps > 0))
    x["ep"] = 1.0 / x.pe.where(x.pe.notna() & (x.pe != 0))
    x["log_mcap"] = np.log(x.TOTAL_MARKET_CAP.where(x.TOTAL_MARKET_CAP > 0))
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
                loss = np.where(ae <= huber_k, 0.5 * ae**2, huber_k * (ae - 0.5 * huber_k))
                obj = float(np.sum(base_w * loss) + 0.5 * penalty * np.sum(beta[1:] ** 2))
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


def design(frame, cols=FEATURES):
    return np.column_stack(
        [np.ones(len(frame))]
        + [frame[k].clip(*BOUNDS[k]).to_numpy() if k in BOUNDS else frame[k].to_numpy() for k in cols]
    )


def valid(frame):
    return frame[frame.pe.between(1, 300)].dropna(subset=FEATURES)


def weighted_median(values, weights):
    v = np.asarray(values, dtype=float)
    w = np.asarray(weights, dtype=float)
    ok = np.isfinite(v) & np.isfinite(w) & (w > 0)
    if not ok.any():
        return None
    v, w = v[ok], w[ok]
    idx = np.argsort(v)
    v, w = v[idx], w[idx]
    cw = np.cumsum(w) / np.sum(w)
    return float(v[np.searchsorted(cw, 0.5)])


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
        str(n): float(series.loc[end - n + 1 : end].mean() - normal)
        for n in (1, 3, 6, 12)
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


def sample_funnel(df, label):
    n0 = len(df)
    has_known = df.known.notna()
    pe_1_300 = df.pe.between(1, 300)
    has_feat = df[FEATURES].notna().all(axis=1)
    final = pe_1_300 & has_feat
    lag_days = (pd.to_datetime(df.day) - pd.to_datetime(df.known)).dt.days
    return clean_obj(
        {
            "label": label,
            "rows": n0,
            "firms": df.SECUCODE.nunique(),
            "matched_known": has_known.sum(),
            "unmatched_known": (~has_known).sum(),
            "pe_neg_loss": (df.pe < 0).sum(),
            "pe_zero": (df.pe == 0).sum(),
            "pe_0_to_1": df.pe.between(0, 1, inclusive="neither").sum(),
            "pe_1_to_30": df.pe.between(1, 30).sum(),
            "pe_30_to_60": df.pe.between(30, 60, inclusive="right").sum(),
            "pe_60_to_100": df.pe.between(60, 100, inclusive="right").sum(),
            "pe_100_to_300": df.pe.between(100, 300, inclusive="right").sum(),
            "pe_gt_300": (df.pe > 300).sum(),
            "pe_1_300": pe_1_300.sum(),
            "pe_1_300_missing_features": (pe_1_300 & ~has_feat).sum(),
            "final_valid": final.sum(),
            "final_firms": df.loc[final, "SECUCODE"].nunique(),
            "roe_clipped_low": (df.loc[final, "roe"] < -0.5).sum(),
            "roe_clipped_high": (df.loc[final, "roe"] > 0.5).sum(),
            "growth_clipped_low": (df.loc[final, "growth"] < -1.0).sum(),
            "growth_clipped_high": (df.loc[final, "growth"] > 1.0).sum(),
            "median_report_lag_days": lag_days.median(),
            "p90_report_lag_days": lag_days.quantile(0.9),
            "pe_100_300_share_of_valid": (df.loc[final, "pe"] > 100).mean() if final.any() else None,
        }
    )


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


def trend_prediction_audit(x, research_codes):
    """Causal test: does industry 3M/12M growth deviation improve next-year operating forecasts?"""
    q_unique = x.dropna(subset=["period", "known"]).sort_values("day").copy()
    board_monthly = x.groupby(["board", "month"]).growth.median().dropna().sort_index()
    trows = []
    for board, g in board_monthly.groupby(level=0):
        s = g.droplevel(0)
        exp_med = s.expanding(min_periods=12).median()
        trows.append(
            pd.DataFrame(
                {
                    "board": board,
                    "month": s.index,
                    "g_norm": exp_med.values,
                    "dev_3": (s.rolling(3, min_periods=2).mean() - exp_med).values,
                    "dev_6": (s.rolling(6, min_periods=3).mean() - exp_med).values,
                    "dev_12": (s.rolling(12, min_periods=6).mean() - exp_med).values,
                }
            )
        )
    tdf = pd.concat(trows, ignore_index=True)
    fp = q_unique.drop_duplicates(["SECUCODE", "period"]).copy()
    fp["year"] = fp.period.str[:4].astype(int)
    fp["qtr"] = fp.period.str[5:]
    fp = fp.merge(tdf, on=["board", "month"], how="left")
    nxt = fp[["SECUCODE", "year", "qtr", "day", "growth", "margin", "pe", "price"]].copy()
    nxt["year"] -= 1
    pairs = fp.merge(nxt, on=["SECUCODE", "year", "qtr"], suffixes=("", "_next"))
    pairs = pairs[(pairs.day < pairs.day_next) & (~pairs.code.isin(research_codes))].copy()
    ge = pairs.dropna(subset=["growth", "growth_next", "g_norm", "dev_3", "dev_12"])
    ge = ge[ge.growth.between(-1, 1) & ge.growth_next.between(-1, 1)]
    me = pairs.dropna(subset=["margin", "margin_next", "dev_3"])
    me = me[me.margin.between(-1, 1) & me.margin_next.between(-1, 1)]
    return clean_obj(
        {
            "n_growth_pairs": len(ge),
            "revenue_growth_mae": {
                "zero_benchmark": (ge.growth_next - 0.0).abs().median(),
                "board_normal": (ge.growth_next - ge.g_norm).abs().median(),
                "normal_plus_half_dev3": (
                    ge.growth_next - (ge.g_norm + 0.5 * ge.dev_3)
                ).abs().median(),
                "last_year_growth": (ge.growth_next - ge.growth).abs().median(),
            },
            "growth_corr_with_next_year": {
                "own_growth": ge[["growth", "growth_next"]].corr().iloc[0, 1],
                "dev_3": ge[["dev_3", "growth_next"]].corr().iloc[0, 1],
                "dev_6": ge[["dev_6", "growth_next"]].corr().iloc[0, 1],
                "dev_12": ge[["dev_12", "growth_next"]].corr().iloc[0, 1],
            },
            "n_margin_pairs": len(me),
            "margin_mae_flat": (me.margin_next - me.margin).abs().median(),
            "margin_corr_dev3": me[["dev_3", "margin_next"]].corr().iloc[0, 1],
        }
    )


def hist_cdf(values, bins):
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if not len(v):
        return {"edges": bins, "counts": [0] * (len(bins) - 1), "cdf": [0.0] * (len(bins) - 1), "n": 0}
    counts, edges = np.histogram(v, bins=bins)
    cdf = np.cumsum(counts) / max(len(v), 1)
    return {
        "edges": [float(e) for e in edges],
        "counts": [int(c) for c in counts],
        "cdf": [round(float(c), 5) for c in cdf],
        "n": int(len(v)),
    }


def solve_pe_from_dcf(target_pe, roe, ke, g_term=0.02, years=10):
    if not (target_pe and roe and ke and roe > g_term and ke > g_term and target_pe > 0):
        return None

    def model_pe(g1):
        pv = 0.0
        eps = 1.0
        payout1 = max(0.0, 1.0 - g1 / max(roe, g_term + 0.01))
        for t in range(1, years + 1):
            eps *= 1.0 + g1
            pv += eps * payout1 / (1.0 + ke) ** t
        payout_t = max(0.0, 1.0 - g_term / roe)
        tv = eps * (1.0 + g_term) * payout_t / (ke - g_term)
        return pv + tv / (1.0 + ke) ** years

    lo, hi = -0.1, 0.8
    if model_pe(lo) > target_pe:
        return None
    if model_pe(hi) < target_pe:
        return 0.8
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        if model_pe(mid) < target_pe:
            lo = mid
        else:
            hi = mid
    return float(0.5 * (lo + hi))


def cluster_bootstrap(f, xf, yf, med_r, med_g, rng, reps=150):
    firms = f.SECUCODE.unique()
    idx_map = {s: np.where(f.SECUCODE.to_numpy() == s)[0] for s in firms}
    boots = []
    pe_boots = []
    for _ in range(reps):
        pick = rng.choice(firms, size=len(firms), replace=True)
        rows_idx = np.concatenate([idx_map[s] for s in pick])
        bb = solve(xf[rows_idx], yf[rows_idx], "huber")
        boots.append(bb)
        pe_boots.append(np.exp(np.clip(bb[0] + bb[1] * med_r + bb[2] * med_g, 0, np.log(300))))
    boots = np.array(boots)
    corr = np.corrcoef(boots.T)
    corr = np.where(np.isfinite(corr), corr, 0.0)
    return (
        boots.std(axis=0, ddof=1).tolist(),
        corr.tolist(),
        [float(np.quantile(pe_boots, 0.025)), float(np.quantile(pe_boots, 0.975))],
    )


def board_diagnostics(board_id, board, fall, f, parent_beta, beta_raw, beta_shrunk, op_df, oos_df, rng, active_codes):
    """Build compact, anonymized per-board JSON payload for lazy-loaded diagnostics UI."""
    end_m = int(f.month.max())
    xf = design(f)
    yf = np.log(f.pe.to_numpy())
    trace = []
    solve(xf, yf, "huber", trace=trace)
    yhat_raw = xf @ beta_raw
    resid = yf - yhat_raw
    mad = float(np.median(np.abs(resid - np.median(resid))))
    scale = 1.4826 * mad if mad > 1e-6 else float(np.std(resid) or 1.0)
    pulls = resid / scale

    med_r, med_g = float(f.roe.median()), float(f.growth.median())
    se_cluster, corr_mat, ci_cluster = cluster_bootstrap(f, xf, yf, med_r, med_g, rng, reps=150)

    # Monthly industry time series (all 9Y available in fall_all)
    ts = []
    for m, gm in fall.groupby("month"):
        day = str(gm.day.max())
        gm_v = gm[gm.pe.between(1, 300)]
        gm_e = gm[gm.earnings.notna() & gm.TOTAL_MARKET_CAP.notna()]
        gm_p = gm_e[gm_e.earnings > 0]
        agg_l = (
            float(gm_e.TOTAL_MARKET_CAP.sum() / gm_e.earnings.sum())
            if len(gm_e) and gm_e.earnings.sum() > 0
            else None
        )
        agg_p = (
            float(gm_p.TOTAL_MARKET_CAP.sum() / gm_p.earnings.sum())
            if len(gm_p) and gm_p.earnings.sum() > 0
            else None
        )
        ts.append(
            {
                "d": day,
                "n": int(len(gm_v)),
                "n_all": int(len(gm)),
                "med": clean_float(gm_v.pe.median()) if len(gm_v) else None,
                "mw": clean_float(weighted_median(gm_v.pe, gm_v.TOTAL_MARKET_CAP.fillna(0))) if len(gm_v) else None,
                "agg_l": clean_float(agg_l) if agg_l is not None and 0 < agg_l < 500 else None,
                "agg_p": clean_float(agg_p) if agg_p is not None and 0 < agg_p < 500 else None,
                "g": clean_float(gm.growth.median()),
            }
        )

    # Scatter sample (up to 350 points, strictly anonymized: 6-digit code only if active, else rank label)
    if len(f) > 350:
        pick_idx = np.linspace(0, len(f) - 1, 350, dtype=int)
        sc_df = f.iloc[pick_idx]
        sc_yhat = yhat_raw[pick_idx]
        sc_res = resid[pick_idx]
    else:
        sc_df = f
        sc_yhat = yhat_raw
        sc_res = resid
    scatter = []
    for (_, r), yh, rs in zip(sc_df.iterrows(), sc_yhat, sc_res):
        scatter.append(
            {
                "c": r.code if r.code in active_codes else f"T{hash(r.code) % 9000 + 1000}",
                "d": r.day,
                "pe": round(float(r.pe), 2),
                "lpe": round(float(np.log(r.pe)), 3),
                "fit": round(float(yh), 3),
                "res": round(float(rs), 3),
                "roe": round(float(r.roe), 4),
                "g": round(float(r.growth), 4),
                "m": round(float(r.margin), 4) if pd.notna(r.margin) else None,
                "cash": round(float(r.cash), 3) if pd.notna(r.cash) else None,
                "mc": round(float(r.TOTAL_MARKET_CAP / 1e8), 1) if pd.notna(r.TOTAL_MARKET_CAP) else None,
            }
        )

    # Top firms by sample count & IRLS final Huber weight
    huber_w = np.minimum(1.0, 0.35 / np.maximum(np.abs(resid), 1e-6))
    ft = f.assign(hw=huber_w, res=resid).groupby("code").agg(
        rows=("pe", "size"),
        med_pe=("pe", "median"),
        med_roe=("roe", "median"),
        med_mcap=("TOTAL_MARKET_CAP", "median"),
        mean_w=("hw", "mean"),
        med_res=("res", "median"),
    ).sort_values("rows", ascending=False)
    total_w = float((ft.rows * ft.mean_w).sum() or 1.0)
    firms_table = []
    for code, r in ft.head(40).iterrows():
        firms_table.append(
            {
                "c": code if code in active_codes else f"T{hash(code) % 9000 + 1000}",
                "rows": int(r.rows),
                "share": round(float(r.rows * r.mean_w / total_w), 4),
                "med_pe": round(float(r.med_pe), 2),
                "med_roe": round(float(r.med_roe), 4),
                "mcap_yi": round(float(r.med_mcap / 1e8), 1) if pd.notna(r.med_mcap) else None,
                "mean_w": round(float(r.mean_w), 3),
                "med_res": round(float(r.med_res), 3),
            }
        )

    # Group errors (by year, size tercile, ROE tercile)
    f_err = f.assign(
        rel=np.exp(yhat_raw) / f.pe.to_numpy() - 1.0,
        abs_rel=np.abs(np.exp(yhat_raw) / f.pe.to_numpy() - 1.0),
    )
    by_year = [
        {
            "g": str(y),
            "n": int(len(g)),
            "mdape": round(float(g.abs_rel.median()), 4),
            "bias": round(float(g.rel.median()), 4),
        }
        for y, g in f_err.groupby("year")
    ]
    by_size = []
    if f_err.TOTAL_MARKET_CAP.notna().sum() >= 15:
        bins = pd.qcut(f_err.TOTAL_MARKET_CAP.rank(method="first"), 3, labels=["小市值", "中市值", "大市值"])
        for lbl, g in f_err.groupby(bins, observed=False):
            by_size.append({"g": str(lbl), "n": int(len(g)), "mdape": round(float(g.abs_rel.median()), 4), "bias": round(float(g.rel.median()), 4)})
    by_roe = []
    if len(f_err) >= 15:
        rbins = pd.qcut(f_err.roe.rank(method="first"), 3, labels=["低ROE", "中ROE", "高ROE"])
        for lbl, g in f_err.groupby(rbins, observed=False):
            by_roe.append({"g": str(lbl), "n": int(len(g)), "mdape": round(float(g.abs_rel.median()), 4), "bias": round(float(g.rel.median()), 4)})

    # Weighting comparisons for the 3 windows (3Y, 5Y, full)
    windows = {}
    for yrs in (3, 5, 10):
        fw_all = fall[fall.month > end_m - 12 * yrs]
        fw = valid(fw_all)
        if len(fw) < 15:
            continue
        x_w = design(fw)
        y_w = np.log(fw.pe.to_numpy())
        mr, mg = float(fw.roe.median()), float(fw.growth.median())
        def ev(wv):
            b = solve(x_w, y_w, "huber", sample_weight=wv)
            return clean_float(np.exp(np.clip(b[0] + b[1] * mr + b[2] * mg, 0, np.log(300))))
        fw_firm = 1.0 / fw.groupby("SECUCODE").SECUCODE.transform("count").to_numpy()
        fw_month = 1.0 / fw.groupby("month").month.transform("count").to_numpy()
        fw_mcap = fw.TOTAL_MARKET_CAP.fillna(0).clip(lower=0).to_numpy()
        fw_mcap = fw_mcap / (fw_mcap.sum() or 1.0) * len(fw)
        fw_earn = fw.earnings.fillna(0).clip(lower=0).to_numpy()
        fw_earn = fw_earn / (fw_earn.sum() or 1.0) * len(fw)
        fw_rev = fw.revenue.fillna(0).clip(lower=0).to_numpy()
        fw_rev = fw_rev / (fw_rev.sum() or 1.0) * len(fw)
        fe = fw_all[fw_all.earnings.notna() & fw_all.TOTAL_MARKET_CAP.notna()]
        fp = fe[fe.earnings > 0]
        agg_l = clean_float(fe.TOTAL_MARKET_CAP.sum() / fe.earnings.sum()) if len(fe) and fe.earnings.sum() > 0 else None
        agg_p = clean_float(fp.TOTAL_MARKET_CAP.sum() / fp.earnings.sum()) if len(fp) and fp.earnings.sum() > 0 else None
        windows[str(yrs)] = clean_obj(
            {
                "rows": len(fw),
                "firms": fw.SECUCODE.nunique(),
                "equal_month": ev(None),
                "firm_equal": ev(fw_firm),
                "month_equal": ev(fw_month),
                "mcap_weighted": ev(fw_mcap),
                "earn_weighted": ev(fw_earn),
                "rev_weighted": ev(fw_rev),
                "pe_median": fw.pe.median(),
                "pe_geom": np.exp(np.log(fw.pe).mean()),
                "pe_mean": fw.pe.mean(),
                "agg_incl_loss": agg_l,
                "agg_pos_only": agg_p,
            }
        )

    # Operating EV/EBIT & EV/EBITDA distributions for this board (if available)
    op_dist = {}
    if op_df is not None and not op_df.empty:
        ob = op_df[op_df.board == board]
        ev_e = ob.ev_ebit[(ob.ev_ebit > 0) & (ob.ev_ebit < 120)].dropna()
        ev_ed = ob.ev_ebitda[(ob.ev_ebitda > 0) & (ob.ev_ebitda < 80)].dropna()
        if len(ev_e):
            op_dist["ev_ebit"] = hist_cdf(ev_e, list(range(0, 121, 10)))
        if len(ev_ed):
            op_dist["ev_ebitda"] = hist_cdf(ev_ed, list(range(0, 81, 8)))

    # OOS summary for this board
    oos = {}
    if oos_df is not None and not oos_df.empty:
        ob = oos_df[oos_df.board == board]
        if len(ob):
            for k in ("huber", "unshrunk", "mcap_w", "earn_w", "median", "fixed", "historical", "pb_roe"):
                if k in ob.columns and ob[k].notna().any():
                    s = ob[[k, "pe"]].dropna()
                    oos[k] = {
                        "n": int(len(s)),
                        "mdape": round(float((s[k] / s.pe - 1).abs().median()), 4),
                        "bias": round(float((s[k] / s.pe - 1).median()), 4),
                    }

    # Distributions (raw PE incl clipped tail, filtered PE, PB, PS, residual, pull)
    raw_pe_bins = [-100, -50, -20, 0, 10, 20, 30, 40, 60, 80, 100, 150, 200, 300, 500]
    filt_pe_bins = [0, 5, 10, 15, 20, 25, 30, 40, 50, 70, 100, 150, 200, 300]
    pb_bins = [0, 0.5, 1, 1.5, 2, 3, 4, 6, 8, 12, 20]
    ps_bins = [0, 0.5, 1, 2, 3, 5, 8, 12, 20, 40]
    res_bins = np.linspace(-2.0, 2.0, 21).tolist()
    pull_bins = np.linspace(-4.0, 4.0, 21).tolist()

    return clean_obj(
        {
            "id": board_id,
            "board": board,
            "group": GROUPS.get(board, "其他"),
            "asof": str(f.day.max()),
            "window": [str(f.day.min()), str(f.day.max())],
            "funnel": sample_funnel(fall[fall.month > end_m - 60], board + "_5y"),
            "beta_raw": beta_raw.tolist(),
            "beta_shrunk": beta_shrunk.tolist(),
            "beta_parent": parent_beta.tolist(),
            "se_firm_cluster": se_cluster,
            "param_corr": corr_mat,
            "pe_ci95_cluster": ci_cluster,
            "loss_trace": [round(float(v), 3) for v in trace],
            "hist": {
                "pe_raw": hist_cdf(fall[fall.month > end_m - 60].pe.clip(-100, 500), raw_pe_bins),
                "pe_filtered": hist_cdf(f.pe, filt_pe_bins),
                "pb": hist_cdf(f.pb.where(f.pb > 0).clip(upper=20), pb_bins),
                "ps": hist_cdf(f.ps.where(f.ps > 0).clip(upper=40), ps_bins),
                "residual": hist_cdf(resid.clip(-2, 2), res_bins),
                "pull": hist_cdf(pulls.clip(-4, 4), pull_bins),
                **op_dist,
            },
            "timeseries": ts,
            "scatter": scatter,
            "firms": firms_table,
            "group_errors": {"year": by_year, "size": by_size, "roe": by_roe},
            "windows": windows,
            "oos": oos,
        }
    )


def evaluation(x, cfg, op_df=None):
    # Every fifth security and every research company stay out of all fits.
    x = enrich(x)
    code = x.code
    active_codes = set(cfg["companies"])
    held = code.isin(active_codes) | (code.str[-1].isin(["0", "5"]))
    train = valid(x[~held])
    test = valid(x[held])
    train_ep = x[(~held) & x.ep.notna() & x.ep.between(-0.5, 0.5)].dropna(subset=FEATURES)

    current = {}
    diagnostics = {}
    back = []
    end = x.month.max()
    rng_boot = np.random.default_rng(BOOT_SEED)
    boards_list = sorted(set(cfg["boards"].values()))

    for cut in [*range(end - 83, end, 12), end + 1]:
        past = train[train.month.between(cut - 60, cut - 1)]
        past_all = x[(~held) & x.month.between(cut - 60, cut - 1)]
        past_ep = train_ep[train_ep.month.between(cut - 60, cut - 1)]
        if past.month.nunique() < 24:
            continue
        market = past[~past.board.isin(["银行Ⅱ", "证券Ⅱ"])]
        parent = {
            k: solve(design(market), np.log(market.pe.to_numpy()), k) for k in METHODS
        }
        for b_idx, board in enumerate(boards_list):
            f = past[past.board == board]
            if len(f) < 15:
                continue
            is_fin = board in ("银行Ⅱ", "证券Ⅱ")
            n_firms = int(f.SECUCODE.nunique())
            w_self = 1.0 if is_fin else n_firms / (n_firms + 20.0)
            xf = design(f)
            yf = np.log(f.pe.to_numpy())
            raw_params = {k: solve(xf, yf, k) for k in METHODS}
            p = model(f, raw_params if is_fin else parent)

            # Weighting variants (unshrunk Huber)
            mw = f.TOTAL_MARKET_CAP.fillna(0).clip(lower=0).to_numpy()
            mw = mw / (mw.sum() or 1.0) * len(f)
            ew = f.earnings.fillna(0).clip(lower=0).to_numpy()
            ew = ew / (ew.sum() or 1.0) * len(f)
            fw = 1.0 / f.groupby("SECUCODE").SECUCODE.transform("count").to_numpy()
            b_mcap = solve(xf, yf, "huber", sample_weight=mw)
            b_earn = solve(xf, yf, "huber", sample_weight=ew)
            b_firm = solve(xf, yf, "huber", sample_weight=fw)
            f_pb = f[f.pb.notna() & (f.pb > 0) & (f.roe > 0.01)]
            b_pb = solve(design(f_pb), np.log(f_pb.pb.to_numpy()), "huber") if len(f_pb) >= 15 else None
            f_ep = past_ep[past_ep.board == board]
            b_ep = solve(design(f_ep), f_ep.ep.to_numpy(), "huber", huber_k=0.03, penalty=1.0) if len(f_ep) >= 15 else None

            if cut > end:
                all_years = train[train.board == board]
                all_years_raw = x[(~held) & (x.board == board)]
                companies = f.groupby("SECUCODE").pe.median()
                rng = np.random.default_rng(SEED)
                ci = np.quantile(
                    np.median(rng.choice(companies, (500, len(companies))), axis=1),
                    [0.025, 0.975],
                )
                med_r = float(f.roe.median())
                med_g = float(f.growth.median())
                pe_shrunk = float(np.exp(p["huber"][0] + p["huber"][1] * med_r + p["huber"][2] * med_g))
                pe_raw = float(np.exp(raw_params["huber"][0] + raw_params["huber"][1] * med_r + raw_params["huber"][2] * med_g))
                pe_mcap = float(np.exp(b_mcap[0] + b_mcap[1] * med_r + b_mcap[2] * med_g))
                pe_earn = float(np.exp(b_earn[0] + b_earn[1] * med_r + b_earn[2] * med_g))
                pe_firm = float(np.exp(b_firm[0] + b_firm[1] * med_r + b_firm[2] * med_g))

                # Aggregate PE (incl loss & pos only) across 5Y monthly ratios
                fall5 = past_all[past_all.board == board]
                fe = fall5[fall5.earnings.notna() & fall5.TOTAL_MARKET_CAP.notna()]
                fp = fe[fe.earnings > 0]
                agg_l_s = fe.groupby("month").TOTAL_MARKET_CAP.sum() / fe.groupby("month").earnings.sum().where(lambda s: s > 0)
                agg_p_s = fp.groupby("month").TOTAL_MARKET_CAP.sum() / fp.groupby("month").earnings.sum()
                agg_l = clean_float(agg_l_s.median()) if agg_l_s.notna().any() else None
                agg_p = clean_float(agg_p_s.median()) if agg_p_s.notna().any() else None
                mcap_q75 = f.groupby("month").TOTAL_MARKET_CAP.transform(lambda s: s.quantile(0.75))
                leaders = f[f.TOTAL_MARKET_CAP >= mcap_q75]
                leader_agg = (
                    clean_float(leaders.TOTAL_MARKET_CAP.sum() / leaders.earnings.sum())
                    if len(leaders) and leaders.earnings.sum() > 0
                    else None
                )
                ep_med = clean_float(f_ep.ep.median()) if len(f_ep) else None
                inv_ep = clean_float(1.0 / ep_med) if ep_med and ep_med > 0 else None

                # Operating EV/EBIT & EV/EBITDA (independent, NOT derived from PE!)
                ev_ebit_obs = ev_ebitda_obs = None
                ev_ebit_n = ev_ebitda_n = 0
                if op_df is not None and not op_df.empty:
                    ob = op_df[op_df.board == board]
                    ee = ob.ev_ebit[(ob.ev_ebit > 0) & (ob.ev_ebit < 150)].dropna()
                    eed = ob.ev_ebitda[(ob.ev_ebitda > 0) & (ob.ev_ebitda < 100)].dropna()
                    ev_ebit_n, ev_ebitda_n = int(len(ee)), int(len(eed))
                    ev_ebit_obs = clean_float(ee.median()) if len(ee) else None
                    ev_ebitda_obs = clean_float(eed.median()) if len(eed) else None

                history = persistence(all_years)
                decay = history.get("growth", {}).get("beta", [0, 0.5])[1]
                bid = board_slug(b_idx, board)
                diag = board_diagnostics(
                    bid,
                    board,
                    all_years_raw,
                    f,
                    parent["huber"],
                    raw_params["huber"],
                    p["huber"],
                    op_df,
                    pd.concat(back) if back else pd.DataFrame(),
                    rng_boot,
                    active_codes,
                )
                diagnostics[bid] = diag

                current[board] = clean_obj(
                    {
                        "id": bid,
                        "group": GROUPS.get(board, "其他"),
                        "history": history,
                        "decay": float(np.clip(decay, 0, 0.95)),
                        "n": len(f),
                        "firms": len(companies),
                        "start": f.day.min(),
                        "end": f.day.max(),
                        "stats": stats(all_years),
                        "params": {k: v.tolist() for k, v in p.items()},
                        "params_unshrunk": {k: v.tolist() for k, v in raw_params.items()},
                        "shrink_weight_self": w_self,
                        "shrink_weight_market": 0.0 if is_fin else 1.0 - w_self,
                        "pe_shrunk": pe_shrunk,
                        "pe_unshrunk": pe_raw,
                        "shrink_delta_pe": pe_shrunk - pe_raw,
                        "pe_mcap_w": pe_mcap,
                        "pe_earn_w": pe_earn,
                        "pe_firm_w": pe_firm,
                        "pe_agg_incl_loss": agg_l,
                        "pe_agg_pos_only": agg_p,
                        "pe_leader_agg": leader_agg,
                        "pe_median": float(f.pe.median()),
                        "pe_geom": float(np.exp(np.log(f.pe).mean())),
                        "ep_median_incl_loss": ep_med,
                        "inv_ep_incl_loss": inv_ep,
                        "params_mcap_w": b_mcap.tolist(),
                        "params_earn_w": b_earn.tolist(),
                        "params_pb_roe": b_pb.tolist() if b_pb is not None else None,
                        "params_ep": b_ep.tolist() if b_ep is not None else None,
                        "loss_share": float((fall5.pe < 0).mean()) if len(fall5) else None,
                        "pe_gt100_share": float((f.pe > 100).mean()),
                        "ev_ebit_obs": ev_ebit_obs,
                        "ev_ebit_obs_n": ev_ebit_n,
                        "ev_ebitda_obs": ev_ebitda_obs,
                        "ev_ebitda_obs_n": ev_ebitda_n,
                        "ci": ci.tolist(),
                        "ci_cluster": diag["pe_ci95_cluster"],
                        "se_cluster": diag["se_firm_cluster"],
                        "trend": trends(f),
                        "roe": med_r,
                        "growth": med_g,
                        "mae": np.median(abs(predict(f, p)["huber"] / f.pe - 1)),
                        "mae_unshrunk": np.median(abs(np.exp(xf @ raw_params["huber"]) / f.pe - 1)),
                        "oos_huber_mdape": diag["oos"].get("huber", {}).get("mdape"),
                        "oos_unshrunk_mdape": diag["oos"].get("unshrunk", {}).get("mdape"),
                    }
                )
                continue

            sample = test[
                (test.board == board) & test.month.between(cut, cut + 11)
            ].copy()
            if sample.empty:
                continue
            for k, v in predict(sample, p).items():
                sample[k] = v
            xs = design(sample)
            sample["unshrunk"] = np.exp(np.clip(xs @ raw_params["huber"], 0, np.log(300)))
            sample["mcap_w"] = np.exp(np.clip(xs @ b_mcap, 0, np.log(300)))
            sample["earn_w"] = np.exp(np.clip(xs @ b_earn, 0, np.log(300)))
            sample["firm_w"] = np.exp(np.clip(xs @ b_firm, 0, np.log(300)))
            sample["pb_roe"] = (
                np.where(
                    sample.roe > 0.01,
                    np.clip(np.exp(xs @ b_pb) / np.maximum(sample.roe, 0.01), 1, 300),
                    np.nan,
                )
                if b_pb is not None
                else np.nan
            )
            if b_ep is not None:
                ep_hat = xs @ b_ep
                sample["ep_model"] = np.where(ep_hat > 1 / 300, np.clip(1.0 / np.maximum(ep_hat, 1 / 300), 1, 300), np.nan)
            else:
                sample["ep_model"] = np.nan
            fall5 = past_all[(past_all.board == board) & past_all.earnings.notna() & past_all.TOTAL_MARKET_CAP.notna()]
            pos5 = fall5[fall5.earnings > 0]
            sample["agg_incl_loss"] = float(fall5.TOTAL_MARKET_CAP.sum() / fall5.earnings.sum()) if len(fall5) and fall5.earnings.sum() > 0 else np.nan
            sample["agg_pos_only"] = float(pos5.TOTAL_MARKET_CAP.sum() / pos5.earnings.sum()) if len(pos5) and pos5.earnings.sum() > 0 else np.nan
            sample["cut"] = cut
            sample["intercept"] = p["huber"][0]
            sample["intercept_unshrunk"] = raw_params["huber"][0]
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
    return current, (pd.concat(back) if back else pd.DataFrame()), diagnostics


def build_ablation_report(b):
    cols = [
        ("A0_shrunk_huber", "huber", "原收缩 Huber"),
        ("A1_unshrunk_huber", "unshrunk", "独立行业 Huber"),
        ("A2_mcap_w_huber", "mcap_w", "市值加权 Huber"),
        ("A2_earn_w_huber", "earn_w", "正盈利加权 Huber"),
        ("A2_firm_w_huber", "firm_w", "企业等权 Huber"),
        ("A2_agg_incl_loss", "agg_incl_loss", "行业整体 PE(含亏损)"),
        ("A2_agg_pos_only", "agg_pos_only", "行业整体 PE(仅正盈利)"),
        ("A4_pb_roe", "pb_roe", "PB/ROE 联合模型"),
        ("A4_ep_yield", "ep_model", "E/P 收益率模型(含亏损)"),
        ("base_median", "median", "行业公司 PE 中位数"),
        ("base_conditional", "conditional", "ROE 条件中位数"),
        ("base_q50", "q50", "分位数 50%"),
        ("base_ridge", "ridge", "Ridge 回归"),
        ("base_fixed", "fixed", "原固定行业 PE"),
        ("base_pettm_16x", "pettm", "固定 16 倍 PE 代理"),
        ("base_historical", "historical", "个股 36 月历史 PE"),
    ]
    matched = b.dropna(subset=["huber", "historical"]).copy()
    out = []
    for key, col, label in cols:
        if col not in b.columns:
            continue
        s = matched[[col, "pe", "TOTAL_MARKET_CAP"]].dropna()
        if s.empty:
            continue
        rel = s[col] / s.pe - 1.0
        med_mc = s.TOTAL_MARKET_CAP.median()
        out.append(
            clean_obj(
                {
                    "id": key,
                    "label": label,
                    "n": len(s),
                    "mdape": rel.abs().median(),
                    "bias": rel.median(),
                    "large_mdape": rel[s.TOTAL_MARKET_CAP >= med_mc].abs().median(),
                    "small_mdape": rel[s.TOTAL_MARKET_CAP < med_mc].abs().median(),
                    "large_bias": rel[s.TOTAL_MARKET_CAP >= med_mc].median(),
                    "small_bias": rel[s.TOTAL_MARKET_CAP < med_mc].median(),
                }
            )
        )
    return out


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
    return clean_obj(
        {
            "n": len(b),
            "start": b.day.min(),
            "end": b.day.max(),
            "errors": errors,
            "matched_n": len(matched),
            "comparison": comparison,
            "ablation": build_ablation_report(b),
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
            "stability_unshrunk": b.groupby(["board", "cut"])
            .intercept_unshrunk.first()
            .groupby(level=0)
            .diff()
            .abs()
            .median()
            if b.cut.nunique() > 1 and "intercept_unshrunk" in b.columns
            else None,
        }
    )


def fundamental_summary(cfg, fits):
    out = {}
    for sector, p in cfg["parameters"].items():
        b = cfg["boards"][sector]
        ke, wacc, g, yrs, roe_t = p[4], p[5], p[6], p[7], p[11]
        manual_pe = p[1]
        fwd = (1 - g / roe_t) / (ke - g) if roe_t > g and ke > g else None
        ttm = (1 + g) * fwd if fwd else None
        fit_b = fits.get(b, {})
        out[sector] = clean_obj(
            {
                "board": b,
                "manual_pe": manual_pe,
                "ke": ke,
                "wacc": wacc,
                "g_term": g,
                "years": yrs,
                "target_roe": roe_t,
                "stable_pe_fwd": fwd,
                "stable_pe_ttm": ttm,
                "implied_g_manual": solve_pe_from_dcf(manual_pe, roe_t, ke, g, yrs),
                "implied_g_unshrunk": solve_pe_from_dcf(fit_b.get("pe_unshrunk"), roe_t, ke, g, yrs),
                "implied_g_shrunk": solve_pe_from_dcf(fit_b.get("pe_shrunk"), roe_t, ke, g, yrs),
            }
        )
    return out


def main(root, out):
    cfg = yaml.safe_load((ROOT / "config/industry_valuation.yaml").read_text())
    x = enrich(panel(root))
    op_df = None
    op_path = root / "operating.csv.gz"
    if op_path.exists():
        op_df = pd.read_csv(op_path, low_memory=False)
        op_df["code6"] = op_df.code.astype(str).str.zfill(6)
        bmap = {c: cfg["boards"][v[0]] for c, v in cfg["companies"].items()}
        op_df["board"] = op_df.code6.map(bmap)

    fits, b, diagnostics = evaluation(x, cfg, op_df=op_df)
    end = int(x.month.max())
    held = x.code.isin(cfg["companies"]) | x.code.str[-1].isin(["0", "5"])
    market5 = valid(x[(~held) & x.month.between(end - 59, end) & (~x.board.isin(["银行Ⅱ", "证券Ⅱ"]))])
    parent_beta = solve(design(market5), np.log(market5.pe.to_numpy()), "huber")
    parent_pe = float(np.exp(parent_beta[0] + parent_beta[1] * market5.roe.median() + parent_beta[2] * market5.growth.median()))
    yr_board = x.groupby(["SECUCODE", "year"]).board.last().unstack()
    last_day = x.groupby("SECUCODE").day.max()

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

    result = clean_obj(
        {
            "asof": x.day.max(),
            "months": x.month.nunique(),
            "companies": x.SECUCODE.nunique(),
            "rows": len(x),
            "matched": int(x.known.notna().sum()),
            "meta": {
                "git_commit": git_sha(),
                "seed": SEED,
                "boot_seed": BOOT_SEED,
                "train_window_months": 60,
                "shrink_k": 20,
                "board_changes_across_years": int((yr_board.nunique(axis=1) > 1).sum()),
                "firms_gone_before_2026_06": int((last_day < "2026-06-01").sum()),
                "neg_roe_coef_shrunk": sum(1 for v in fits.values() if v["params"]["huber"][1] < 0),
                "neg_roe_coef_unshrunk": sum(1 for v in fits.values() if v["params_unshrunk"]["huber"][1] < 0),
                "neg_growth_coef_shrunk": sum(1 for v in fits.values() if v["params"]["huber"][2] < 0),
                "neg_growth_coef_unshrunk": sum(1 for v in fits.values() if v["params_unshrunk"]["huber"][2] < 0),
            },
            "parent": {
                "huber_beta": parent_beta.tolist(),
                "pe_at_mkt_median": parent_pe,
                "pe_median_valid": float(market5.pe.median()),
                "roe_median": float(market5.roe.median()),
                "growth_median": float(market5.growth.median()),
                "rows": int(len(market5)),
            },
            "funnel": {
                "full": sample_funnel(x, "full"),
                "train_5y": sample_funnel(x[(~held) & x.month.between(end - 59, end)], "train_5y"),
                "test_heldout": sample_funnel(x[held], "test_heldout"),
            },
            "trend_audit": trend_prediction_audit(x, set(cfg["companies"])),
            "fundamental": fundamental_summary(cfg, fits),
            "fits": fits,
            "backtest": report(x, b),
        }
    )
    out.mkdir(exist_ok=True, parents=True)
    diag_dir = out / "diagnostics"
    diag_dir.mkdir(exist_ok=True, parents=True)
    for bid, payload in diagnostics.items():
        (diag_dir / f"{bid}.json").write_text(
            json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        )
    (out / "fit.json").write_text(
        json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    )
    print(f"Wrote {out / 'fit.json'} and {len(diagnostics)} diagnostics to {diag_dir}")
    print("meta:", result["meta"])
    print("parent:", result["parent"])
    print("trend_audit:", result["trend_audit"])
    print("backtest errors:", result["backtest"].get("comparison"))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
