# 研究池扩充与交互验收 · 2026-12-31

本表记录发布前隔离验收。基线为 [Pages 52882084354](https://github.com/Vvvvvvvictor/StockAnalysis/actions/runs/52882084354) 的站点与同批私库。后续日常更新按实际收盘和公告滚动。

## 核对结果

- 49 家启用候选与 9 家自选重叠 8 家，合并 50 家。原 40 家全部保留，伊利仅一条，贵州茅台沿用原记录。BaoStock 实际采集校验了交易所、上市区间、证券类型及在市状态。行业以主营研究分类配对东财历史板块。新增十类的历史分位与同行评分采用已有全市场缓存，倍数、成本、增长、评分区间与权重均为未校准初值。
- [公司评分、排名及估值](pool.csv) 使用同一份后台 OP2。经营金额为人民币元，收益率与覆盖率为小数。利润与资本桥按 2026-09-30，折摊相关半年 TTM 截至 2026-06-30。金融公司使用专用指标。空值表示缺项或不适用。
- [逐股数据来源与期数](sources.csv) 列出历史交易日、有效分位窗口、三表、预测条数及公告记录。历史行情取最多十年，上市前不补零。预测为接口可得的研报记录，不保证每个历史时点都存在预测。合计核对 1,877 个报告文件，排除摘要及英文版 4 个，按原版、修订和当时可见的哈希回放 1,873 次。再次补采新增零份。私有增量批次已从空白隔离副本恢复核对。
- [指标覆盖](coverage.csv) 及 [经营缺口](missing.csv) 以当前池为分母。普通公司 3,584/3,600，银行 14/14，券商 7/8（均不含综合分）。48 家普通公司均取得 Core EBIT、Core EBITDA、NOPAT 和 Operating EV，46 家有正平均投入资本可计算 ROIC。海天、美的资本桥及分众利润、折摊、两笔数禾事件通过原回归断言。
- 上版 Gate 通过，核心 1,354/1,354，行情新鲜 50 家。50 家有综合分，独立估值 46 家有结果，其中 45 家使用原指定，1 家替代，PE-TTM 回退 0 家。46 家均为 C 级研究参考，严格排名为零。通策医疗、中国核电、华特达因、比亚迪仍为 D 级。比亚迪有行业研究情景和原始预测，普通股利润桥及结构变化后预测证据不足，未改动估值资格。
- [逐模型对照](models.csv) 和 [状态及阻断原因](status.csv) 含 550 个位置，190 个参考模型可算。原池 440 个位置没有丢失成功模型或改变主模型，22 个历史 PE 基准随交易日滚动。新增公司没有前版，原值留空。
- [新增公司历史 API 待补项](api-gaps.csv) 按公司、期末和接口列出，包含早期合同负债、应收款、研发费用及折摊，不能据此断定财报未披露。贵州茅台和德赛西威部分历史筹资净流量仍空缺。比亚迪、德赛西威、工业富联的非正现金流分母不生成倍数。工业富联缺可靠正利息分母。产能利用率、单车盈利、海外政策与客户集中等定性因素未伪造为财务分值。
- 工业富联核对 [年报](https://static.cninfo.com.cn/finalpage/2026-03-11/1225004420.PDF) 与半年报，长期资产和使用权资产分列，摊销空栏保留证据，股份支付不重复加回。中国移动采用附注中与 API 一致的合计折摊。两家公司半年滚动折摊分别为 95.31118 亿和 1,899.56 亿元。提取候选保持待复核。
- [两地股本与市值](dual.csv) 对照腾讯两地行情、财报总股本和[外汇管理局人民币中间价](https://www.safe.gov.cn/AppStructured/hlw/RMBQuery.do)。港股数只从总股本扣一次，A 股和港股按各自价格计价。未配置分市场报价的公司、历史季末及缺少匹配数据的日期使用 A 股价格乘总股本估算。独立模型按合并利润及原股本规则估值。

## 验证

定向测试 36 项通过，包括跨源并发、增量缓存、重试、公告版本和两地股本。隔离副本执行估值、构建、原版 Gate、operating_compare、operating_ledger、check_site --live 及 check_industry。桌面 1440 和触屏 390 像素通过 check_interactions，检验 93 列、拖动、按钮调序、组合恢复、排序、两种 CSV 和海尔图表。线上版本须另查 Pages 发布记录。完整 pytest 在 Ubuntu push CI 执行。

在配置好的环境运行以下命令。OLD 和 SITE 为部署基线和隔离站点，DATA 为已恢复的私有目录，OUT 为本地验收输出，URL 包含站点前缀。

```bash
vrt valuate --data-dir "$DATA"
vrt build --data-dir "$DATA" --site "$SITE"
python -m scripts.gate "$SITE" "$OLD/coverage.json"
python -m scripts.operating_compare "$OLD" "$SITE" "$OUT/compare"
python -m scripts.operating_ledger "$DATA/operating" "$OLD" "$SITE" "$OUT/ledger"
python -m scripts.check_site "$SITE" --live
python -m scripts.check_industry "$URL"
python -m scripts.check_interactions "$URL"
```
