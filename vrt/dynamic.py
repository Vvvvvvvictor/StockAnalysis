"""Unapproved research scenarios. Never participate in model selection.
Unified layered parameters, independent EV/EBIT anchors, strict SOTP closure,
cross-model comparison, and exact stepwise attribution."""

import math
from collections import defaultdict

from .industry import positive
from .operating import number

# Only override a parent's sector for a distinct activity with real disclosure evidence.
BUSINESS = {
    "商业及工业解决方案": "工业设备",
    "商业及工业解决方案-楼宇科技": "工业设备",
    "商业及工业解决方案-机器人与自动化": "工业自动化",
    "商业及工业解决方案-工业技术": "工业设备",
    "商业及工业解决方案-其他业务": "工业设备",
    "机器人业务": "工业自动化",
    "汽车电子业务": "汽车电子",
    "新能源汽车动力系统": "汽车电子",
    "电子及其他产品": "电子制造与AI服务器",
    "储能电池系统": "动力电池",
    "储能系统及元件类业务": "光伏逆变器与储能",
    "新能源及储能业务": "光伏逆变器与储能",
    "医美": "医美",
    "体外诊断类产品": "医疗耗材及诊断",
    "商业": "医药流通",
    "商业销售收入": "医药流通",
    "药品、器械批发及零售": "医药流通",
    "西药": "成熟化学制药",
    "广告及互联网推广服务": "广告媒体",
    "工业互联网及智能制造": "工业自动化",
}


def dcf(nopat, roic, wacc, terminal, growth, decay, years):
    if not all(map(number, (nopat, roic, wacc, terminal, growth, decay))) or not (
        nopat > 0 and roic > 0 and -1 < terminal < min(roic, wacc)
    ):
        return None
    ev = 0.0
    for t in range(1, years + 1):
        g = terminal + (growth - terminal) * decay ** (t - 1)
        nopat *= 1 + g
        ev += nopat * (1 - g / roic) / (1 + wacc) ** t
    return (
        ev
        + nopat
        * (1 + terminal)
        * (1 - terminal / roic)
        / (wacc - terminal)
        / (1 + wacc) ** years
    )


def implied_growth_dcf(target_ev, nopat, roic, wacc, terminal, decay, years):
    """Reverse DCF: solve for initial growth g0 such that dcf(...) == target_ev."""
    if not (
        positive(target_ev)
        and positive(nopat)
        and positive(roic)
        and positive(wacc)
        and roic > terminal >= 0
        and wacc > terminal
    ):
        return None
    lo, hi = -0.3, 1.0
    v_lo = dcf(nopat, roic, wacc, terminal, lo, decay, years)
    v_hi = dcf(nopat, roic, wacc, terminal, hi, decay, years)
    if v_lo is None or v_hi is None or target_ev < v_lo or target_ev > v_hi:
        return None
    for _ in range(45):
        mid = 0.5 * (lo + hi)
        v = dcf(nopat, roic, wacc, terminal, mid, decay, years)
        if v is None:
            return None
        if v < target_ev:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def deviation_flag(pct):
    if not number(pct):
        return None
    a = abs(pct)
    if a > 1.0:
        return "重大差异 (>100%)"
    if a > 0.5:
        return "显著差异 (>50%)"
    if a > 0.2:
        return "中度差异 (>20%)"
    return "基本一致 (≤20%)"


