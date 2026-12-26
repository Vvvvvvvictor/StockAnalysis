0 · docs/AUDIT.md 与 ARCHITECTURE.md 已建立，原版构建及 Chromium 结果见审计。下一步接入真实 A 股。
1 · config、vrt/{providers,store,cli,schema.sql} 和 uv 环境完成。招商银行价格及 40 期指标、三表实测。test_data 两项通过，部分东财请求超时，下一步建模。
2 · vrt/models.py、snapshot.py、valuation_models.yaml，9 项数学测试通过。三股均产生独立示例情景，FCFF 和 DDM 缺证据时阻断。下一步静态站。
3 · frontend、vrt/web.py 和 tests/browser.py 完成。Playwright 三股、子路径、手机宽度、禁用 JS、图表及 JSON 下载通过。下一步接入两种研究模式。
4 · plugins/llm、config/app.yaml、前端和 CLI。四个模拟适配器与缓存测试、Playwright 复制通过。真实付费服务 UNVERIFIED。下一步自动化。
5 · .github/workflows、scripts、vrt/pipeline.py 实现定时与本地发布、私有增量归档和健康摘要。归档恢复后招商银行 JSON 字节一致，通过覆盖检查。未授权发布，下一步检查边界与文档。

6 · 最终核验，Linux x86_64 / CPython 3.11.13

- config/xshg.yaml 延至 2027 年，providers 增加行业、研报和公告。改进 snapshot、前端、发布检查、README 和 docs。保留 Git 忽略的 data/vrt.sqlite 与 site，来源为真实接口。没有外部发布。
- 上海 2026-12-25 01:08 的最新采集对应 12 月 24 日收盘。三股各 40 期财务指标和三表摘要。同行样本分别 160、110、42。30 个数据集 29 个 FRESH，华特达因盈利预测 MISSING，任务 PARTIAL_SUCCESS。超时保留旧值后增量恢复。当前 6 个运行时点均为同一收盘日，未补造历史。
- 分阶段运行 2 个数据、9 个数学、4 个模拟模型适配、4 个集成用例，针对回退、构建失败、倍数模型做定点复查。Playwright 验证三股真实数据与三股无数据页面、子路径、移动宽度、SVG、模型切换、敏感性输入、提示词合并复制、JSON 下载、无 JS 报告及模拟异常响应。发布覆盖门、归档恢复、actionlint、Ruff 导入与基础错误检查、git diff --check 通过。按工作区规则未执行全套 pytest。
- 下一步按 KNOWN_ISSUES.md 补充经授权的财报附注和现金流证据，待获授权在目标平台验证 Pages、CI 与远端服务。
7 · config/filings.yaml、vrt/filings.py、年报与模型页面、验证脚本。三份 PDF 文件摘要与 72 个页内值核对通过，年报与可比摘要无冲突。修正年报日期与源更新日期混用。5 项目标测试通过，Playwright 三股和 25 个敏感性单元格、发布门通过。仅更新年报，不代表其他模块已重新抓取。下一步扩大自动采集的财务字段。
8 · config/providers.yaml、vrt 采集与指标、finance 页面和 tests/test_details.py。首次明细导入因重复传入 unit 被拒绝，修正后 9 个真实模块共 360 份期间记录入库，年报新增 15 个交叉核对字段均一致。4 项目标测试、三股 Playwright 单季度和 TTM 图表检查及发布前检查通过。全池 42 个数据集有 41 个 FRESH，华特达因预测仍 MISSING。仅重取新增明细模块，未重新请求原有 30 个模块。下一步见 KNOWN_ISSUES.md。

