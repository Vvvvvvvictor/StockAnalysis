## 2026-12-31 · 行业研究第一版

- 全站表格及公告排序，统一 OP2 综合分，单列历史分项与风险。
- 增加 28 组行业假设、40 家主营映射、独立估值情景、市场缓存及公告日检验。详见[研究说明](docs/industry/README.md)。

0.1 · 从 ValuationRadar 分离研究终端。

## 0.1.0 · 2026-12-24

- SQLite 版本库、行情与财务采集、数据健康、交易日过滤和行业对照。
- 三情景、历史、反向求解、模型质量门、交互敏感性、静态导出。
- 手动提示词和可选认证 API、GitHub Actions 持久化及 Pages 发布检查。
- 真实数据和离线占位验证结果见 PROGRESS.md，尚未上线。
年报增量 · 三股年报摘录和原页链接，长江电力年度 ROIC、FCFF、反向估值。
季度明细 · 按企业类型采集合并三表明细，加入季度和 TTM 切换，支持 --dataset 局部更新。
Phase 2 · 新增 `quarterly_filings` 与应披露期/公告分类、TTM 滚动指标及 Forward PE 三级口径（机构预测 → TTM 外推 → 年报备选）、BaoStock 未复权历史估值及 `1Y/3Y/5Y/10Y/IPO` 分位、115 只候选池 `config/universe.yaml`、质量筛选与评分引擎（`vrt/screen.py` / `config/screen.yaml`）、前端 `#screen`/`#industries`/`#multiples`/`#latest` 页面及 `vrt screen`/`backfill`/`update --quarterly/--valuation-history/--universe` CLI。修复 `prefetch` 批失败污染与 `baostock` 缺失误报。`research.html` 增加质量筛选摘要，扩展 `tests/test_phase2.py` 与 `tests/browser.py`。
