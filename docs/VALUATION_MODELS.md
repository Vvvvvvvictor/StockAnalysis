# 模型口径

所有货币量为人民币元，股本为股，价格为元/股。原始指标以来源字段为准，ROEJQ、ZZCJLL、XSMLL、XSJLL 为百分数，其余自算比率与配置利率为小数。参数固定时价格只影响安全边际、市场倍数和反向计算。总览固定原默认模型，失败时单列备选。

- 营业利润率 = OPERATE_PROFIT / TOTALOPERATEREVE。净利润 = TOTAL_PROFIT − INCOME_TAX。非经常损益估计 = PARENTNETPROFIT − KCFJCXSYJLR。负债权益比 = TOTAL_LIABILITIES / TOTAL_EQUITY。年内累计流量的 TTM = 当期 + 上年全年 − 上年同期。增长率 CAGR = (期末 / 同期起点)^(1/n) − 1，仅正数，n 取 1、3、5。
- 简单 FCF = NETCASH_OPERATE − CONSTRUCT_LONG_ASSET。现金转换率 = 经营现金流 / 净利润。FCF yield = 财年简单 FCF / 当前总市值，仅作为历史现金流相对现价的参考。不能将其无条件视为 FCFF 或 FCFE。分红每股 = PRETAX_BONUS_RMB / 10，估算总额乘 TOTAL_SHARES。股息率按过去 365 日除息记录除以股价。支付率按财年已除息每股之和 / EPS，覆盖率按 FCF / 已知分红额。
- Forward PE = 最近年报 EPSJB × (1 + growth) × pe，或显式 forward_eps × pe。Normalized PE 需人工提供覆盖完整周期的 cycle_eps。PB-ROE = BPS × (roe − g)/(ke − g)，roe 默认按最新年化 ROE 的 70% 与最近三年年度 ROE 中位数的 30% 估计。仅稳定回报和增长假设下可参考，资产质量需另审。历史 PB 分位从本地积累的收盘日计算。参考[估值课程资料](https://pages.stern.nyu.edu/adamodar/pdfiles/eqnotes/packetpg2spr13.pdf)。
- 现金流逐年乘 (1 + stages[i])，默认五年固定 growth。折现因子 (1 + r)^(-t)。TV = 最后现金流 × (1 + g)/(r − g) 或最后现金流 × exit_multiple。FCFF 折现率 wacc，权益价值 = 企业价值 − net_debt + non_operating − minority − dividends_payable。非经营资产须排除已冲减债务的现金。FCFE 用 ke，直接得到权益价值。权益价值除以 shares。Reverse DCF 保持折现率、期限、终值和桥接项固定，二分求所有显式年份同一现金流增长率，区间 −80% 至 100%，区间外 NO_SOLUTION。
- DDM 基于 ddm 每股股息与 ke，stages 为空数组时直接使用永续模型。至少三年有派息且 parent_verified 显式为 true，需人工提供支付能力证据。SOTP 汇总 parts 的 equity × stake，加 assets，扣 debt 及未含在持股折算内的 minority，乘 (1 − discount)，除股本。
- 安全边际 = 1 − 股价 / 模型价值。敏感性网格仅供临时研究。营收增长率 × 营业利润率网格计算上一财年收入 × (1 + 假设增长率) × 假设利润率，单位亿元，不能当作股价。
- 分别在 config/valuation_models.yaml 的 overrides → 股票代码 → 模型 → BEAR_CASE、BASE_CASE、BULL_CASE 配置字段，每组都要 source。FCFF 需 fcff、net_debt、non_operating、minority、dividends_payable。FCFE 需 fcfe。股本取行情并与财务指标核对。来源缺失或无法完成任一情景时不生成该模型结论。不得把示例假设当成事实。

## 已复核年报的 FCFF 参考情景（v1.1）

仅对显式选入且与年报摘要交叉检查通过的摘录启用。目前只有[长江电力 2025 年报](https://static.cninfo.com.cn/finalpage/2026-04-30/1225262036.PDF)。报告期末为估值基准日，第一期为下一完整年度。当前收盘价仅用于安全边际和固定五年期限的反推，未对期间滚动和分红除权调整。不能将结果当成当前时点的精确价值。原首选模型不变。

- 年报 PDF 第 88、191 页与[现金流量表准则](https://kjs.mof.gov.cn/zt/kjzzss/kuaijizhunzeshishi/200806/t20080618_46250.htm)对应。利息支付列在筹资活动，经营流量包含利息收现。用年报所得税费用 / 利润总额近似税率 t。FCFF 估计 = 经营现金流 − 购建长期资产支出 − 利息费用 × t − 经营活动利息收现 × (1 − t)。税盾按应计利息和当期有效税率估算，未逐笔核对可抵税额。未从经营现金流重复扣除筹资利息或投资活动中的投资收现。
- 资产负债调整以第 70、80–82、89 页为准。有息债务按年末合并披露亿元数换算。净债务 = 有息债务 − 现金等价物。独立加回债权投资、长期股权投资、其他权益工具投资、其他非流动金融资产的账面价值，减去少数权益账面值和年末应付股利。采用全部现金可抵债、投资可分离等假设，未评估必要营运现金、少数股权公允价值及潜在税费。
- NOPAT 估计 = (利润总额 + 利息费用 − 利息收入 − 投资收益) × (1 − t)。投入资本 = 合并权益 + 净债务 − 上述四项投资，取年初和年末平均值。ROIC = NOPAT / 平均投入资本。ROIC 差额采用配置基准 WACC。利息保障倍数 = (利润总额 + 利息费用) / 利息费用。上述简化口径尚未剔除全部非经常项目。
- 本次未给华特达因用账面少数权益直接替代公允价值，银行也不沿用实业模型。未配置年报复核时仍可提供独立、注明来源的完整手动模型输入。未获母公司现金可分配性和子公司实际上划证据，DDM 仍阻断。

## Phase 2 · v2.0 滚动基准与质量评分

- **累计流量 TTM 与单季拆分**：对收入、营业利润、净利润、归母、扣非、CFO、CapEx、利息费用/收入、利润总额、所得税、毛利及支付职工现金等流量科目使用 `TTM = 本期累计 + 上年全年 − 上年同期累计`；资产负债表为期末时点值，不累加。
- **EPS 口径区分**：`eps_ttm` 仅在滚动窗口内股本稳定时拼接披露值（受舍入影响），或使用经复核加权平均股本；`current_share_eps_ttm` 按归母 TTM / 期末总股本计算（排除银行及含其他权益工具公司）。
- **Forward PE 三级优先级**：1) 有效期内（90 天）目标年度为次年的机构盈利预测中位数（标明非全市场一致预期）；2) `current_share_eps_ttm × (1 + growth)`，明确标注 `TTM-based earnings extrapolation`；3) 最近完整年报 `EPSJB` 备选（须股本一致且未超 490 天）。
- **FCFF / FCFE 季度更新门限**：仅当 `config/valuation_models.yaml` 的 `quarterly_approval` 显式匹配 `quarterly_filings` 的 `revision`、核对无缺失冲突且 7 个财务数据集均为最新同期间时启用季度桥接；否则仍可回退至经核对的年度参考桥接（`fcff_filings`），并标明 `cash_period` / `balance_period` / `published` / `verification`。
- **ROE / ROIC 与质量评分**：`roe_ttm = 2 × 归母TTM / (上年同期归母权益 + 本期归母权益)`；`pb_roe` 同时展示 `roe_ttm` 与长期假设 `roe` 与历史对照 `historical_roe`。`roic_ttm` 中投入资本已包含租赁负债（`SHORT_LOAN + LONG_LOAN + BOND_PAYABLE + LEASE_LIAB + NONCURRENT_LIAB_1YEAR − END_CCE + TOTAL_EQUITY`）。质量评分（`quality-1.0`）总分 100（资本回报 25、现金流质量 25、盈利能力 15、资产结构 15、稳定性 10、财务实力 10）；缺失指标记 `UNKNOWN` 且不重归一化得分，特殊行业（`utility`/`innovation`/`hospital`/`bank`/`insurance`/`broker`）使用独立模板。

