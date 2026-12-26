from statistics import median


def rolling(values):
    if len(values) < 9:
        return {}
    history = values[-13:-1]
    center = median(history)
    mad = median(abs(v - center) for v in history)
    scale = max(1.4826 * mad, abs(center) * 0.01, 1e-6)
    up = down = 0
    for v in values[-5:]:
        z = (v - center) / scale
        up = max(0, up + z - 0.5)
        down = min(0, down + z + 0.5)
    series = history + [values[-1]]
    gaps = [
        (abs(median(series[:i]) - median(series[i:])) / scale, i)
        for i in range(4, len(series) - 2)
    ]
    size, i = max(gaps)
    return dict(
        observed=values[-1],
        shift=size,
        median=center,
        mad=mad,
        z=z,
        cusum=max(up, -down),
        change_point=len(series) - i if size > 3 else None,
    )


def detect(fin):
    if not fin:
        return dict(status="INSUFFICIENT_DATA", flags=[])
    a = fin[0]
    flags = []
    stats = {}
    for k in (
        "OPERATE_PROFIT_quarter",
        "ASSET_IMPAIRMENT_INCOME_quarter",
        "operating_margin_ttm",
        "TOTALOPERATEREVE_quarter_yoy",
    ):
        test = rolling([r[k] for r in reversed(fin) if r.get(k) is not None])
        if test and a.get(k) is not None:
            stats[k] = test
            if abs(test["z"]) > 3.5:
                flags.append(k)
    q = a.get("TOTALOPERATEREVE_quarter_yoy")
    t = a.get("TOTALOPERATEREVE_ttm_yoy")
    b = next(
        (
            r
            for r in fin
            if r["period"] == str(int(a["period"][:4]) - 1) + a["period"][4:]
        ),
        {},
    )
    if (
        q is not None
        and q < 0
        and (b.get("OPERATE_PROFIT_quarter") or 0) > 0
        and a.get("OPERATE_PROFIT_quarter") is not None
        and a["OPERATE_PROFIT_quarter"] < b["OPERATE_PROFIT_quarter"] * (1 + q)
    ):
        flags.append("负向经营杠杆")
    if t is not None and any(
        a.get(k, t) > t + 0.2 for k in ("ACCOUNTS_RECE_yoy", "INVENTORY_yoy")
    ):
        flags.append("营运资本恶化")
    margin = stats.get("operating_margin_ttm", {})
    if (q is not None and q < -0.5 and t is not None and t < -0.2) or (
        margin.get("change_point") and margin["cusum"] > 8
    ):
        status = "STRUCTURAL_CHANGE"
    elif a.get("source_discrepancy") or "ASSET_IMPAIRMENT_INCOME_quarter" in flags:
        status = "ACCOUNTING_ANOMALY"
    elif not stats or q is None or t is None:
        status = "INSUFFICIENT_DATA"
    else:
        status = "TEMPORARY_DISRUPTION" if flags else "NORMAL"
    return dict(
        status=status,
        flags=flags,
        statistics=stats,
        quarter_yoy=q,
        ttm_yoy=t,
        interpretation="统计预警，未确认永久变化"
        if status == "STRUCTURAL_CHANGE"
        else None,
        thresholds=dict(abs_z=3.5, shift=3, cusum=8, quarter_yoy=-0.5, ttm_yoy=-0.2),
    )
