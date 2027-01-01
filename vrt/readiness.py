"""Dependencies for the selected input path, separate from ingestion health."""

from datetime import date
from math import isfinite

from .revisions import blockers, ttm


def current(info):
    return (
        info.get("freshness", info.get("status")) == "FRESH"
        and info.get("status") in ("FRESH", "FIELD_MISSING", "PARTIAL")
        and info.get("schema_status") != "INVALID"
    )


def forecasts(data, health, at):
    estimates = {}
    if health.get("earnings_forecasts", {}).get("status") != "FRESH":
        return estimates
    for group in data.get("earnings_forecasts", []):
        if group.get("unit", "CNY/share") != "CNY/share":
            continue
        for f in group["forecasts"]:
            if (
                f.get("target_year") == int(at[:4]) + 1
                and group["published"] <= at[:10] <= f["expires"]
                and f.get("org")
                and f.get("id")
                and type(f.get("next_eps")) in (float, int)
                and isfinite(f["next_eps"])
                and (
                    f["org"] not in estimates
                    or group["published"] > estimates[f["org"]]["published"]
                )
            ):
                estimates[f["org"]] = dict(f, published=group["published"])
    return estimates


def dependencies(m, company, data, health, config, at, estimates):
    s = company["symbol"]
    quote = next(iter(data["daily_prices"]), {})
    ratios = data["financial_ratios"]
    latest = next(iter(ratios), {})
    row = next(iter(data.get("metrics", [])), {})
    annual = [a for a in ratios if a["period"].endswith("12-31")]
    fy = next(iter(annual), {})
    filing = next(iter(data.get("annual_filings", [])), {})
    quarterly = next(iter(data.get("quarterly_filings", [])), {})
    period = latest.get("period")
    periods = dict(
        price=quote.get("period"),
        latest=period,
        expected=health["financial_ratios"].get("required_period"),
    )
    required = []
    missing = []
    conflicts = []
    optional = []
    reasons = []
    path = m

    def need(name, valid):
        required.append(name)
        if not valid:
            missing.append(name)

    def fields(prefix, record, names):
        for key in names.split():
            need(prefix + "." + key, record.get(key) is not None)

    fields("daily_prices", quote, "price shares currency")
    fields("financial_ratios", latest, "TOTAL_SHARE currency")
    if health["daily_prices"]["status"] != "FRESH" or not (quote.get("price") or 0) > 0:
        reasons.append("缺少有效收盘价")
    if (
        health["daily_prices"].get("period")
        and quote.get("period")
        and health["daily_prices"]["period"] != quote["period"]
        and "freshness" in health["daily_prices"]
    ):
        conflicts.append("行情日期不一致")
    if period and health["financial_ratios"].get("period", period) != period:
        conflicts.append("指标与健康检查报告期不一致")
    if not current(health["financial_ratios"]):
        reasons.append("财务指标缺档、过期或结构无效")
    if period and (
        period < (periods["expected"] or period)
        or (row and row.get("period") != period)
    ):
        conflicts.append("财报期间不一致")
    event = config.get("share_events", {}).get(s)
    bridge = quote.get("share_event")
    if bridge and m == "pb_roe":
        balance = next(iter(data.get("balance_details", [])), {})
        equity = balance.get("TOTAL_PARENT_EQUITY")
        if (
            not equity
            or not latest.get("BPS")
            or abs(latest["BPS"] * bridge["before"] - equity) > 0.02
        ):
            conflicts.append("注销前归母权益与每股净资产不符")
    if (
        quote.get("shares")
        and latest.get("TOTAL_SHARE")
        and quote["shares"] != latest["TOTAL_SHARE"]
    ):
        if (
            event
            and period
            and quote.get("period")
            and event["published"] <= at[:10]
            and period < event["effective"] <= quote["period"] <= at[:10]
            and latest["TOTAL_SHARE"] == event["before"]
            and event["before"] + event["delta"] == event["after"] == quote["shares"]
        ):
            bridge = event
            if m != "forward_pe":
                reasons.append("注销已核对，需同股本的权益或分红桥接")
        else:
            conflicts.append("股本变动待复核")
    if quote.get("unit") not in (None, "元/股") or latest.get("unit") not in (
        None,
        "CNY / 股 / %",
    ):
        conflicts.append("行情或指标单位不一致")
    if any(rec.get("currency") not in (None, "CNY") for rec in (quote, latest)):
        conflicts.append("币种不一致")
    if any(rec.get("published", "") > at[:10] for rec in (quote, latest)):
        conflicts.append("来源披露日期晚于估值日")
    if any(
        "SOURCE_CONFLICT" in health[k].get("error", "")
        for k in ("daily_prices", "financial_ratios")
    ):
        conflicts.append("行情或指标来源冲突")
    if any(r.get("source_discrepancy") for r in data.get("metrics", [])[:5]):
        conflicts.append("近期正式报表存在冲突")

    override = config["overrides"].get(s, {}).get(m, {})
    params = {
        "rim": "ke g growth",
        "dividend_reference": "ke g growth",
        "forward_pe": "pe growth",
        "normalized_pe": "cycle_eps pe",
        "historical_pe": "",
        "pe_ttm": "pe",
        "pb_roe": "ke g",
        "ddm": "ddm growth ke g parent_verified",
        "fcff": "growth wacc g",
        "fcfe": "growth ke g",
        "sotp": "parts assets debt minority discount",
    }[m]
    approved = bool(
        quarterly
        and quarterly.get("revision")
        and config.get("quarterly_approval", {}).get(s) == quarterly["revision"]
    )
    if (
        m == "normalized_pe"
        and not data.get("outlook", {}).get("cases")
        and not override
    ):
        periods["annual"] = fy.get("period")
        need(
            "annual.period ≤ 490天",
            bool(fy)
            and (date.fromisoformat(at[:10]) - date.fromisoformat(fy["period"])).days
            <= 490,
        )
    bank_eps = (
        data.get("bank")
        and m in ("forward_pe", "pe_ttm", "historical_pe")
        and not estimates
    )
    if bank_eps:
        need(
            "普通股滚动每股收益与股本连续性",
            (row.get("eps_ttm") or 0) > 0 and bool(row.get("eps_basis")),
        )
        if row.get("bank_evidence", {}).get("differences") or row.get(
            "adjustments_ttm"
        ):
            conflicts.append("普通股每股收益需复核调整及股东归属")
    if m == "forward_pe":
        optional = [key for key in ("BPS", "ROEJQ", "EPSJB") if latest.get(key) is None]
        if estimates:
            path = "analyst"
            periods.update(
                target_year=int(at[:4]) + 1,
                forecast_dates=sorted({a["published"] for a in estimates.values()}),
            )
            need("earnings_forecasts.next_eps", True)
        elif bank_eps:
            path = "ordinary_eps"
        elif (
            row.get("current_share_eps_ttm", row.get("normalized_eps_ttm")) is not None
        ):
            path = "ttm"
            need("metrics.current_share_eps_ttm", True)
            if period:
                inputs = sorted(ttm(period), reverse=True)
                periods["earnings"] = inputs
                if any(
                    r.get("currency") not in (None, "CNY")
                    for r in ratios
                    if r["period"] in inputs
                ):
                    conflicts.append("TTM 币种不一致")
            if row.get("adjustments_ttm"):
                fields("metrics", row, "normalized_operating_earnings_ttm")
        else:
            path = "annual"
            periods["annual"] = fy.get("period")
            fields("annual", fy, "EPSJB TOTAL_SHARE")
            if (
                not fy
                or (date.fromisoformat(at[:10]) - date.fromisoformat(fy["period"])).days
                > 490
            ):
                reasons.append("无有效次年预测、TTM 或近期年度 EPS")
            elif fy.get("TOTAL_SHARE") != quote.get("shares") or fy.get(
                "currency"
            ) != quote.get("currency"):
                conflicts.append("年度 EPS 股本或币种不一致")
        if not estimates:
            optional.append("earnings_forecasts.next_eps")
    elif m == "rim":
        bank = data.get("bank_projection", {})
        periods.update(annual=filing.get("period"), reviewed=quarterly.get("period"))
        need("bank.rim + capital_ddm", bank.get("status") == "REFERENCE_ONLY")
        if bank.get("reason"):
            reasons.append(bank["reason"])
        for k in ("annual_filings", "quarterly_filings"):
            need(k, current(health.get(k, {})))
    elif m == "pb_roe":
        fields("financial_ratios", latest, "BPS")
        if config.get("long_roe") is None:
            fields("financial_ratios", latest, "ROEJQ")
        periods["roe"] = [
            a["period"] for a in annual[:10] if a.get("ROEJQ") is not None
        ]
        if len(periods["roe"]) < 8:
            optional.append("annual.ROEJQ × 8")
        if company["type"] == "bank":
            b = row.get("bank", {})
            fields(
                "bank",
                b,
                "ordinary_bvps ordinary_equity ordinary_profit cet1_pct tier1_pct capital_pct",
            )
            need(
                "quarterly_filings.ordinary_bvps",
                quarterly.get("period") == period
                and quarterly.get("consolidated", {}).get("ordinary_bvps") is not None
                and current(health.get("quarterly_filings", {})),
            )
            if row.get("bank_evidence", {}).get("differences"):
                conflicts.append("普通股或监管指标冲突")
    elif m in ("fcff", "fcfe"):
        if company["type"] in ("bank", "broker", "insurance") and not approved:
            reasons.append(
                "金融负债涉及经营资金，缺少经复核的经营与融资拆分及资本约束现金流桥接"
            )
        if approved:
            path = "reviewed_quarter"
            periods["reviewed"] = quarterly["period"]
            if (
                quarterly["period"] != period
                or quarterly["reconciliation"]["conflicts"]
            ):
                conflicts.append("季度桥接期间或复核冲突")
            fields("metrics", row, m + "_ttm")
            fields(
                "quarterly_filings",
                quarterly["consolidated"],
                "total_assets attributable cfo capex cash",
            )
            if m == "fcff":
                fields(
                    "quarterly_filings",
                    quarterly["consolidated"],
                    "debt payable_dividends non_operating",
                )
                fields("metrics", row, "END_CCE MINORITY_EQUITY")
        elif m == "fcff" and not override:
            path = "reviewed_annual"
            periods["annual"] = fy.get("period")
            need("annual.TOTAL_SHARE", fy.get("TOTAL_SHARE") is not None)
            periods["reviewed"] = filing.get("period")
            if filing and (
                filing.get("currency") != "CNY"
                or filing.get("unit") != "元"
                or filing.get("published", "") > at[:10]
            ):
                conflicts.append("年报单位、币种或披露日冲突")
            if filing.get("reconciliation", {}).get("missing"):
                reasons.append("年报缺少同期交叉核对值")
            if filing and not current(health.get("annual_filings", {})):
                reasons.append("年报过期或未通过校验")
            need("annual_filings", bool(filing))
            if filing.get("reference_bridge") and s not in config.get(
                "fcff_filings", {}
            ):
                path = "unreviewed_annual"
            else:
                need(
                    "fcff_filings.approval",
                    bool(filing.get("revision"))
                    and config.get("fcff_filings", {}).get(s) == filing.get("revision"),
                )
            fields(
                "annual_filings",
                filing.get("consolidated", {}),
                "cfo capex pretax tax interest_expense cfo_interest_received debt cash minority payable_dividends debt_investments long_equity other_equity other_financial",
            )
            fields(
                "bridge",
                filing.get("bridge", filing.get("reference_bridge", {})),
                "fcff net_debt non_operating minority dividends_payable",
            )
            if not filing:
                reasons.append("尚未复核年度财报及权益桥接")
            elif filing.get("blocked"):
                reasons.append(filing["blocked"])
            if filing.get("reconciliation", {}).get("conflicts"):
                conflicts.extend(filing["reconciliation"]["conflicts"])
            if (
                filing
                and fy
                and (
                    filing["period"] != fy["period"]
                    or fy.get("TOTAL_SHARE") != quote.get("shares")
                )
            ):
                conflicts.append("年报期间或股本不一致")
        else:
            params += " " + m
            if m == "fcff":
                params += " net_debt non_operating minority dividends_payable"
    elif m in ("ddm", "dividend_reference"):
        periods["dividends"] = sorted(
            {
                d["period"]
                for d in data.get("dividends", [])
                if d.get("EX_DIVIDEND_DATE")
                and d["EX_DIVIDEND_DATE"][:10] <= at[:10]
                and d.get("PRETAX_BONUS_RMB")
            }
        )
        need(
            "dividends.PRETAX_BONUS_RMB × 3年",
            health.get("dividends", {}).get("status") == "FRESH"
            and len({p[:4] for p in periods["dividends"]}) >= 3,
        )
        if company["type"] == "bank":
            fields("bank", row.get("bank", {}), "cet1_pct tier1_pct capital_pct")
        if m == "dividend_reference":
            # Only completed fiscal years with a consistent denominator and covered payout.
            sample = []
            for a in annual[:3]:
                paid = [
                    d
                    for d in data.get("dividends", [])
                    if d["period"] in periods["dividends"]
                    and d["period"][:4] == a["period"][:4]
                    and d.get("EX_DIVIDEND_DATE")
                    and d["EX_DIVIDEND_DATE"][:10] <= at[:10]
                    and d.get("PRETAX_BONUS_RMB")
                    and d.get("currency") == "CNY"
                    and d.get("published", "") <= at[:10]
                ]
                dps = sum(d["PRETAX_BONUS_RMB"] for d in paid) / 10
                if (
                    a["currency"] == "CNY"
                    and a.get("TOTAL_SHARE") == quote.get("shares")
                    and all(d.get("TOTAL_SHARES") == a["TOTAL_SHARE"] for d in paid)
                    and 0 < dps <= (a.get("EPSJB") or 0)
                ):
                    sample.append(dict(year=int(a["period"][:4]), dps=dps))
            periods["sample"] = sample
            # The fiscal year changes before its annual report is due.
            year = int(at[:4]) - 1
            if at[5:10] <= "04-30" and fy.get("period") == f"{year-1}-12-31":
                year -= 1
            need(
                "近三年同股本且盈利覆盖的已除息 DPS",
                [r["year"] for r in sample] == [year - i for i in range(3)],
            )
    outlook = data.get("outlook", {})
    structural = data.get("regime", {}).get("status") == "STRUCTURAL_CHANGE"
    tags = set(data.get("signal", {}).get("tags", []))
    if m in ("pe_ttm", "historical_pe") and period:
        periods["earnings"] = sorted(ttm(period), reverse=True)
        if any(
            a.get("currency") not in (None, "CNY")
            for a in ratios
            if a["period"] in periods["earnings"]
        ):
            conflicts.append("TTM 币种不一致")
        if (
            row.get("reported_earnings_ttm") is not None
            and row["reported_earnings_ttm"] <= 0
        ):
            reasons.append("TTM 归母亏损或零盈利")
    if bank_eps and m in ("pe_ttm", "historical_pe"):
        path = m
        if m == "historical_pe":
            need("历史 PE 三年覆盖及剔除当日分位", bool(data.get("historic_pe")))
    elif m in ("pe_ttm", "historical_pe"):
        path = m
        fields(
            "metrics",
            row,
            "adjusted_earnings_ttm recurring_earnings_ttm NETCASH_OPERATE_ttm",
        )
        profit = row.get("adjusted_earnings_ttm")
        recurring = row.get("recurring_earnings_ttm")
        if (
            not profit
            or profit <= 0
            or not recurring
            or recurring <= 0
            or abs(recurring / profit - 1) > 0.2
            or data.get("pending_investment")
            or tags
            - {"STABLE", "STATISTICAL_SHIFT", "POSITIVE_SHIFT"}
            - ({"ACCOUNTING_DISTORTION"} if row.get("adjustments_ttm") else set())
            or not tags
            or (row.get("NETCASH_OPERATE_ttm") or 0) <= 0
            or any(
                row.get(k)
                for k in ("OTHER_EQUITY_TOOL", "PREFERRED_SHARES", "PERPETUAL_BOND")
            )
        ):
            reasons.append("TTM 盈利失真、持续性或普通股归属待核，禁止外推")
        if m == "historical_pe":
            need("历史 PE 三年覆盖及剔除当日分位", bool(data.get("historic_pe")))
    if not override and (
        m == "normalized_pe" or (m == "forward_pe" and structural and not estimates)
    ):
        if outlook.get("cases"):
            path = "internal"
            params = "pe"
            periods["sample"] = outlook["periods"]
        elif outlook.get("reason"):
            reasons.append(outlook["reason"])
    if not bank_eps and path in ("internal", "pe_ttm", "historical_pe"):
        # PE uses profit, operating cash and ordinary-share rights. The aggregate
        # balance sheet supplies no inputs to this path.
        inputs = ["income_statements", "cash_flow_statements"]
        if path == "pe_ttm":
            if "balance_details" in health:
                inputs.append("balance_details")
        else:
            inputs.append("balance_sheets")
        for dataset in inputs:
            info = health.get(dataset, {})
            need(dataset + " 同期有效", current(info) and info.get("period") == period)
            if "SOURCE_CONFLICT" in (info.get("error") or ""):
                conflicts.append(dataset + " 来源冲突")
    if structural and m not in (
        "sotp",
        "pe_ttm",
        "historical_pe",
        "dividend_reference",
    ):
        independent = path in ("analyst", "internal") or (
            m in ("fcff", "fcfe", "normalized_pe")
            and all(
                override.get(case, {}).get("post_change_period") == period
                and period
                and override[case].get("source")
                and override[case].get("scenario_approved") is True
                and all(key in override[case] for key in params.split())
                for case in config["scenarios"]
            )
        )
        if not independent:
            reasons.append(
                "经营结构变化信号，暂停历史外推，需核对披露后预测原文或独立审核情景"
            )
    for k in params.split():
        need(
            "scenarios." + k,
            all(
                override.get(case, {}).get(k, p.get(k)) is not None
                for case, p in config["scenarios"].items()
            ),
        )
    datasets = {"daily_prices", "financial_ratios"}
    if not bank_eps and path in ("internal", "pe_ttm", "historical_pe"):
        datasets.update(inputs)
    if path in ("reviewed_annual", "unreviewed_annual"):
        datasets.update(
            (
                "annual_filings",
                "cash_flow_statements",
                "income_statements",
                "balance_sheets",
            )
        )
    elif path == "reviewed_quarter":
        datasets.update(
            ("quarterly_filings", "cash_details", "income_details", "balance_details")
        )
    if m == "forward_pe":
        datasets.add("earnings_forecasts")
    if company["type"] == "bank":
        datasets.add("quarterly_filings")
    if m in ("ddm", "dividend_reference"):
        datasets.add("dividends")
    diagnostics = {}
    for dataset in sorted(datasets):
        info = health.get(dataset, {})
        error = info.get("error", "")
        cause = None
        if info.get("review_status") == "NOT_REVIEWED":
            cause = "尚未复核"
        elif info.get("network_status") == "FAILED":
            cause = "网络失败"
        elif info.get("schema_status") == "INVALID":
            cause = "结构校验失败"
        elif info.get("schema_gap"):
            cause = "旧映射缺列，需核对原始响应"
        elif info.get("missing_fields") or "API_EMPTY" in error:
            cause = "接口未返回所需值"
        elif info.get("status") == "FIELD_MISSING" and not info.get("missing_fields"):
            cause = "历史采集曾缺字段"
        elif info.get("status") not in ("FRESH", None):
            cause = info.get("status")
        if cause:
            diagnostics[dataset] = dict(
                cause=cause,
                period=info.get("period"),
                retained=info.get("retained", False),
            )
    revisions = blockers(m, path, periods, health)
    if revisions:
        reasons.append("财报修订待核 " + "、".join(revisions))
    if m == "ddm" and "scenarios.parent_verified" in missing:
        reasons.append("母公司支付能力未核实")
    reason = " · ".join(
        conflicts + reasons + (["缺少 " + ", ".join(missing)] if missing else [])
    )
    return dict(
        path=path,
        share_event=bridge,
        diagnostics=diagnostics,
        required_fields=required,
        missing_required_fields=missing,
        missing_optional_fields=optional,
        source_conflicts=conflicts,
        revision_blockers=revisions,
        data_periods=periods,
        blocking_reason=reason,
        confidence="NONE",
        status="BLOCKED",
        evidence="CONFLICT" if conflicts else "INSUFFICIENT",
    )