def multiple(cfg, sector, fits, roe, growth):
    """Return market-fit & independent EV anchor diagnostics.
    IMPORTANT: Never derive EV/EBIT by scaling p[8] * pe / p[1]."""
    p = cfg["parameters"][sector]
    board = cfg["boards"][sector]
    f = fits.get(board)
    manual_pe = p[1]
    manual_ev = p[8] if len(p) > 8 else None
    manual_ebitda = p[9] if len(p) > 9 else None
    if not f:
        return {
            "normal": manual_pe,
            "trend": 0.0,
            "individual": 0.0,
            "pe": manual_pe,
            "pe_anchor": manual_pe,
            "pe_shrunk": manual_pe,
            "pe_unshrunk": manual_pe,
            "pe_mcap_w": manual_pe,
            "pe_earn_w": manual_pe,
            "pe_agg_incl_loss": None,
            "pe_legacy_proxy": manual_pe,
            "ev": manual_ev,
            "ev_ebitda": manual_ebitda,
            "ev_obs": None,
            "ev_legacy_proxy": manual_ev,
            "ev_source": "原行业独立锚点 (人工回退)",
            "trend_guarded": False,
            "source": "人工回退",
        }
    # Use unshrunk industry coefficients when available; fall back to shrunk for compat dicts.
    raw_params = f.get("params_unshrunk", f["params"])
    a_u, b_u, c_u = raw_params["huber"]
    a_s, b_s, c_s = f["params"]["huber"]
    base_roe = f["roe"]
    base_g = f["growth"]
    normal_u = math.exp(a_u + b_u * base_roe + c_u * base_g)
    normal_s = math.exp(a_s + b_s * base_roe + c_s * base_g)
    change = f["trend"]["3"] or 0.0
    r = max(-0.5, min(0.5, roe)) if number(roe) else base_roe

    # Legacy shrunk calculation kept strictly for transparent attribution diagnostics.
    trend_s = normal_s * math.expm1(c_s * change)
    residual_s = (max(-1.0, min(1.0, growth)) - base_g - change) if number(growth) else 0.0
    indiv_s = (normal_s + trend_s) * math.expm1(b_s * (r - base_roe) + c_s * residual_s)
    pe_legacy = normal_s + trend_s + indiv_s

    # Guard: negative growth slope must NOT raise valuation when sector growth declines.
    trend_guarded = c_u < 0
    if trend_guarded:
        trend_u = 0.0
        residual_u = (max(-1.0, min(1.0, growth)) - base_g) if number(growth) else 0.0
        indiv_u = normal_u * math.expm1(b_u * (r - base_roe))
        pe_u = normal_u + indiv_u
    else:
        trend_u = normal_u * math.expm1(c_u * change)
        residual_u = (max(-1.0, min(1.0, growth)) - base_g - change) if number(growth) else 0.0
        indiv_u = (normal_u + trend_u) * math.expm1(b_u * (r - base_roe) + c_u * residual_u)
        pe_u = normal_u + trend_u + indiv_u

    ev_legacy = manual_ev * pe_legacy / manual_pe if (manual_ev and manual_pe) else None
    ev_obs = f.get("ev_ebit_obs")
    return {
        "normal": normal_u,
        "trend": trend_u,
        "individual": indiv_u,
        "pe": pe_u,
        "pe_anchor": manual_pe,
        "pe_shrunk": normal_s,
        "pe_unshrunk": normal_u,
        "pe_mcap_w": f.get("pe_mcap_w", normal_u),
        "pe_earn_w": f.get("pe_earn_w", normal_u),
        "pe_agg_incl_loss": f.get("pe_agg_incl_loss"),
        "pe_agg_pos_only": f.get("pe_agg_pos_only"),
        "pe_legacy_proxy": pe_legacy,
        "shrink_delta_pe": normal_s - normal_u,
        # Independent EV/EBIT anchor: NEVER derived via p[8] * pe / p[1]
        "ev": manual_ev,
        "ev_ebitda": manual_ebitda,
        "ev_obs": ev_obs,
        "ev_obs_n": f.get("ev_ebit_obs_n", 0),
        "ev_legacy_proxy": ev_legacy,
        "ev_source": (
            f"{board} · 原行业独立 EV/EBIT 锚点 (未按 PE 比例缩放"
            + (f"；样本观测中位 {ev_obs:.1f}x" if number(ev_obs) else "")
            + ")"
        ),
        "trend_guarded": trend_guarded,
        "source": board
        + (
            " · 独立行业拟合 (已禁用负增长反向趋势修正)"
            if trend_guarded
            else " · 独立行业拟合 (EV 独立锚定)"
        ),
    }


