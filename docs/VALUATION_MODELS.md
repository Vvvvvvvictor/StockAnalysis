# 模型口径

所有货币量为人民币元，股本为股，价格为元/股。原始指标以来源字段为准，ROEJQ、ZZCJLL、XSMLL、XSJLL 为百分数，其余自算比率与配置利率为小数。参数固定时价格只影响安全边际、市场倍数和反向计算。总览使用首个通过质量门的模型，不做加权。

- 营业利润率 = OPERATE_PROFIT / TOTALOPERATEREVE。净利润 = TOTAL_PROFIT − INCOME_TAX。非经常损益估计 = PARENTNETPROFIT − KCFJCXSYJLR。负债权益比 = TOTAL_LIABILITIES / TOTAL_EQUITY。年内累计流量的 TTM = 当期 + 上年全年 − 上年同期。增长率 CAGR = (期末 / 同期起点)^(1/n) − 1，仅正数，n 取 1、3、5。
- 简单 FCF = NETCASH_OPERATE − CONSTRUCT_LONG_ASSET。现金转换率 = 经营现金流 / 净利润。FCF yield = 财年简单 FCF / 当前总市值，仅作为历史现金流相对现价的参考。不能将其无条件视为 FCFF 或 FCFE。分红每股 = PRETAX_BONUS_RMB / 10，估算总额乘 TOTAL_SHARES。股息率按过去 365 日除息记录除以股价。支付率按财年已除息每股之和 / EPS，覆盖率按 FCF / 已知分红额。
- Forward PE = 最近年报 EPSJB × (1 + growth) × pe，或显式 forward_eps × pe。Normalized PE 需人工提供覆盖完整周期的 cycle_eps。PB-ROE = BPS × (roe − g)/(ke − g)，roe 默认最近十年内至少八份年报的加权 ROE 中位数。仅稳定回报和增长假设下可参考，资产质量需另审。历史 PB 分位从本地积累的收盘日计算。参考[估值课程资料](https://pages.stern.nyu.edu/adamodar/pdfiles/eqnotes/packetpg2spr13.pdf)。
- 现金流逐年乘 (1 + stages[i])，默认五年固定 growth。折现因子 (1 + r)^(-t)。TV = 最后现金流 × (1 + g)/(r − g) 或最后现金流 × exit_multiple。FCFF 折现率 wacc，权益价值 = 企业价值 − net_debt + non_operating − minority。非经营资产须排除已冲减债务的现金。FCFE 用 ke，直接得到权益价值。权益价值除以 shares。Reverse DCF 保持折现率、期限、终值和桥接项固定，二分求所有显式年份同一现金流增长率，区间 −80% 至 100%，区间外 NO_SOLUTION。
- DDM 基于 ddm 每股股息与 ke，stages 为空数组时直接使用永续模型。至少三年有派息且 parent_verified 显式为 true，需人工提供支付能力证据。SOTP 汇总 parts 的 equity × stake，加 assets，扣 debt 及未含在持股折算内的 minority，乘 (1 − discount)，除股本。
- 安全边际 = 1 − 股价 / 模型价值。敏感性网格仅供临时研究。营收增长率 × 营业利润率网格计算上一财年收入 × (1 + 假设增长率) × 假设利润率，单位亿元，不能当作股价。
- 分别在 config/valuation_models.yaml 的 overrides → 股票代码 → 模型 → BEAR_CASE、BASE_CASE、BULL_CASE 配置字段，每组都要 source。FCFF 需 fcff、net_debt、non_operating、minority。FCFE 需 fcfe。股本取行情并与财务指标核对。来源缺失或无法完成任一情景时不生成该模型结论。不得把示例假设当成事实。
