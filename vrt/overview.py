"""Homepage fields, in default export order. Values remain in source units."""
from .operating import div, shift, sub

# key, label, menu group, format
FIELDS = [
    ("name", "公司", "基础信息", ""),
    ("close", "收盘价", "基础信息", ""),
    ("base_value", "基准", "估值", ""),
    ("margin_of_safety", "安全边际", "估值", "%"),
    ("model", "模型", "估值", ""),
    ("pe_ttm", "滚动市盈率", "估值", "倍"),
    ("pb", "市净率", "估值", "倍"),
    ("period", "报告期", "基础信息", ""),
    ("TOTALOPERATEREVE", "营收（累计）", "基础信息", "元"),
    ("PARENTNETPROFIT", "归母净利润（累计）", "基础信息", "元"),
    ("ROEJQ", "净资产收益率 %", "盈利能力", ""),
    ("yield", "股息率", "估值", "%"),
    ("health", "行情", "基础信息", ""),
    ("bear_value", "悲观", "估值", ""),
    ("bull_value", "乐观", "估值", ""),
    ("delta_base_value", "基准变化", "估值", ""),
    ("forward", "预测市盈率", "估值", ""),
    ("total", "OP2 综合分", "评分", ""),
    ("symbol", "股票代码", "基础信息", ""),
    ("industry", "细分行业", "基础信息", ""),
    ("market", "市值", "基础信息", "元"),
    ("market_date", "行情日", "基础信息", ""),
    ("core_da_period", "折摊截止", "基础信息", ""),
    ("grade", "OP2 评级", "评分", ""),
    ("pool_rank", "研究池排名", "评分", ""),
    ("industry_rank", "行业排名", "评分", ""),
    ("industry_size", "行业样本", "评分", ""),
    ("quality", "经营质量", "评分", ""),
    ("relative", "行业竞争力", "评分", ""),
    ("absolute", "绝对经营质量", "评分", ""),
    ("safety", "财务安全", "评分", ""),
    ("growth", "成长稳定性", "评分", ""),
    ("price", "估值吸引力", "评分", ""),
    ("coverage", "数据覆盖率", "评分", "%"),
    ("fair_pe", "行业合理 PE", "估值", "倍"),
    ("fair", "行业合理价格", "估值", ""),
    ("percentile", "PE 分位（5年）", "估值", "%"),
    ("core", "Core EBIT", "经营价值", "元"),
    ("core_da", "Core EBITDA", "经营价值", "元"),
    ("nopat", "Core NOPAT", "经营价值", "元"),
    ("ev", "Operating EV", "经营价值", "元"),
    ("ebit_yield", "Core EBIT/EV", "经营价值", "%"),
    ("ebitda_yield", "Core EBITDA/EV", "经营价值", "%"),
    ("nopat_yield", "NOPAT/EV", "经营价值", "%"),
    ("fcff_yield", "FCFF/EV", "经营价值", "%"),
    ("fcf_yield", "FCF/市值", "经营价值", "%"),
    ("owner_yield", "所有者收益/市值", "经营价值", "%"),
    ("gross_margin", "毛利率", "盈利能力", "%"),
    ("net_margin", "净利率", "盈利能力", "%"),
    ("core_margin", "核心营业利润率", "盈利能力", "%"),
    ("roic", "ROIC", "盈利能力", "%"),
    ("incremental", "增量 ROIC", "盈利能力", "%"),
    ("NETCASH_OPERATE", "经营现金流", "现金流及负债", "元"),
    ("fcf", "自由现金流", "现金流及负债", "元"),
    ("conversion", "现金转化率", "现金流及负债", "%"),
    ("net", "净金融资产", "现金流及负债", "元"),
    ("net_cash", "净现金（货币资金减债务）", "现金流及负债", "元"),
    ("debt", "有息负债", "现金流及负债", "元"),
    ("net_leverage", "净债务/EBITDA", "现金流及负债", "倍"),
    ("interest_cover", "利息保障倍数", "现金流及负债", "倍"),
    ("CONSTRUCT_LONG_ASSET", "资本开支", "现金流及负债", "元"),
    ("nwc", "净营运资本", "现金流及负债", "元"),
    ("sales_growth", "营收同比", "成长性", "%"),
    ("core_growth", "核心利润同比", "成长性", "%"),
    ("fcf_growth", "自由现金流同比", "成长性", "%"),
    ("cagr", "营收三年复合增长率", "成长性", "%"),
    ("core_volatility", "核心利润率波动", "成长性", "%"),
    ("ebit", "EBIT", "经营价值", "元"),
    ("ebitda", "EBITDA", "经营价值", "元"),
    ("da", "折旧摊销", "经营价值", "元"),
    ("capital", "投入资本", "经营价值", "元"),
    ("average", "平均投入资本", "经营价值", "元"),
    ("fcff", "FCFF", "经营价值", "元"),
    ("owner", "所有者收益", "经营价值", "元"),
    ("ebit_multiple", "EV / Core EBIT", "估值", "倍"),
    ("ebitda_multiple", "EV / Core EBITDA", "估值", "倍"),
    ("nopat_multiple", "EV / NOPAT", "估值", "倍"),
    ("fcff_multiple", "EV / FCFF", "估值", "倍"),
    ("payout", "派息率估算", "现金流及负债", "%"),
    ("ccc", "现金转换周期", "现金流及负债", "天"),
    ("dso", "应收天数", "现金流及负债", "天"),
    ("dio", "存货天数", "现金流及负债", "天"),
    ("dpo", "应付天数", "现金流及负债", "天"),
    ("nwc_ratio", "营运资本率", "现金流及负债", "%"),
    ("contract_ratio", "合同负债收入比", "现金流及负债", "%"),
    ("ar_ratio", "应收收入比", "现金流及负债", "%"),
    ("net_ratio", "净金融资产率", "现金流及负债", "%"),
    ("capex_sales", "资本开支率", "现金流及负债", "%"),
    ("rd_return", "核心利润 / 研发费用", "盈利能力", "倍"),
    ("turnover", "资本周转率", "盈利能力", "倍"),
    ("core_da_margin", "核心 EBITDA 利润率", "盈利能力", "%"),
    ("nopat_margin", "NOPAT 利润率", "盈利能力", "%"),
    ("fcf_margin", "FCF 利润率", "盈利能力", "%"),
]