def _drill_subsegments(all_rows, items):
    """Replace a parent row with disclosed '其中:<parent>-<child>' rows ONLY when
    they reconcile within 1% of the parent revenue and share complete gross profit."""
    children_by_parent = defaultdict(list)
    for row in all_rows:
        name = row.get("ITEM_NAME", "")
        if name.startswith("其中:") and "-" in name:
            body = name[3:]
            parent, child = body.split("-", 1)
            children_by_parent[parent].append((f"{parent}-{child}", row))
    if not children_by_parent:
        return items
    out = []
    for item in items:
        pname = item["ITEM_NAME"]
        subs = children_by_parent.get(pname)
        if not subs or len(subs) < 2:
            out.append(item)
            continue
        p_rev = item.get("MAIN_BUSINESS_INCOME")
        s_rev = sum(r.get("MAIN_BUSINESS_INCOME") or 0 for _, r in subs)
        if (
            positive(p_rev)
            and all(number(r.get("MAIN_BUSINESS_INCOME")) for _, r in subs)
            and all(number(r.get("MAIN_BUSINESS_RPOFIT")) for _, r in subs)
            and abs(s_rev / p_rev - 1.0) <= 0.01
        ):
            for label, r in subs:
                nr = dict(r)
                nr["ITEM_NAME"] = label
                nr["_drilled_from"] = pname
                out.append(nr)
        else:
            out.append(item)
    return out


def breakdown(rows, financials):
    by = defaultdict(list)
    all_by = defaultdict(list)
    for row in rows:
        period = row["REPORT_DATE"][:10]
        if period in financials and row["MAINOP_TYPE"] in ("1", "2"):
            all_by[period, row["MAINOP_TYPE"]].append(row)
            if not row["ITEM_NAME"].startswith(("其中", "小计", "合计")):
                by[period, row["MAINOP_TYPE"]].append(row)
    for period, kind in sorted(by, reverse=True):
        items = by[period, kind]
        revenue = financials[period].get("TOTALOPERATEREVE")
        if not positive(revenue) or not all(
            number(i["MAIN_BUSINESS_INCOME"]) for i in items
        ):
            continue
        gap = sum(i["MAIN_BUSINESS_INCOME"] for i in items) / revenue - 1
        if abs(gap) > 0.03 or len({i["ITEM_NAME"] for i in items}) != len(items):
            continue
        items = _drill_subsegments(all_by[period, kind], items)
        previous = by.get((str(int(period[:4]) - 1) + period[4:], kind), [])
        prior = {r["ITEM_NAME"]: r["MAIN_BUSINESS_INCOME"] for r in previous}
        # Also map prior sub-segments if present
        for r in all_by.get((str(int(period[:4]) - 1) + period[4:], kind), []):
            name = r.get("ITEM_NAME", "")
            if name.startswith("其中:") and "-" in name:
                prior[name[3:]] = r["MAIN_BUSINESS_INCOME"]
        return period, gap, items, prior
    return None, None, [], {}


