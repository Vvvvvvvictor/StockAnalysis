"""One field catalogue for the period matrix, exports and health explanations."""

from .bank import TABLES
from .completeness import CORE, requirements
from .providers import FIELDS, statement_fields

LABELS = {
    "balance_details": "固定资产 开发支出 其他权益工具 应付股利 商誉 少数股东权益 归母权益 流动资产合计 流动负债合计 短期借款 长期借款 应付债券 租赁负债 一年内到期非流动负债 应收票据 应收票据及账款 预付款项 合同负债 应付账款 其他应付款 其他应付款合计 交易性金融资产 交易性金融资产（东财另列） 长期股权投资 使用权资产 优先股 永续债 实收资本或股本 贷款及垫款净额 应付票据 预收款项 合同资产 应收款项融资 其他非流动金融资产 其他非流动资产 其他权益工具投资 债权投资 其他债权投资 其他流动资产 其他流动负债 衍生金融资产",
    "income_details": "净利润 少数股东损益 利息费用 利息收入 研发费用 营业成本 销售费用 管理费用 财务费用 税金及附加 信用减值收益 资产减值收益 信用减值损失 资产减值损失 投资收益 联营合营投资收益 公允价值变动收益 资产处置收益 其他收益 营业外收入 营业外支出",
    "cash_details": "固定资产折旧 无形资产摊销 长期待摊摊销 使用权资产摊销 职工付现 期末现金及等价物 期初现金及等价物 借款收现 偿债付现 子公司向少数股东分红 投资收益收现 销售收现 采购付现 税费付现 其他经营收现 其他经营付现 税费返还 资产减值准备 存货减少 经营应收减少 经营应付增加 投资损失 公允价值变动损失 处置长期资产损失 递延所得税资产减少 递延所得税负债增加 其他调节项 分红及利息付现 其他筹资付现 汇率影响 现金及等价物净增加 固定资产折旧及油气生物资产折耗 投资性房地产折摊",
    "financial_ratios": "投入资本回报率 基本每股收益 扣非每股收益 每股净资产 营业总收入 毛利 归母净利润 扣非归母净利润 加权净资产收益率 总资产收益率 销售净利率 销售毛利率 流动比率 资产负债率 总股数 利息保障倍数 不良贷款余额",
    "balance_sheets": "资产总额 负债合计 权益合计 货币资金 应收账款 存货",
    "income_statements": "行业代码 行业名称 营业总收入 营业利润 归母净利润 扣非归母净利润 利润总额 所得税费用",
    "cash_flow_statements": "经营现金流净额 筹资现金流净额 投资现金流净额 购建长期资产付现",
    "dividends": "每十股税前派息 除息日 分红股本 分配进度",
}
FIELD_NAMES = {
    k: label
    for ds, t in LABELS.items()
    for k, label in zip(FIELDS[ds].split(), t.split(), strict=True)
}
BANK_NAMES = {
    k: label for group in TABLES.values() for k, (label, source) in group.items()
}
FIELD_NAMES.update(
    {
        source: label
        for group in TABLES.values()
        for label, source in group.values()
        if source
    }
)
DERIVED = dict(
    fcf="自由现金流",
    fcf_quarter="单季自由现金流",
    fcf_ttm="滚动自由现金流",
    fcff_ttm="滚动企业自由现金流",
    fcfe_ttm="滚动股权自由现金流",
    net_debt="净债务",
    capital="投入资本",
    nopat="税后经营利润",
    roic_ttm="滚动投入资本回报率",
    roe_ttm="滚动净资产收益率",
    eps_ttm="滚动每股收益",
    current_share_eps_ttm="当前股本滚动每股收益",
    interest_coverage="利息保障倍数",
    current_ratio="流动比率",
    net_borrowing_cash="借款净流入",
    operating_margin="营业利润率",
    cash_conversion="现金转化率",
    nonrecurring="非经常损益",
    reported_earnings_ttm="滚动归母利润",
    statutory_adjusted_earnings_ttm="滚动扣非归母",
    normalized_operating_earnings_ttm="滚动正常化利润",
    adjusted_earnings_ttm="滚动调整后利润",
    core_margin_ttm="滚动经营贡献率",
)
for field in ("TOTALOPERATEREVE", "PARENTNETPROFIT", "NETCASH_OPERATE", "KCFJCXSYJLR"):
    for suffix, name in [
        ("_quarter", "单季"),
        ("_ttm", "滚动"),
        ("_cagr3", "三年复合增速"),
        ("_cagr5", "五年复合增速"),
    ]:
        if "cagr" in suffix and field not in ("TOTALOPERATEREVE", "PARENTNETPROFIT"):
            continue
        DERIVED[field + suffix] = FIELD_NAMES[field] + name
FIELD_NAMES.update(DERIVED)
FIELD_NAMES.update(BANK_NAMES)
FIELD_NAMES.update(
    GROSSLOANS="贷款总额",
    TOTALDEPOSITS="客户存款",
    NONPERLOAN="不良贷款率",
    BLDKBBL="拨备覆盖率",
    HXYJBCZL="核心一级资本充足率",
    FIRST_ADEQUACY_RATIO="一级资本充足率",
    NEWCAPITALADER="资本充足率",
    NET_INTEREST_MARGIN="净息差",
    NET_INTEREST_SPREAD="净利差",
    REVENUE_RATIO="成本收入比",
)