def values(x, op):
    q = x["market_price"]
    fin = next(iter(x["financial_metrics"]), {})
    a = op["latest"]
    study = x["industry_research"]
    sector = study["models"][study["sector"]]
    pe = sector["pe"]
    market = x["market_cap"]
    forward = x["valuation_models"]["forward_pe"]["cases"].get("BASE_CASE")
    previous = next(
        (r for r in op["rows"] if r["kind"] == a["kind"]
         and r["period"] == shift(a["period"], -12)), {}
    )
    sales = div(a.get("TOTAL_OPERATE_INCOME"), previous.get("TOTAL_OPERATE_INCOME"))
    windows = x["historical_valuation"].get("windows", [])
    return {
        **x["valuation_history"][-1], **a, **x["op2"],
        **{k: fin.get(k) for k in ("ROEJQ", "TOTALOPERATEREVE", "PARENTNETPROFIT", "period")},
        **{k: q.get(k) for k in ("pe_ttm", "pb", "yield")},
        "market": market,
        "market_date": q.get("period"),
        "close": q.get("price"),
        "health": x["data_quality"]["daily_prices"]["status"],
        "forward": div(q.get("price"), forward["forward_eps"]) if forward else None,
        "fair_pe": pe[1] if pe else None,
        "fair": sector["cases"]["行业调整 PE"]["values"][1],
        "percentile": next((r["percentile"] for r in windows
                            if r["metric"] == "peTTM" and r["window"] == "5Y"), None),
        "fcf_yield": div(a.get("fcf"), market),
        "owner_yield": div(a.get("owner"), market),
        "net_cash": sub(a.get("MONETARYFUNDS"), a.get("debt")),
        "cagr": sales ** (1 / 3) - 1 if sales and sales > 0 else None,
    }