9 · Phase 2 P0。原三股 2026Q3 PDF 的 25 个值与页码核对通过。修正应披露期间、公告分类、TTM 情景和盈利预测路径，扩充季度及母公司复核入口。BaoStock 未复权历史实测，九股回填成功，移除少量自采 PB 排名。AKShare 百度十年样本为抽样，未拼接。7 项定点测试通过，继续验证真实构建和筛选。
10 · Phase 2 收尾。修复 `prefetch` 批失败污染整批的问题（失败后回退单股抓取）及 `baostock` 缺失时误报 `ConnectionError`；补充 `research.html` 质量筛选摘要与散点图说明。重试补齐 10 只 `balance_details`（116/116）和 3 只 `financial_ratios`（含爱尔眼科）。完成 9 只自选股估值、115 只候选池筛选及 `site/` 重建，并完成原三股前后估值归因和九股核心指标核查。`tests/test_phase2.py` 扩展至 25 项通过（与 math/data/details/filings 合并运行），`scripts/gate.py site` 通过。当前 `.venv` 缺少 `baostock`、`fastapi` 与 Playwright Chromium 二进制，未执行 `test_api` 和真实浏览器运行；`site/index.html` 约 2.0 MB。未执行对外发布。

11 · GitHub Actions 排查。核对 c0ccff5 和运行 51816951312，上海周六 00:47 的日历检查跳过了周五任务。手动运行 51644906721 第四次尝试的部署日志另报两个 github-pages 同名产物。未触发远端任务。
12 · 修复 Pages 定时和重跑。vrt/pages.py 解析每天的 UTC cron，按最近一次计划日期判断交易日并写摘要。构建按 run ID 和 attempt 命名并传给部署。更新两份工作流使用的 Actions。7 项定点测试、两次重跑产物名称与传参模拟、actionlint、Ruff 通过。上海周六 03:31 本地运行返回周五 publish=true。未推送或远端部署，超过一天的延迟见 docs/DEPLOYMENT.md。
13 · 展示范围排查。自选 9 家与候选 115 家重叠 8 家，招商银行只在自选中。当前库三表覆盖 116 家，行情覆盖 9 家。首页此前仅遍历自选。
14 · 首页、侧栏和个股档案覆盖 116 家，保留仅自选切换。非自选档案按构建时记录生成，原 9 家自选保留估值历史及行情覆盖门。工作流未指定个股时先更新候选池。补采 107 家候选和 9 家自选行情，116 家均有 2026-12-25 收盘价和财报，16 家有参考估值。构建失败回滚测试、Playwright 116 家、最终首页列数和搜索、390px 移动宽度、发布门及 actionlint 通过。未推送或部署。

15 · Phase 3 P0 数据核查。核对东财一般企业三张明细表与银行利润、资产负债表字段。五份 PDF 哈希和 74 个页内数值通过，增加分众年度、季度、华特母公司及招行普通股证据。数禾两项待审。继续接入归因、预测和页面。
16 · Phase 3 P1。十家企业的三表明细已补采，归因、结构审核、参数层级、银行剩余收益与分红、季度稳健拟合及分部账面参考接入快照。P2 页面、冻结验证与 LLM 待审状态完成首轮联调，18 项定点用例通过。继续检查站点和历史兼容。
17 · Phase 3 P2 与收尾。三股年报和三季报共六份 PDF 摘要与 93 处页内数值通过。招行按已赎回优先股及 TTM 永续债分配修正，剩余收益和约束股息基准同为 81.52 元/股。分众保留两项待审，华特触发结构审核。案例口径及证据见 docs/PHASE3.md。
18 · 三轮定点测试分别 18、8、5 项通过（含重复复核，未运行完整套件）。生成 9 家自选估值快照、115 家候选筛选和 116 家本地档案，13 家有参考估值，6 家有五年实业预测。核查含残差的 464 组利润、464 组直接法、11 组间接法和 40 组现金净变化恒等式，残差保留，覆盖不代表明细齐全。初次修订重建遇 AFS 配额，精简内嵌图表数据和 Markdown 序列化后，本地临时及项目 site 构建、覆盖门、三股 390px Chromium 切页与图表、Ruff 基础检查、git diff --check 通过。未推送或发布。AFS 卷仍约 98% 已用。历史样本外及正式参数验证待补。
