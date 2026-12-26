"""Only independently validated inputs and methods can qualify for ranking."""

from .models import VERSION, discounted


def qualify(models, reviews, version, at, research):
    for key, v in models.items():
        ready = v["readiness"]
        reason = v.get("reason", "")
        if v["cases"]:
            review = reviews.get(key, {})
            passed = (
                key != "pe_ttm"
                and review.get("version") == VERSION
                and review.get("parameter_version") == version
                and review.get("period") == ready["data_periods"].get("latest")
                and review.get("reviewed_at")
                and review["reviewed_at"] <= at[:10]
                and review.get("source")
                and review.get("reviewer")
                and review.get("status") == "VALIDATED"
                and review.get("forecast_validation") == "VALIDATED"
                and research["validation"]["status"] in ("UNVERIFIED", "VALIDATED")
                and review.get("symbol")
                in research["validation"].get("company_error", {})
                and review.get("symbol") == research.get("symbol")
                and research["validation"].get("n", 0) > 0
                and review.get("walk_forward_report")
                and not any(
                    e["review_status"] in ("PENDING_REVIEW", "DETECTED")
                    for e in research["events"]
                )
            )
            if passed:
                ready.update(
                    confidence="VALIDATED", validation_status="VALIDATED", review=review
                )
            grade = (
                (
                    "B"
                    if ready.get("path") == "internal"
                    or v["cases"]["BASE_CASE"]["inputs"].get("adjustments")
                    else "A"
                )
                if passed
                else "C"
            )
            state = "正常估值可用" if passed else "条件估值可用 · 模型未通过验证"
        else:
            grade = "D"
            if not v["applicable"]:
                state = "模型不适用"
            elif "未触发" in reason:
                state = "无需回退"
            elif "待核" in reason or "未复核" in reason:
                state = "会计或口径待核验"
            elif ready["missing_required_fields"]:
                state = "财务或模型输入缺失"
            else:
                state = "盈利预测不足或模型验证未通过"
        v.update(grade=grade, state=state, rank_eligible=grade in ("A", "B"))


def implied(quote, config, q, c):
    price = quote.get("price")
    if (
        not price
        or price <= 0
        or q["daily_prices"]["status"] != "FRESH"
        or quote.get("currency") != "CNY"
    ):
        return dict(reason="行情缺失或过期")
    out = {}
    for case, p in config["scenarios"].items():
        item = out[case] = dict(
            pe=p.get("pe"), ke=p.get("ke"), g=p.get("g"), growth=p.get("growth")
        )
        if p.get("pe") and p["pe"] > 0:
            item["eps"] = price / p["pe"]
        if c["type"] not in ("bank", "broker", "insurance") and None not in (
            p.get("ke"),
            p.get("g"),
            p.get("growth"),
        ):
            try:
                item["fcfe_per_share"] = (
                    price / discounted(1, p["ke"], p["g"], [p["growth"]] * 5)["total"]
                )
            except ValueError:
                item["reason"] = "折现参数不合法"
    return out
