"""Clean surplus on ordinary book. Hold non-common regulatory buffers constant."""

from statistics import median

# Values in the reporting view use CNY and percentage points, never fractions.
TABLES = {
    "利润与普通股": {
        "revenue": ("营业收入", "TOTALOPERATEREVE"),
        "interest": ("利息净收入", "INTEREST_NI"),
        "fees": ("手续费及佣金净收入", "FEE_COMMISSION_NI"),
        "non_interest": ("非息收入", None),
        "expense": ("业务及管理费", "BUSINESS_MANAGE_EXPENSE"),
        "impairment": ("信用减值损失", "CREDIT_IMPAIRMENT_LOSS"),
        "attributable": ("归母净利润", "PARENTNETPROFIT"),
        "ordinary_profit": ("普通股股东利润", None),
        "eps": ("普通股 EPS", "EPSJB"),
        "ordinary_bvps": ("普通股 BVPS", "BPS"),
    },
    "资产负债与权益": {
        "loans": ("贷款及垫款总额", "GROSSLOANS"),
        "deposits": ("客户存款", "TOTALDEPOSITS"),
        "investments": ("金融投资（不含应计利息）", None),
        "interbank_assets": ("存放同业及其他金融机构", "DEPOSIT_INTERBANK"),
        "interbank_liabilities": ("同业及其他金融机构存放", "IOFI_DEPOSIT"),
        "central_bank": ("央行借款", "LOAN_PBC"),
        "assets": ("总资产", "TOTAL_ASSETS"),
        "ordinary_equity": ("普通股股东权益", None),
        "preferred": ("优先股", "PREFERRED_SHARES"),
        "perpetual": ("永续债", "PERPETUAL_BOND"),
    },
    "盈利能力与资产质量": {
        "nim_pct": ("净息差 NIM", "NET_INTEREST_MARGIN"),
        "spread_pct": ("净利差", "NET_INTEREST_SPREAD"),
        "roe_pct": ("ROE（累计）", "ROEJQ"),
        "roa_pct": ("ROA（累计）", "ZZCJLL"),
        "cost_income_pct": ("成本收入比", "REVENUE_RATIO"),
        "npl_amount": ("不良贷款余额", "NON_PERFORMING_LOAN"),
        "npl_pct": ("不良贷款率", "NONPERLOAN"),
        "coverage_pct": ("拨备覆盖率", "BLDKBBL"),
        "credit_cost_pct": ("信用成本（年化）", None),
    },
    "资本与流动性": {
        "cet1_pct": ("核心一级资本充足率", "HXYJBCZL"),
        "tier1_pct": ("一级资本充足率", "FIRST_ADEQUACY_RATIO"),
        "capital_pct": ("总资本充足率", "NEWCAPITALADER"),
        "rwa": ("风险加权资产", None),
        "leverage_pct": ("杠杆率", None),
        "lcr_pct": ("流动性覆盖率 LCR（期末）", None),
        "nsfr_pct": ("净稳定资金比例 NSFR", None),
    },
}
FIELDS = {
    key: source for group in TABLES.values() for key, (_, source) in group.items()
}


def enrich(fin, filings, config=None):
    reviewed = {f["period"]: f for f in filings if not f["reconciliation"]["conflicts"]}
    for r in fin:
        b = r["bank"] = {key: r.get(src) for key, src in FIELDS.items()}
        f = reviewed.get(r["period"])
        c = f["consolidated"] if f else {}
        if f:
            evidence = r["bank_evidence"] = {
                k: f[k] for k in ("period", "published", "url", "sha256", "revision")
            }
            evidence["pages"] = f["pages"]["consolidated"]
            evidence["differences"] = {}
            for k in b.keys() & c.keys():
                if b[k] is not None and b[k] != c[k]:
                    evidence["differences"][k] = dict(api=b[k], filing=c[k])
                b[k] = c[k]
            if "pillar" in f:
                pillar = evidence["pillar"] = f["pillar"]
                for k in ("nsfr_pct", "rwa"):
                    b[k] = pillar["consolidated"][k]
            if (
                config
                and config["period"] == r["period"]
                and config["preferred_redeemed"]
                and b["preferred"] is None
            ):
                r["bank_na"] = {"preferred": "已赎回"}
        if None not in (b["revenue"], b["interest"]):
            b["non_interest"] = b["revenue"] - b["interest"]
        if None not in (r.get("TOTAL_PARENT_EQUITY"), r.get("OTHER_EQUITY_TOOL")):
            b["ordinary_equity"] = r["TOTAL_PARENT_EQUITY"] - r["OTHER_EQUITY_TOOL"]
        if b["attributable"] is not None and "pref_paid" in c and "perpetual_paid" in c:
            ordinary = b["attributable"] - c["pref_paid"] - c["perpetual_paid"]
            if b["ordinary_profit"] is not None and b["ordinary_profit"] != ordinary:
                evidence["differences"]["ordinary_profit"] = dict(
                    derived=ordinary, filing=b["ordinary_profit"]
                )
            else:
                b["ordinary_profit"] = ordinary
        r["bank_missing"] = [
            k for k, v in b.items() if v is None and k not in r.get("bank_na", {})
        ]


def assumptions(row, filing, config):
    b = row["bank"]
    c = filing["consolidated"]
    # Valuation uses only reviewed inputs, even if the API has a newer value.
    rates = {
        "nim": "nim_pct",
        "credit_cost": "credit_cost_pct",
        "npl": "npl_pct",
        "coverage": "coverage_pct",
        "cost_income": "cost_income_pct",
        "cet1_ratio": "cet1_pct",
    }
    if not (set(rates.values()) | {"loans"}) <= c.keys():
        raise ValueError("银行监管指标尚未核对")
    if row["bank_evidence"]["differences"]:
        raise ValueError("同期监管指标口径冲突")
    return dict(
        config,
        **{k: b[v] / 100 for k, v in rates.items()},
        loans=b["loans"],
        tier1=c["tier1"],
        capital=c["capital"],
        leverage_exposure=c["leverage_exposure"],
    )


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
            assumptions(row, f, bank),
            perpetual_ttm=annual["consolidated"]["perpetual_paid"]
            + c["perpetual_paid"]
            - c["prior_perpetual_paid"],
        )

        def projection(case):
            return project(
                row,
                c,
                dict(bank, base_growth=config["scenarios"]["BASE_CASE"]["growth"]),
                case,
                params["roe"]["value"],
                params["payout"]["value"],
                history,
            )

        base = config["scenarios"]["BASE_CASE"]
        sensitivity = []
        for ke in (base["ke"] - 0.01, base["ke"], base["ke"] + 0.01):
            try:
                sensitivity.append(
                    dict(ke=ke, value=projection(dict(base, ke=ke))["rim"])
                )
            except ValueError as exc:
                sensitivity.append(dict(ke=ke, reason=str(exc)))
        return dict(
            sensitivity=sensitivity,
            status="REFERENCE_ONLY",
            assumptions=bank,
            cases={
                name: projection(case) for name, case in config["scenarios"].items()
            },
        )
    except (KeyError, ArithmeticError, ValueError, TypeError) as exc:
        return dict(reason=str(exc))