def allocate(items, prior, core):
    sales = sum(i["MAIN_BUSINESS_INCOME"] for i in items)
    gross = [i["MAIN_BUSINESS_RPOFIT"] for i in items]
    complete = all(map(number, gross)) and sum(gross) > 0
    # Partial gross profit: if missing items represent <= 5% of positive revenue, estimate
    # their gross profit at the weighted average gross margin of disclosed segments.
    pos_sales = sum(i["MAIN_BUSINESS_INCOME"] for i in items if (i["MAIN_BUSINESS_INCOME"] or 0) > 0)
    known_pairs = [
        (i["MAIN_BUSINESS_INCOME"], g)
        for i, g in zip(items, gross)
        if number(g) and number(i["MAIN_BUSINESS_INCOME"])
    ]
    missing_sales = sum(
        abs(i["MAIN_BUSINESS_INCOME"])
        for i, g in zip(items, gross)
        if not number(g) and number(i["MAIN_BUSINESS_INCOME"])
    )
    partial_ok = (
        not complete
        and len(known_pairs) >= 2
        and positive(pos_sales)
        and missing_sales / pos_sales <= 0.05
        and sum(g for _, g in known_pairs) > 0
    )
    if partial_ok:
        known_sales_sum = sum(s for s, _ in known_pairs)
        avg_gm = sum(g for _, g in known_pairs) / known_sales_sum if known_sales_sum > 0 else 0.0
        est_gross = [g if number(g) else i["MAIN_BUSINESS_INCOME"] * avg_gm for i, g in zip(items, gross)]
        est_sum = sum(est_gross)
    else:
        est_gross = None
        est_sum = None

    for idx, (i, g) in enumerate(zip(items, gross)):
        name = i["ITEM_NAME"]
        revenue = i["MAIN_BUSINESS_INCOME"]
        weight = revenue / sales if sales else 0.0
        profit = None
        method = "缺可用毛利，按收入分摊"
        if complete:
            method = "按毛利贡献分摊合并差额"
            if number(core):
                profit = core * g / sum(gross)
        elif partial_ok and est_sum and est_sum > 0:
            method = (
                "按毛利贡献（极小缺项按均值估算）"
                if not number(g)
                else "按毛利贡献分摊合并差额"
            )
            if number(core):
                profit = core * est_gross[idx] / est_sum
        elif number(core):
            profit = core * weight
        yield {
            "name": name,
            "sales": revenue,
            "cost": i["MAIN_BUSINESS_COST"],
            "gross": g,
            "weight": weight,
            "growth": revenue / prior[name] - 1 if positive(prior.get(name)) else None,
            "method": method,
            "profit": profit,
            "share": profit / core if profit is not None and core else None,
        }


def build_attribution(anchor_pe_val, anchor_ev_val, sotp_base, legacy_base, core, bridge, shares, parts, whole_m, factor):
    """Exact stepwise reconciliation: start + sum(deltas) == end."""
    steps_to_new = []
    if all(number(v) for v in (anchor_pe_val, sotp_base)) and positive(shares) and positive(core):
        s0 = anchor_pe_val
        s1 = anchor_ev_val if number(anchor_ev_val) else s0
        steps_to_new.append({
            "step": "盈利期限、PE→EV/EBIT 口径及资本桥",
            "from": s0,
            "to": s1,
            "delta": s1 - s0,
        })
        mix_delta = sotp_base - s1
        steps_to_new.append({
            "step": "分业务结构拆分与独立行业锚点",
            "from": s1,
            "to": sotp_base,
            "delta": mix_delta,
        })
    steps_to_legacy = []
    if all(number(v) for v in (anchor_pe_val, legacy_base)) and positive(shares) and positive(core):
        s0 = anchor_pe_val
        s1 = anchor_ev_val if number(anchor_ev_val) else s0
        steps_to_legacy.append({
            "step": "盈利期限、PE→EV/EBIT 口径及资本桥",
            "from": s0,
            "to": s1,
            "delta": s1 - s0,
        })
        s2 = sotp_base if number(sotp_base) else s1
        steps_to_legacy.append({
            "step": "分业务结构拆分（独立行业 EV/EBIT 锚点）",
            "from": s1,
            "to": s2,
            "delta": s2 - s1,
        })
        # Decompose legacy inflation into: shrinkage + unshrunk vs manual + trend/individual
        ev_unshrunk_equiv = (
            sum(
                (i["profit"] or 0) * (i["ev"] * i["pe_unshrunk"] / i["pe_anchor"])
                for i in parts
                if i.get("pe_anchor")
            )
            + bridge
        ) / shares
        ev_shrunk_equiv = (
            sum(
                (i["profit"] or 0) * (i["ev"] * i["pe_shrunk"] / i["pe_anchor"])
                for i in parts
                if i.get("pe_anchor")
            )
            + bridge
        ) / shares
        steps_to_legacy.append({
            "step": "取消前：独立行业拟合 PE 相对人工锚点缩放 EV",
            "from": s2,
            "to": ev_unshrunk_equiv,
            "delta": ev_unshrunk_equiv - s2,
        })
        steps_to_legacy.append({
            "step": "取消前：全市场参数收缩 n/(n+20) 影响",
            "from": ev_unshrunk_equiv,
            "to": ev_shrunk_equiv,
            "delta": ev_shrunk_equiv - ev_unshrunk_equiv,
        })
        steps_to_legacy.append({
            "step": "取消前：趋势及个体回归修正（含反向增长）",
            "from": ev_shrunk_equiv,
            "to": legacy_base,
            "delta": legacy_base - ev_shrunk_equiv,
        })
    return {
        "to_new": {
            "start": anchor_pe_val,
            "end": sotp_base,
            "total_delta": (sotp_base - anchor_pe_val) if (number(sotp_base) and number(anchor_pe_val)) else None,
            "steps": steps_to_new,
            "residual": (
                (anchor_pe_val + sum(s["delta"] for s in steps_to_new) - sotp_base)
                if steps_to_new
                else None
            ),
        },
        "to_legacy": {
            "start": anchor_pe_val,
            "end": legacy_base,
            "total_delta": (legacy_base - anchor_pe_val) if (number(legacy_base) and number(anchor_pe_val)) else None,
            "steps": steps_to_legacy,
            "residual": (
                (anchor_pe_val + sum(s["delta"] for s in steps_to_legacy) - legacy_base)
                if steps_to_legacy
                else None
            ),
        },
    }