版本 3.0 的机构 EPS 情景差异、审批事件优先级、结构变化阻断、参数来源和多阶段预测见 [Phase 3](PHASE3.md)。

## 3.1 · 适配与历史

- industry 用于行业参数和筛选。业务类型通过 business_classes 选择估值分类，适用集来自 applicability 和逐股 additional_models。自选优先于同名候选，保留原业务类型与参数。设备按制造业处理，创新药、医疗服务和专业服务按盈利及现金流路径检查。券商单独检查 PB-ROE、盈利和人工周期盈利。未映射时报 CONFIG_ERROR。
- 模型注册表在 vrt.models.FORMULA。每个适用项独立检查，原列表仅用于优先级。preferred_model 可单列，缺省取配置第一项。primary 仅在默认成功时有值。available_models 先排原优先级，其余按模型 ID 排序。fallback_model 只作提示。selected_model 由当前页选择器维护。安全边际为 1 − 收盘价 / 每股估值，潜在涨跌幅为每股估值 / 收盘价 − 1。
- 结构信号保留。机构预测需逐项匹配 post_change_reports 的原文、报告期、机构、署期、平台公开日、年度和 EPS。独立现金流或周期盈利情景要求三种情景均有 source、post_change_period、scenario_approved 和必要参数，原有审批及口径门限继续生效。回购注销股本只在公告可见、注销日已到且账面、变动和行情股数精确匹配时桥接。证据见[逐股复核](MULTI_MODEL.md)。
- 资本约束 DDM 与剩余收益共用五年普通股权益和分配表，作为 rim 一项输出，保留两种数值和 Ke 敏感性。dividend_reference 用最近三个完整年度的同股本已除息 DPS 中位数，要求逐年盈利覆盖，沿用股息折现公式。严格 ddm 仍要求母公司核实。仅有完整年度摘录、关键字段交叉匹配及有效桥接时才考虑未复核 FCFF 参考，不接受版本冲突或候选 PDF 命中。FCFE 仍需净融资、利息及少数股东归属证据。
- valuation_history 每个时点共用 symbol、valuation_date、price_date、market_price、版本、kind、input_snapshot_id，models 按 model_id 保存状态和估值。旧完整快照按读取时提取原有 cases，不改旧 JSON。候选仅在建站追加 candidate_history 摘要，输入 ID 标识该次计算，不能用摘要恢复完整财务表。归档旧批次按该表为空兼容。按模型绘图，缺口断线。