def gap(r, k):
    if k in DERIVED:
        for suffix in ("_quarter", "_ttm", ""):
            if k == "fcf" + suffix:
                if r.get("NETCASH_OPERATE" + suffix) is None:
                    return "经营现金流缺期"
                if r.get("CONSTRUCT_LONG_ASSET" + suffix) is None:
                    return "购建支出缺期"
        if k == "roic_ttm":
            return "投入资本两端或税后经营利润不足"
        if k == "nopat":
            return "税前利润、利息或有效税率待核"
        if k == "roe_ttm":
            return "滚动归母或两端归母权益不足"
        if k == "current_ratio":
            return "流动资产或流动负债不足"
        if k == "net_borrowing_cash":
            return "借款收现或偿债付现不足"
        if k == "interest_coverage":
            return "税前利润或正利息费用不足"
        if k == "cash_conversion":
            return "经营现金或净利润不足"
        if k == "current_share_eps_ttm":
            return "滚动利润或普通股口径待核"
        if k in ("fcff_ttm", "fcfe_ttm"):
            return "现金流桥接待核"
        if k in ("net_debt", "capital"):
            return "债务明细或现金不足"
        if k == "eps_ttm":
            return "股本或同期每股收益待核"
        if "cagr" in k:
            return "同期正值不足"
        if k.endswith("_quarter"):
            return "相邻季度累计数不足"
        if k.endswith("_ttm"):
            return "滚动期间或调整依据不足"
        return "派生输入或分母不足"
    if k in r.get("absent_fields", []):
        return "东财未返回此列"
    if k not in r:
        return "东财该期未入列"
    return "东财该项为空"


def matrix(x):
    kind = x["company"]["type"]
    metrics = {r["period"]: r for r in x["financial_metrics"]}
    periods = list(metrics)
    for ds in [*CORE, "derived"] + (["bank"] if kind == "bank" else []):
        direct = ds in CORE
        records = (
            {r["period"]: r for r in x["financial_statements"][ds]}
            if direct
            else metrics
        )
        keys = (
            statement_fields(ds, kind)
            if direct
            else DERIVED
            if ds == "derived"
            else BANK_NAMES
        )
        for k in keys:
            cells = []
            for d in periods:
                row = records.get(d, {})
                if direct and k in requirements(ds, kind, d)[1]:
                    reason = "特殊报表口径"
                elif ds == "bank":
                    reason = row.get("bank_na", {}).get(k, "银行补充披露待核")
                    row = row.get("bank", {})
                elif not row:
                    reason = "该期无入库记录"
                else:
                    reason = gap(row, k)
                cells.append((d, row.get(k), reason if row.get(k) is None else ""))
            yield ds, k, cells


def field_page(env, folder, x):
    (folder / "fields.html").write_text(
        env.get_template("fields.html").render(
            x=x, matrix=matrix(x), labels=FIELD_NAMES
        )
    )


# Each rule is a label and a description of the inputs actually required by screen.inputs.
SCREEN = {
    "gross": ("毛利率中位数", "五个年度毛利率"),
    "net": ("净利率中位数", "五年合并净利润和营收"),
    "roic": ("投入资本回报率中位数", "东财五个年度投入资本回报率"),
    "roe": ("净资产收益率中位数", "五个年度加权净资产收益率"),
    "capex_sales": ("购建支出占营收比", "五年购建支出和营收"),
    "capex_cfo": ("购建支出占经营现金流比", "五年购建支出和经营现金流合计"),
    "conversion": ("经营现金流与净利润比", "五年经营现金流和净利润合计"),
    "fcf_years": ("自由现金流为正的年数", "五年经营现金流与购建支出"),
    "leverage": (
        "净债务与息税折旧摊销前利润比",
        "最近年报净债务、利润总额、利息和四项折旧摊销",
    ),
    "goodwill": ("商誉与权益比", "期末商誉和总权益"),
    "profitable_years": ("归母盈利年数", "五年归母净利润"),
    "positive_quarters": ("扣非盈利季度数", "最近四季扣非归母利润"),
    "fixed_intensity": ("固定资产占比", "期末固定资产和总资产"),
    "capital": ("投入资本（元）", "权益及净债务明细"),
    "goodwill_adjusted_roic": (
        "扣除商誉后投入资本回报率",
        "税后经营利润、两端投入资本与商誉",
    ),
    "development_intensity": ("开发支出占比", "期末开发支出和总资产"),
    "maintenance_capex": ("维持性资本开支（元）", "独立披露的维持性购建支出"),
    "employee_intensity": ("职工付现占营收比", "五年职工付现和营收"),
    "cfo_volatility": ("现金转化率波动", "五年经营现金流和净利润"),
    "margin_volatility": ("营业利润率波动", "五年营业利润和营收"),
    "growth_volatility": ("营收增速波动", "五个年度营收同比"),
    "incremental_roic": ("增量投入资本回报率", "五年首尾税后经营利润及投入资本差额"),
    "cash": ("现金及等价物（元）", "现金流量表期末余额"),
}