def research(x, op, cfg, fit, source):
    study = x["industry_research"]
    sector = study["sector"]
    a = op["latest"]
    q = x["market_price"]
    price = q.get("price")
    day = x["generated_at"][:10]
    fits = fit["fits"] if fit and fit.get("asof", "9999") <= day else {}
    financials = {
        r["period"]: r
        for r in x["financial_metrics"]
        if (r.get("published") or "9999") <= day
    }
    last = financials.get(a.get("period"), {})
    roe = last.get("ROEJQ")
    if number(roe):
        roe *= 0.12 / int(last["period"][5:7])
    growth = last.get("TOTALOPERATEREVE_yoy")
    whole = multiple(cfg, sector, fits, roe, growth)
    p = cfg["parameters"][sector]
    model = study["models"][sector]
    shares = q.get("shares")
    if not positive(shares):
        shares = last.get("TOTAL_SHARE")
    bridge = (
        a["market"] - a["ev"]
        if number(a.get("market")) and number(a.get("ev"))
        else None
    )
    board = fits.get(cfg["boards"][sector], {})
    decay = board.get("decay", 0.5)
    ev = dcf(
        a.get("nopat"),
        a.get("roic"),
        model["wacc"],
        p[6],
        a.get("sales_growth"),
        decay,
        p[7],
    )
    intrinsic = (
        (ev + bridge) / shares if ev and number(bridge) and positive(shares) else None
    )
    if op["bank"]:
        intrinsic = model["cases"]["基本面 PE"]["values"][1]

    # Reverse DCF implied initial growth for current market cap
    rev_g_mkt = (
        implied_growth_dcf(a.get("ev"), a.get("nopat"), a.get("roic"), model["wacc"], p[6], decay, p[7])
        if (not op["bank"] and positive(a.get("ev")))
        else None
    )

    if source.get("date", "") > day:
        source = {}
    period, gap, items, prior = breakdown(source.get("rows", []), financials)
    core = None if op["bank"] else a.get("core")
    parts = list(allocate(items, prior, core))
    for part in parts:
        name = part["name"]
        anchor = BUSINESS.get(name, sector)
        if sector == "医药流通" and name == "制造业":
            anchor = "成熟化学制药"
        part.update(sector=anchor, mapped=name in BUSINESS or anchor != sector)
        m_info = multiple(cfg, anchor, fits, roe, part["growth"])
        part.update(m_info)
        if number(part["profit"]) and number(part["ev"]):
            part["value"] = part["profit"] * part["ev"]
            part["legacy_value"] = part["profit"] * (part["ev_legacy_proxy"] or part["ev"])
        else:
            part["value"] = None
            part["legacy_value"] = None

    reason = ""
    values = []
    legacy_values = []
    closure = None
    if op["bank"]:
        reason = "金融业务采用股权口径"
    elif len(parts) < 2:
        reason = "缺两项可对平的产品或业务"
    elif not (positive(core) and number(bridge) and positive(shares)):
        reason = "缺正核心 EBIT、资本桥或股数"
    else:
        total_ev = sum(i["value"] for i in parts if number(i["value"]))
        for i in parts:
            i["contribution"] = i["value"] / total_ev if (number(i["value"]) and total_ev) else None
        for j in range(3):
            value = bridge
            lval = bridge
            for i in parts:
                ratios = cfg["parameters"][i["sector"]]
                scale_j = ratios[j if (i["value"] or 0) >= 0 else 2 - j] / ratios[1]
                value += (i["value"] or 0) * scale_j
                lval += (i["legacy_value"] or 0) * scale_j
            values.append(value / shares)
            legacy_values.append(lval / shares)

        # SOTP Closure Test
        whole_anchor_ev = core * p[8] if number(p[8]) else None
        homo_ev = sum((i["profit"] or 0) * p[8] for i in parts) if number(p[8]) else None
        profit_sum = sum(i["profit"] or 0 for i in parts)
        closure = {
            "ev_sotp": total_ev,
            "ev_whole_anchor": whole_anchor_ev,
            "ev_homogeneous": homo_ev,
            "profit_sum": profit_sum,
            "profit_residual": profit_sum - core,
            "homogeneous_residual": (homo_ev - whole_anchor_ev) if (homo_ev is not None and whole_anchor_ev is not None) else None,
            "bridge_applied_once": True,
            "passed": (
                abs(profit_sum - core) <= max(1e-6 * abs(core), 1e-4)
                and (
                    homo_ev is None
                    or whole_anchor_ev is None
                    or abs(homo_ev - whole_anchor_ev) <= max(1e-6 * abs(whole_anchor_ev), 1e-4)
                )
            ),
        }
        if values[1] <= 0:
            reason = "分部合计股权非正"
            values = []

    # Fallback chain: 经校准分业务 -> 原行业参数分业务 -> 统一行业调整 -> 整公司基本面 -> 原 PE-TTM
    path = "SOTP (独立EV锚点)"
    if not values:
        adj_pe_base = model["cases"]["行业调整 PE"]["values"][1]
        if positive(adj_pe_base):
            path = "原行业调整 PE"
            values = model["cases"]["行业调整 PE"]["values"]
        elif positive(intrinsic):
            path = "整公司基本面"
            values = [None, intrinsic, None]
        elif positive(study["eps"]):
            path = "整公司行业 PE"
            values = [study["eps"] * whole["pe"] * v / p[1] for v in p[:3]]
        else:
            path = "原 PE-TTM"
            cases = x["valuation_models"].get("pe_ttm", {}).get("cases", {})
            values = [
                cases.get(k, {}).get("value")
                for k in ("BEAR_CASE", "BASE_CASE", "BULL_CASE")
            ]
            if not values[1]:
                path += " 不可用"
    residual = values[0] if number(values[0]) and values[0] < 0 else None
    if residual is not None:
        values[0] = 0

    # Cross-model comparison table & implied multiples
    anchor_pe_val = model["cases"]["行业调整 PE"]["values"][1]
    anchor_ev_val = model["cases"].get("核心 EBIT 倍数", {}).get("values", [None, None])[1]
    anchor_ebitda_val = model["cases"].get("核心 EBITDA 倍数", {}).get("values", [None, None])[1]
    fund_pe_val = model["cases"]["基本面 PE"]["values"][1]
    pettm_val = x["valuation_models"].get("pe_ttm", {}).get("cases", {}).get("BASE_CASE", {}).get("value")
    eps = study["eps"]
    sotp_base = values[1] if len(values) > 1 else None
    legacy_base = legacy_values[1] if len(legacy_values) > 1 else None

    def cmp_row(mid, label, cat, val, basis, status="研究参考", period_txt=None):
        pct = (val / anchor_pe_val - 1.0) if (number(val) and positive(anchor_pe_val)) else None
        return {
            "id": mid,
            "label": label,
            "category": cat,
            "value": val,
            "vs_anchor_pct": pct,
            "flag": deviation_flag(pct),
            "basis": basis,
            "status": status,
            "period": period_txt or a.get("period"),
        }

    comparison = [
        cmp_row("fund_pe", "基本面 PE (稳定期 Gordon)", "基本面合理", fund_pe_val, f"ROE/Ke/g={p[6]:.1%}", "经济约束"),
        cmp_row("dcf", "多阶段 DCF / 经营价值", "基本面合理", intrinsic, f"WACC={model['wacc']:.2%}" if number(model.get("wacc")) else "金融股权法", "基本面参考"),
        cmp_row("anchor_pe", "原行业调整 PE (过渡锚点)", "历史市场参考", anchor_pe_val, f"人工PE {p[1]}x × 质量 {study['factor']:.3f}" if number(study.get("factor")) else "人工PE", "过渡锚点"),
        cmp_row("unshrunk_pe", "独立行业拟合 PE (未收缩)", "历史市场参考", (eps * whole["pe_unshrunk"]) if positive(eps) else None, f"{cfg['boards'][sector]} unshrunk Huber", "未校准"),
        cmp_row("earn_w_pe", "正盈利加权行业 PE", "历史市场参考", (eps * whole["pe_earn_w"]) if positive(eps) else None, f"{cfg['boards'][sector]} 正盈利加权", "未校准"),
        cmp_row("agg_pe", "行业整体 PE (含亏损)", "历史市场参考", (eps * whole["pe_agg_incl_loss"]) if (positive(eps) and positive(whole.get("pe_agg_incl_loss"))) else None, f"{cfg['boards'][sector]} 总市值/总盈利", "描述统计"),
        cmp_row("anchor_ebit", "核心 EV/EBIT (独立锚点)", "历史市场参考", anchor_ev_val, f"EV/EBIT={p[8]}x" if number(p[8]) else "不适用", "过渡锚点"),
        cmp_row("anchor_ebitda", "核心 EV/EBITDA (独立锚点)", "历史市场参考", anchor_ebitda_val, f"EV/EBITDA={p[9]}x" if number(p[9]) else "不适用", "过渡锚点"),
        cmp_row("sotp_new", "修正后 SOTP (独立EV锚点)", "历史市场参考", sotp_base, path, "统一锚点"),
        cmp_row("sotp_legacy", "旧 SOTP (PE比例代理对照)", "历史市场参考", legacy_base, "已取消 ev=p[8]*pe/p[1]", "对照存档"),
        cmp_row("price", "当前收盘价", "当前市场", price, q.get("period") or "", "市场价格"),
        cmp_row("pettm", "原 PE-TTM 模型", "当前市场", pettm_val, "原估值系统", "现行模型"),
    ]

    implied_pe = (sotp_base / eps) if (positive(sotp_base) and positive(eps)) else None
    implied_ev_ebit = (
        (anchor_pe_val * shares - bridge) / core
        if (positive(anchor_pe_val) and positive(shares) and number(bridge) and positive(core))
        else None
    )

    attribution = build_attribution(
        anchor_pe_val, anchor_ev_val, sotp_base, legacy_base, core, bridge, shares, parts, whole, study.get("factor")
    ) if (not op["bank"] and parts) else None

    return {
        "shortfall": residual,
        "period": period,
        "gap": gap,
        "parts": parts,
        "values": values,
        "legacy_values": legacy_values,
        "path": path,
        "reason": reason,
        "whole": whole,
        "intrinsic": intrinsic,
        "reverse_implied_growth": rev_g_mkt,
        "bridge": bridge,
        "shares": shares,
        "source": source.get("date"),
        "asof": fit.get("asof") if fit else None,
        "decay": decay,
        "core": core,
        "closure": closure,
        "comparison": comparison,
        "implied_pe": implied_pe,
        "implied_ev_ebit": implied_ev_ebit,
        "attribution": attribution,
    }
