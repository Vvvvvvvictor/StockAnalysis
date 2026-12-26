"""Publish a small per-model ledger for comparison with the last live site."""

import re
from collections import Counter
from math import isclose, isfinite

from .completeness import CORE
from .models import FORMULA
from .registry import classify, selection, validate_pool
from .snapshot import model_rows
from .web import fmt, slug


def ledger(snapshots):
    counts = Counter(
        dict.fromkeys(
            "核心齐全 默认成功 至少一个成功 模型槽位 适用尝试 成功 不适用 数据缺失 配置错误 股本冲突 结构阻断 尚未复核".split(),
            0,
        )
    )
    successful = {}
    core = required = 0
    for x in snapshots:
        s = x["company"]["symbol"]
        q = x["data_quality"]
        a, b = [
            sum(q[k][key] for k in CORE) for key in ("core_available", "core_required")
        ]
        core += a
        required += b
        counts["核心齐全"] += a == b and b > 0
        counts["默认成功"] += bool(x["primary"])
        counts["默认可算"] += x["preferred_model"] in x["available_models"]
        counts[x.get("grade", "D")] += 1
        successful[s] = []
        for m, v in x["valuation_models"].items():
            counts["模型槽位"] += 1
            if v["status"] == "NOT_APPLICABLE":
                counts["不适用"] += 1
                continue
            counts["适用尝试"] += 1
            if v["status"] == "REFERENCE_ONLY":
                successful[s].append(m)
                counts["成功"] += 1
            else:
                reason = v.get("reason", "")
                counts["配置错误"] += v["status"] == "CONFIG_ERROR"
                counts["股本冲突"] += "股本变动待复核" in reason
                counts["结构阻断"] += "结构变化" in reason
                counts["尚未复核"] += any(
                    k in reason
                    for k in ("未复核", "未核实", "approval", "未经模型复核")
                )
                counts["数据缺失"] += bool(v["readiness"]["missing_required_fields"])
        counts["至少一个成功"] += bool(successful[s])
    return dict(
        counts=dict(counts), core=core, required=required, successful=successful
    )


def check_models(site, cfg, snapshots, home):
    validate_pool(cfg, FORMULA)
    for x in snapshots:
        s = x["company"]["symbol"]
        c = cfg["stocks"].get(s) or cfg["candidates"][s]
        models = x["valuation_models"]
        pref = selection(c, models)
        if models.keys() != FORMULA.keys() or any(
            x[k] != value for k, value in pref.items()
        ):
            raise ValueError(f"CONFIG_ERROR {s} registry/preference")
        h = x["valuation_history"][-1]
        primary = pref["primary"]
        if primary and (
            models[primary]["grade"] not in ("A", "B") or primary == "pe_ttm"
        ):
            raise ValueError(f"{s} unvalidated ranking")
        expected = models[primary]["cases"] if primary else {}
        base = expected.get("BASE_CASE", {})
        if (
            h["models"] != model_rows(models)
            or x["valuation_scenarios"] != expected
            or h["model"] != primary
            or h["base_value"] != base.get("value")
            or h["margin_of_safety"] != base.get("mos")
        ):
            raise ValueError(f"{s} primary mismatch")
        html = (site / "stocks" / slug(s) / "index.html").read_text()
        row = re.search(f'<tr data-watch="[01]" data-symbol="{s}".*?</tr>', home, re.S)[
            0
        ]
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if (
            cells[9:11] != [fmt(base.get("value")), fmt(base.get("mos"), True)]
            or (pref["preferred_model"] or "未指定") not in cells[11]
        ):
            raise ValueError(f"{s} homepage mismatch")
        _, eligible = classify(c, cfg["valuation_models"])
        for m, v in models.items():
            status = v["status"]
            if (
                v["unit"] != "CNY/share"
                or status
                not in {"NOT_APPLICABLE", "REFERENCE_ONLY", "INSUFFICIENT_DATA"}
                or (m in eligible) != v["applicable"]
                or (m in eligible) == (status == "NOT_APPLICABLE")
            ):
                raise ValueError(f"{s} {m} status/unit")
            row = re.search(f'<tr data-method="{m}">.*?</tr>', html, re.S)[0]
            if f"<td>{status}</td>" not in row:
                raise ValueError(f"{s} {m} display status")
            if status != "REFERENCE_ONLY":
                if (
                    v.get("cases")
                    or not v.get("reason")
                    or not v["readiness"]["blocking_reason"]
                ):
                    raise ValueError(f"{s} {m} unexplained")
                continue
            q = x["market_price"]
            if (
                q["currency"] != "CNY"
                or q["unit"] != "元/股"
                or not q["price"] > 0
                or v["readiness"]["status"] != "READY"
            ):
                raise ValueError(f"{s} {m} quote")
            values = []
            for key in ("BEAR_CASE", "BASE_CASE", "BULL_CASE"):
                case = v["cases"][key]
                value = case["value"]
                if not (
                    isfinite(value)
                    and value > 0
                    and isclose(case["mos"], 1 - q["price"] / value)
                    and isclose(case["upside"], value / q["price"] - 1)
                ):
                    raise ValueError(f"{s} {m} arithmetic")
                values.append(fmt(value))
            b = v["cases"]["BASE_CASE"]
            if re.findall(r"<td>(.*?)</td>", row)[2:7] != values + [
                fmt(b["mos"], True),
                fmt(b["upside"], True),
            ]:
                raise ValueError(f"{s} {m} display values")
