"""Frozen June cohorts. Use market data only for signals and ex post outcomes."""

import json
import sys
from pathlib import Path

import pandas as pd
import yaml

from scripts.dynamic_fit import annual, clean_obj, panel as monthly_panel
from vrt.fundamentals import value, quantiles
from vrt.store import ROOT


def evaluate(root, out):
    cfg = yaml.safe_load((ROOT / "config/industry_valuation.yaml").read_text())
    lookup = {
        v: k
        for k, v in cfg["boards"].items()
        if list(cfg["boards"].values()).count(v) == 1
    }
    facts = annual(root)
    panel = monthly_panel(root)[["day", "SECUCODE", "pe", "price", "board"]].copy()
    panel["code"] = panel.SECUCODE.str[:6]
    samples = []
    for file in sorted((root / "factors").glob("*.json")):
        factors = json.loads(file.read_text())
        if not factors:
            continue
        m = panel[panel.code == file.stem].sort_values("day").copy()
        if m.empty:
            continue
        m["adj"] = [
            price
            * next(
                (
                    float(v["backAdjustFactor"])
                    for v in reversed(factors)
                    if v["dividOperateDate"] <= day
                ),
                1,
            )
            for price, day in zip(m.price, m.day)
        ]
        firm = facts[facts.SECUCODE == m.SECUCODE.iloc[-1]]
        for i, row in m.reset_index(drop=True).iterrows():
            if row.day[5:7] != "06" or i < 12 or not row.pe > 0:
                continue
            year = int(row.day[:4])
            past = m.iloc[:i]
            hist = quantiles(past.pe.dropna())
            if not hist or (past.pe > 0).sum() < 12:
                continue
            # Board membership at entry. Labels only use future adjusted closes.
            known = firm[firm.known < row.day].sort_values("year")
            sector = facts[(facts.known < row.day) & (facts.BOARD_NAME == row.board)]
            if known.empty or sector.empty:
                continue
            long = sector.groupby("year")[["growth", "roe"]].median()
            current = long.iloc[-1]

            def pe(g, r):
                return value(float(g), float(r), 0.09, 0, 0.02).get("pe")

            base = pe(long.growth.median(), long.roe.median())
            fair = pe(known.growth.median(), known.roe.median())
            industry = pe(current.growth, current.roe)
            if not all([base, fair, industry]):
                continue
            states = [pe(r.growth, r.roe) for r in known.itertuples()]
            q = quantiles(states)
            if not q:
                continue
            defense = min(fair, q["25"])
            levels = dict(
                base=base,
                fair=fair,
                industry=industry,
                defense=defense,
                median=hist["50"],
                low=hist["10"],
                minimum=min(defense, hist["10"]),
                blend=(defense + hist["10"]) / 2,
            )
            if row.board in lookup:
                levels["manual"] = cfg["parameters"][lookup[row.board]][1]
            for n in (1, 3, 5):
                if (year - 2026) % n:
                    continue
                prices = m.iloc[i : i + n * 12 + 1]
                if (
                    len(prices) != n * 12 + 1
                    or prices.day.iloc[-1][:7] != str(year + n) + "-06"
                    or not (prices.adj > 0).all()
                ):
                    continue
                path = prices.adj / row.adj
                ret = path.iloc[-1] * 0.998 - 1
                for model, level in levels.items():
                    samples.append(
                        dict(
                            year=year,
                            horizon=n,
                            model=model,
                            entry=row.pe <= level,
                            breach=path.iloc[1:].min() * row.pe < level,
                            drawdown=(path / path.cummax() - 1).min(),
                            gain=ret,
                            cagr=(1 + ret) ** (1 / n) - 1,
                            loss=ret < 0,
                        )
                    )
    frame = pd.DataFrame(samples)
    results = []
    for (n, k), group in frame.groupby(["horizon", "model"]):
        for label, part in [
            ("validation", group[group.year + n <= min(2023, 2026 - n)]),
            ("test", group[group.year >= min(2023, 2026 - n)]),
        ]:
            if part.empty:
                continue
            entered = part[part.entry]
            results.append(
                dict(
                    years=n,
                    model=k,
                    split=label,
                    n=len(part),
                    entries=len(entered),
                    coverage=part.entry.mean(),
                    breach=part.breach.mean(),
                    worst=entered.drawdown.min(),
                    loss=entered.loss.mean(),
                    cagr=entered.cagr.median(),
                    total=entered.gain.median(),
                )
            )
    out.write_text(
        json.dumps(clean_obj(results), ensure_ascii=False, allow_nan=False, indent=2)
        + "\n"
    )
    print(len(frame), frame.groupby("horizon").year.unique())


if __name__ == "__main__":
    evaluate(*map(Path, sys.argv[1:]))
