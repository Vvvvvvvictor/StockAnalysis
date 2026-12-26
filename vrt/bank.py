"""Clean surplus on ordinary book. Hold non-common regulatory buffers constant."""

from statistics import median


def project(row, c, p, case, target, payout, history):
    ke, g = case["ke"], case["g"]
    latest = c["annual_roe_pct"] / 100
    if not 0 <= g < min(ke, target, latest) or not 0 <= payout <= 1:
        raise ValueError("ROE、分红或永续条件不满足")
    shares = row["TOTAL_SHARE"]
    book = c["parent_equity"] - c["hybrid"]
    if abs(book / shares - c["ordinary_bvps"]) > 0.01:
        raise ValueError("普通股净资产不一致")
    cet = c["cet1"]
    rwa = cet / p["cet1_ratio"]
    tier = p["tier1"] - cet
    total = p["capital"] - cet
    assets = p["leverage_exposure"]
    earning = c["earning_assets"]
    loans = p["loans"]
    fees = c["fees"] * 4 / 3
    distribution = p["perpetual_ttm"]
    if not p["preferred_redeemed"]:
        distribution += c["pref_paid"] * 4 / 3
    other = (row["TOTALOPERATEREVE"] - row["INTEREST_NI"] - c["fees"]) * 4 / 3
    keep = row["PARENTNETPROFIT"] / row["TOTAL_PROFIT"]
    initial = book
    rim = book
    ddm = 0
    schedule = []
    shock = case["growth"] - p["base_growth"]
    for year in range(1, 6):
        factor = min(
            1 + case["growth"],
            cet / (p["cet1_min"] * rwa),
            (cet + tier) / (p["tier1_min"] * rwa),
            (cet + total) / (p["total_min"] * rwa),
            (cet + tier) / (p["leverage_min"] * assets),
        )
        if factor <= 0:
            raise ValueError("资本不足")
        earning *= factor
        loans *= factor
        rwa *= factor
        assets *= factor
        fees *= factor
        nim = p["nim"] + shock * 0.01
        cost = max(0, p["credit_cost"] - shock * 0.01)
        nii = earning * nim
        driver_profit = (
            (nii + fees + other) * (1 - p["cost_income"]) - loans * cost
        ) * keep - distribution
        # Converge to a normalized franchise while retaining near-term driver shocks.
        weight = year / 5
        roe = (1 - weight) * (
            0.5 * latest + 0.5 * driver_profit / book
        ) + weight * target
        profit = roe * book
        requirement = max(
            rwa * p["cet1_min"],
            rwa * p["tier1_min"] - tier,
            rwa * p["total_min"] - total,
            assets * p["leverage_min"] - tier,
        )
        if cet + profit < requirement:
            raise ValueError("需补充资本")
        dividend = max(0, min(profit * payout, cet + profit - requirement))
        residual = profit - ke * book
        rim += residual / (1 + ke) ** year
        ddm += dividend / (1 + ke) ** year
        book += profit - dividend
        cet += profit - dividend
        schedule.append(
            dict(
                year=year,
                earning_assets=earning,
                nim=nim,
                nii=nii,
                fees=fees,
                cost_income=p["cost_income"],
                credit_cost=cost,
                credit_loss=loans * cost,
                npl=p["npl"],
                coverage=p["coverage"],
                cet1_ratio=cet / rwa,
                rwa=rwa,
                common_equity=book,
                profit=profit,
                hybrid_distribution=distribution,
                roe=roe,
                payout=dividend / profit if profit > 0 else 0,
                dividend=dividend,
                residual=residual,
            )
        )
    if book * g + cet < requirement * (1 + g):
        raise ValueError("终值资本不足")
    terminal = book / (ke - g) / (1 + ke) ** 5
    return dict(
        rim=(rim + terminal * (target - ke)) / shares,
        capital_ddm=(ddm + terminal * (target - g)) / shares,
        old_pb=c["ordinary_bvps"] * (median(history) - g) / (ke - g),
        latest_pb=c["ordinary_bvps"] * (latest - g) / (ke - g),
        normalized_pb=c["ordinary_bvps"] * (target - g) / (ke - g),
        opening_common_equity=initial,
        ytd_common_profit=row["PARENTNETPROFIT"] - c["pref_paid"] - c["perpetual_paid"],
        schedule=schedule,
    )


def compare(data, params, config, bank):
    if not bank:
        return {}
    f = next(iter(data["quarterly_filings"]), {})
    row = next(iter(data["metrics"]), {})
    if (
        not f
        or not row
        or bank["period"] != row["period"]
        or f["period"] != row["period"]
        or f["reconciliation"]["conflicts"]
    ):
        return dict(reason="缺少同期银行监管证据")
    history = [
        r["ROEJQ"] / 100
        for r in data["metrics"]
        if r["quarter"] == "FY" and r.get("ROEJQ") is not None
    ][:10]
    try:
        annual = next(
            (
                r
                for r in data["annual_filings"]
                if r["period"] == str(int(row["period"][:4]) - 1) + "-12-31"
            ),
            {},
        )
        if not annual or annual["reconciliation"]["conflicts"]:
            return dict(reason="缺少年度永续债分配证据")
        c = f["consolidated"]
        bank = dict(
            bank,
            perpetual_ttm=annual["consolidated"]["perpetual_paid"]
            + c["perpetual_paid"]
            - c["prior_perpetual_paid"],
        )
        return dict(
            status="REFERENCE_ONLY",
            assumptions=bank,
            cases={
                name: project(
                    row,
                    f["consolidated"],
                    dict(bank, base_growth=config["scenarios"]["BASE_CASE"]["growth"]),
                    case,
                    params["roe"]["value"],
                    params["payout"]["value"],
                    history,
                )
                for name, case in config["scenarios"].items()
            },
        )
    except (KeyError, ArithmeticError, ValueError, TypeError) as exc:
        return dict(reason=str(exc))
