# 验收边界 · 2026-12-24

## TODO

- 目前只实现沪深 A 股。港股（如 `02273.HK` 固生堂）、北交所（如 `832982` 锦波生物）、美股、ETF、保险 P/EV、原门户大盘筛选与拥挤度未迁移，仅在 `config/universe.yaml` 的 `future` 中登记。旧代码审计为全脚本 AST 和重点路径人工核查，未逐行复核。没有执行原项目自动发布。
- 原三股已有 2025 年报与 2026Q3 PDF 人工复核摘录；新增 6 只自选股尚无 `quarterly_filings` / `annual_filings` 人工复核记录，`valuation_models.yaml` 也尚未启用任何 `quarterly_approval`，故长江电力 `fcff` 仍沿用年度参考桥接。`annual_filings` 与 `quarterly_filings` 尚未合并为统一的 `periodic_filings`。尚未自动获取并解析新 PDF，也未取得完整子公司上划分红证据。
- 缺少核实的 FCFF/FCFE 和桥接项时不生成 DCF 与 Reverse DCF。`ddm` 尚未自动集成季度母公司现金与可分配利润证据，仍需人工 `parent_verified`。SOTP 与周期盈利需要人工来源。`pb_roe` 与 `normalized_pe` 仍保留 490 天年报门限。`config/approved_composites.yaml` 尚未配置，故 Quality vs Valuation 散点图暂不绘制点。
- `historical_valuation` 仅接入 BaoStock（未复权），尚未接入 AKShare/Tushare 后备或“历史市值+当时公开财报”自主重建；未采集历史市值与历史股息率；仍复用通用 `records` 表（未建独立表）。历史走势图按月中位数（≥5 个有效日）展示。BaoStock 数据使用条款与再发布授权未确认，不应在未获授权前将历史行情库发布到公开站点。
- 候选池 115 只股票中，`balance_sheets`/`income_statements`/`cash_flow_statements`/`income_details`/`balance_details` 已补齐至 116/116，但 `financial_ratios`（29/116）与 `cash_details`（10/116）仍待按批次继续回填。由于 `cash_details` 中折旧摊销科目缺失且不置零，9 只自选股中非特殊组的 `leverage`（净债务/EBITDA）均为 `UNKNOWN`，导致当前完整评分 `score=None`、`status=INSUFFICIENT_DATA`、`passed=0`（符合不重归一化原则）。`maintenance_capex` 暂无可靠自动来源；`lease_adjusted_capital` 尚未单列展示（租赁负债已计入 `net_debt`）。
- 候选池缺少行业代表性/龙头标签；`site/index.html` 因内联 115 家完整筛选 JSON 体积约 687 KB（首页利润图仅内联年度数据），后续扩展至数百家时应拆分静态 JSON 或按需加载。
- 真实采集有 ReadTimeout；`prefetch` 失败现已回退单股抓取。华特达因最近 180 天查询未获得可用次年 EPS，保留 MISSING。行情后备需授权，财务接口仍依赖单一平台。尚无跨平台财务口径自动对账。
- SQLite 事务保护写入，静态站暂存后切换并可回滚普通异常。不要并发构建同一目录。进程在两次目录重命名之间被强制终止时需用保存的数据库重新 build。健康统计按模块尝试计数，尚未提供每个 HTTP 重试的单独时延、网站内的部署结果或对应运行链接。
- 研究后端限流、去重均为单进程，令牌能力由用户配置，成本未知留空。报告默认私有，暂不支持发布和结构化建议审批界面。CLI export 与 build 生成自选和候选的并集。非自选企业在构建时生成当前档案，不自动积累估值快照或启用研究 API。图表采用本地 SVG。

## UNVERIFIED

- 当前环境 `.venv` 未安装 `baostock`（因此无法在此环境重拉历史估值，但数据库保留了此前已成功入库的 9 股 20,710 行真实记录）、未安装 `fastapi`/`uvicorn`（`test_api` 未执行），Playwright Chromium 已在临时目录安装用于验证，未永久安装。
- macOS、ARM、GitHub 托管与自托管 runner、真实 Pages 发布、长期定时任务、远端 TLS、付费模型及供应商限额。没有推送或使用真实模型密钥。交易日历仅覆盖至 2027 年末。行情、财务及历史估值再分发授权未确认。
- Linux x86_64 上仅运行目标测试，未运行完整套件。仅部分年度和三季报数据与 PDF 原表作了逐项比对，测试不证明参数或估值有效。
