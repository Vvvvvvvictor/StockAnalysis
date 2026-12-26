# 采集契约与质量

|模块|来源与口径|已知边界|
|---|---|---|
|daily_prices|腾讯 qt.gtimg.cn，沿用上游 A 股字段，交易所本地时间 15 点后收录。price 为元，change_pct 为百分数，shares 为股|未复权，停牌或非收盘数据不填补。授权后可将 eastmoney 加为后备，缺股本时阻断模型|
|financial_ratios|东方财富 RPT_F10_FINANCE_MAINFINADATA|按披露的 EPS 和加权 ROE 计算，年度和年内累计不可直接相加|
|income_statements / balance_sheets / cash_flow_statements|东方财富 RPT_DMSK_FN 系列季度摘要|按合并摘要使用，假定人民币元。无完整附注，不保证银行现金流与实业可比|
|dividends|RPT_SHAREBONUS_DET，每十股税前派息|公告期、实施进度与除息日分别保存。若缺实际实施记录则收益率缺失|
|industry_metrics|相同行业代码、相同报告期的已披露公司，营收和归母同比中位数|包含标的，单页最多 500 家，多页阻断，样本随披露变化|
|macro_data|RPTA_WEB_TREASURYYIELD，EMM00166466 / EMM00166469 原始百分数|参考 [AKShare 字段映射](https://docs.rs/akshare/latest/src/akshare/bond/em_rate.rs.html) 的中国 10 年和 30 年期，前者仅用于示例 Ke|
|earnings_forecasts|东方财富 reportapi 近 180 天至多 25 篇，按报告发表日分组|仅列有次年 EPS 的机构观点，不当作一致预期|
|announcements|东方财富公告接口最近 20 条，按展示日分组并链接详情|巨潮仅提供公司检索入口，尚未逐份对应 PDF|

首次从 lxplus 进行小样本实测，无需登录，部分请求读取超时。未验证服务等级、统一限频或境外长期稳定性。默认串行，请求最短间隔 0.7 秒，每次超时 12 秒，网络异常及 5xx 最多重试一次。4xx 不重试，遇访问限制暂停使用该源。相同提供方连续失败达到阈值后当前进程熔断。缓存复用已成功记录，不改变原公告日与成功时间。日常仅请求最近两期财务与分红，首次和 --full 取 40 期。按内容散列去重，变更留版本，按 retrieved 和 published 双时间过滤，无法复原采集前未知的旧版本。

请核对[东方财富服务协议](https://about.eastmoney.com/home/protocol)及各数据提供方授权。行情复制和对第三方提供受限，东财行情后备默认关闭。没有确认再分发权之前不要发布或发给远端模型。未对其他来源的自动访问、长期缓存和再分发获得统一授权。接口可访问并不证明获得许可。

## 运维

日历采用 exchange_calendars XSHG，补充 [2027 年上交所休市日](https://www.sse.com.cn/disclosure/dealinstruc/closed/)。若超出范围，升级依赖或按公告补充 config/xshg.yaml 的月日区间，周末自动排除。行情基于最近已收盘交易日。公告日距离和报告期距离共同约束季报，三季报单独放宽跨年窗口，年报另设 490 天门限。其他数据各有 YAML 阈值。失败时 retained 表明是否保留旧值，freshness 单列，status 表示最近尝试或有效数据新鲜度。启用的主估值只依赖行情、指标及模型所需文件。其他模块失败标记降级。检查 data_quality_report.json，再按 symbol 重试。现金流等不同报表可独立缺失，缺失不插值。

增加来源需更新 config/providers.yaml 和 vrt/providers.py 的 fetch，返回新到旧且每期唯一的记录，带 period、published、口径、单位、币种。新增模型需在 models.py 增加公式、适用性、所需参数与测试，同时校准 app.js 的临时计算，提升 VERSION。数据契约变化需升级 snapshot.py schema 并规划迁移。重算不会改写原研究时点。

## 年报证据与版本

config/filings.yaml 是人工核读的年报摘录，按股票、期间、合并与母公司区分。每个值依次为 PDF 物理页号、原始金额及可选的单位倍率。已核读[华特达因](https://disc.static.szse.cn/download/disc/disk03/finalpage/2026-04-24/b2e16407-1a96-4b48-abd6-fcd85a311353.PDF)、[长江电力](https://static.cninfo.com.cn/finalpage/2026-04-30/1225262036.PDF)、[招商银行](https://pdf.dfcfw.com/pdf/H2_AN202603271820811738_1.pdf) 2025 年报。华特达因年末无有息负债有第 14 页的明确文字依据。招商银行以百万元列报，长江电力合并有息债务表以亿元列报。原 PDF 不进 Git。

下载对应 PDF 后用 Poppler 的 pdftotext 与 `uv run python scripts/verify_filing.py SSE:600900 2025-12-31 /path/to/file.pdf` 核对文件摘要和页内数字。程序无法判断列归属、科目、单位与会计性质，这些必须人工核读。年报重述时替换该期间摘录与 SHA-256，重跑校验及入库，旧值留在 records。新增年度追加同代号条目。日常 pipeline 只读本地摘录，不自动抓取或解析新 PDF。仅更新摘录可执行 `uv run vrt pipeline --filings-only`。记录的首次披露日与各报表源最晚日期分开显示，回溯查询仍受实际入库时间限制。

启用自动参考模型需复核各项口径后在 valuation_models.yaml 的 fcff_filings 显式配置该条规范化记录的 revision。revision 覆盖 URL、文档摘要、数值、期间与页码。字段变更、过期、缺失或跨表金额不符会停用自动桥接。母公司投资收益收现、成本法投资收益、筹资现金支出与实际股息分别列示。

## 季度明细

balance_details、income_details 和 cash_details 为独立于摘要的东方财富 F10 合并报表模块。按自选配置的 type 选择通用 G 或银行 B 模板，并核对证券代码、交易所、人民币和机构类别。首次最多 40 期，其后取两期。没有本期科目时不按零解释。对年报摘录中有对应且双方有值的商誉、少数股东权益、现金及现金等价物、净利润、利息费用和向少数股东支付的股息逐项比对。冲突会在年报核对卡中显示，并阻断相应年度自动 FCFF。摘要和明细属于同一平台，不能当成两个独立来源。

流动比率 = 流动资产 / 流动负债。利息保障倍数 = (利润总额 + 利息费用) / 利息费用。借款收到的现金减偿还债务支付的现金仅是两个列报科目的差额，不代表完整净融资。单季度流量取本期年内累计减同年上一季度累计，一季度直接取当期金额。缺少上季时不按零补齐。简单 FCF 的单季度和 TTM 采用相应口径的经营现金流减资本开支。银行的现金流量表口径有别于实业，不据此自动推导 FCFF。

## Phase 2 · 季度复核、公告分类与历史估值

|模块|来源与口径|已知边界|
|---|---|---|
|quarterly_filings|`config/quarterly.yaml` 人工核对的 Q1/Q2/Q3 PDF 摘录（合并与母公司）|目前仅华特达因、长江电力、招商银行 2026Q3 已录入；未自动解析 PDF|
|historical_valuation|BaoStock `query_history_k_data_plus`（`adjustflag="3"` 未复权）`close/peTTM/pbMRQ/psTTM/pcfNcfTTM`|独立子进程隔离全局 socket；无 AKShare/Tushare 后备，无历史市值和股息率；使用条款与再发布授权未确认|

应披露期由 `due()` 按交易所常规截止日（Q1 04-30、Q2 08-31、Q3 10-31；并要求上年年报）结合 `announcements` 中的 `FORMAL` / `REVISION` 公告判定；`FLASH`（业绩快报）与 `GUIDANCE`（业绩预告）单独标记，不混入正式报表。当存在晚于报表 `updated` 日期的 `REVISION` 公告时标记 `STALE`。

`prefetch()` 按最多 10 只一批拉取非 `financial_ratios` 的 `general` 报表；如遇超时、`pages != 1` 等异常则清空批次缓存并自动回退到单股抓取，避免单批失败污染所有股票。缺失 `baostock` 依赖时返回 `NOT_SUPPORTED`，不触发网络熔断。

历史估值分位采用同源未复权正值序列，经验分位公式为 `(less + ties / 2) / valid`，默认要求至少 120 个有效交易日、80% 覆盖率，并剔除负值/停牌/缺失/超过 `1000` 的极端值。收盘价与当日腾讯报价不一致或来源混合时整组拒绝。上市不足窗口（如 5Y/10Y）明确记入 `excluded`，不伪装完整历史。快照仅存分位汇总，前端按月中位数（≥5 个有效日）绘图；无有效窗口时隐藏 `#multiples`。

新增三表字段、附注下载与分众审计核对见 [Phase 3](PHASE3.md)。
