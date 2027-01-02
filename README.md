# VRT · Valuation Research Terminal

[F1 基本面、历史估值位置和验收](docs/dynamic/README.md) · 校准页可展开行业，研究总览支持月末分位和估值偏差筛选。历史底部仅作风险参考。

面向个人研究的静态 A 股终端。行情、报表摘要、模型、导出、定时任务均无需 LLM。参数是未经校准的演示假设，输出仅供研究。仅模型测试使用虚构数字，生产环境只读取真实数据或保留缺失。

## 行业研究与排序

[OP2 评分、行业参数与回测边界](docs/industry/README.md) · [40 家前后对照](docs/industry/comparison.csv)。点击表头切换方向，按原值排序，空项始终置底。经营价值和质量筛选默认按 OP2 综合分降序。严格验证可选。个股行业估值切换不会改变原主模型。

## 多模型估值

[3.2 盈利重建与估值资格](docs/OUTLOOK.md) · [40 家前后对比](docs/OUTLOOK_40.csv)

首页优先展示原指定模型，C 级标注未验证，D 级保留缺口。严格排名筛选仅含已验证的 A/B 级展示模型。个股页保留全部适用方法及反向要求。见[四版本实测与历史修复](docs/VALUATION_DISPLAY.md)。

[3.1 逐股复核及输入边界](docs/MULTI_MODEL.md) · [40 家 × 9 个模型状态](docs/MODEL_ACCEPTANCE.csv)

个股页对照收盘价和各模型的三情景区间。选择模型查看参数、公式、敏感性及独立实算历史。切换只影响当前页。候选企业在构建时追加轻量历史，旧自选快照保留。升级后依次执行 `uv run vrt valuate`、`uv run vrt build`。发布检查使用 `uv run python scripts/gate.py site`，可用第二个位置参数指定上次成功站点的 coverage.json。空库只做构建和浏览器测试。

## 研究总览与评分

[扩池验收与逐股数据](docs/expansion/README.md) · [上市、行情与三表](docs/expansion/sources.csv) · [逐模型状态](docs/expansion/status.csv)

侧边栏展开「表格显示设置」，按分组勾选或应用预设。在「调整列顺序」拖动，触屏也可用上下箭头。公司和代码固定。命名后可保存多组选择，当前顺序、组合和表头排序保存在本浏览器。两个 CSV 入口均沿用当前行筛选和顺序，原始金额为元、比率为小数，ROE 列为财报百分点。行业合理价格与独立模型基准分列。

经营价值顶部显示后台 OP2 综合分、行业与研究池并列排名、评级、覆盖率和分项贡献。同行竞争力按板块年报样本计算，行业排名按池内同细分行业有效企业计算。风险情景独立展示。图表可悬停、点击或触摸，经营图可点选期间。历史柱是时间序列，无统计分箱。日常候选采集包括盈利预测，沿用每周检查、公告断点和按公告编号缓存的 PDF 附注。两地价格和汇率核验见验收报告。

Ubuntu push CI 执行完整测试。macOS 仅保留手动入口。

## Linux / macOS

使用 Python 3.11 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。在空目录执行，把 URL 替换成自己的 Fork。

```bash
git clone <repository-url> valuation-terminal
cd valuation-terminal
uv sync --locked --python 3.11
uv run vrt init
uv run vrt update --universe --exclude-watchlist
uv run vrt pipeline
uv run vrt serve
```

打开 http://127.0.0.1:8000/ 。没有 uv 时可用 Python 3.11 执行 `bash scripts/bootstrap.sh`，然后通过 `.venv/bin/vrt pipeline` 和 `.venv/bin/vrt serve` 运行。已有 site 可直接用 `python3 -m http.server 8000 --bind 127.0.0.1 --directory site`。项目采用源码目录可编辑安装，异地调用可使用 `uv run --project /path/to/checkout vrt doctor`。自定义输出路径请使用绝对路径。请把 SQLite 放在本地单机磁盘，避免共享挂载上并发写入。

首次运行先更新 40 家非自选候选，再采集 9 家自选股最近最多 40 期财务摘要，可能因海外访问超时耗时数分钟。仅收录有收盘时间戳的报价。盘中首次运行可能没有收盘价，收盘后再试。命令退出 1 表示关键失败或所有目标核心模块失败。部分成功请查看 data/pipeline_summary.json 和个股数据健康。可先离线运行 `uv run vrt valuate && uv run vrt build` 查看缺失原因。站点路径为 site/stocks/交易所-代码/。

## 更新成本与历史保留

单独运行 `vrt update --universe` 覆盖全部 49 家启用候选。紧接着运行自选流水线时，在候选命令加 `--exclude-watchlist`，避免重叠 8 家重复采集。按当前配置，两步合计 40 × 12 + 9 × 16 = 624 个逻辑任务，含本地复核数据、共享请求与可跳过的任务。单独运行 `vrt pipeline` 只采集自选股。

日常默认增量。先检查公告，按修订期间或新增期间采集，每周复查近期窗口，周内财务指标通常只取最近两期。缺失、过期、正式披露或修订尚未反映时会重查。仅需强制重拉时使用 `--full`。停用时将对应名单的 `enabled` 改为 false，另一份名单仍启用的公司会保留。重建会整体替换托管站点，SQLite 和私有归档不清理，重新启用可继续读取已有记录。历史回测按当时冻结的样本计算。

每次 update 和 pipeline 各写一条 SQLite `pipeline_runs`，Actions 摘要分列两次运行，本地 `data/pipeline_summary.json` 仅保留最近一次。`http_requests` 含重试，`http_retries`、`batch_failures` 和 BaoStock 子进程次数另计。`datasets_cached` 包括调度跳过和短期缓存命中，进程内复用另见 `shared_cache_hits`。`source_seconds` 含限速、等待及解析。`seconds` 分列抓取、SQLite、Phase 3 分析、回测及建站耗时，建站包含候选分析与校验，计时有重叠，勿直接相加。发布前检查另见 Actions 摘要。

## 日常操作

```bash
uv run vrt update --quotes-only
uv run vrt update --financials --symbol SSE:600900
uv run vrt valuate
uv run vrt build
uv run vrt pipeline --symbol SSE:600036 --full --verbose
uv run vrt doctor
uv run vrt export --symbol SZSE:000915
uv run vrt prompt --symbol SZSE:000915
uv run vrt pipeline --dry-run
```

update 只采集，valuate 只生成新时点，build 使用已保存的自选快照，并根据本地记录生成其余候选企业的当前档案，export 重建整个静态目录以保留导航。pipeline 串联三步。--full 绕过短期缓存并重新拉取历史窗口，早期缺口优先用独立审计队列。--config 传入含完整 YAML 的目录，--data-dir 和 --site 分别指定数据库目录与专用输出目录。serve 支持 --port。不要将其他文件放入托管输出目录。

在 config/watchlist.yaml 增删公司，enabled 设为 false 即停用。symbol 必须包含交易所。业务类型通过 valuation_models.yaml 的 business_classes 映射至 recommendations，行业只影响推荐及替代顺序。首页使用显式 preferred_model 或原 valuation_models 首项，不可用或未指定时按配置顺序、行业建议优先、同组按模型名顺序选用成功结果并标注替代。PE-TTM 独立计算，未明确指定时最后回退。银行使用最新年化 ROE 与近期年度水平，其他企业优先使用有效次年机构预测。结构变化会暂停历史外推。调整参数后重新 valuate 和 build。自选股、假设、公告和行情是静态站公开内容，切勿在配置内放入账户或私人笔记。

## 验证

所有 Coding Agent 必须遵守 [AGENTS.md 中的开发、验证与发布流程](AGENTS.md#mandatory-development-and-release-workflow)。下列命令仅供日常检查，提交和推送前的完整验证及真实数据验收要求见该流程。

```bash
uv sync --locked --extra llm
uv run --locked --extra llm python -m pytest -q
uv run playwright install chromium --only-shell
uv run python scripts/check_site.py site
# 真实数据最小检查，会发起网络请求
uv run vrt pipeline --symbol SSE:600036 --full --data-dir /tmp/vrt-check/data --site /tmp/vrt-check/site
```

真实三股完整财务可运行 `uv run python scripts/check_site.py site --live` 强制检查图表。常规 CI 使用离线输入和模拟 API。Linux 需有 Chromium 系统运行库。LLM 默认为关闭，手动提示词无需安装插件依赖。

## 指南

- [Fork、Pages、定时和本地部署](docs/DEPLOYMENT.md)
- [来源、数据质量及维护](docs/DATA_SOURCES.md)
- [模型与参数](docs/VALUATION_MODELS.md)
- [手动与 API 研究](docs/LLM_PLUGIN.md)
- [架构](docs/ARCHITECTURE.md) · [上游审计](docs/AUDIT.md) · [进度](PROGRESS.md) · [限制](KNOWN_ISSUES.md)

代码沿用 ValuationRadar 的 MIT 许可。数据授权独立于代码许可，发布前请核实所有来源的使用和再分发权。

### 年报复核

个股「财报」现可查看三家公司的 2025 年合并与母公司年报摘录，点击页码定位原 PDF。「估值」中选择长江电力的 fcff 可查看年度现金流估算、企业至股权价值的调整及反向增长率。仅更新本地年报证据可运行 `uv run vrt pipeline --filings-only`，这不会刷新外部行情。见[年报工作流](docs/DATA_SOURCES.md)及[模型口径](docs/VALUATION_MODELS.md)。

### 只更新选定数据集

```bash
uv run vrt pipeline --dataset balance_details --dataset income_details --dataset cash_details
```

可结合 --symbol 使用。数据集名称见 config/providers.yaml。分模块运行摘要只反映请求的采集范围，其他数据的新鲜度与错误仍显示在个股数据健康页。财报选项卡可切换年度、单季度和滚动十二个月图表。

### Phase 2 · 季度更新、历史估值与质量筛选

```bash
uv run vrt update --quarterly --symbol SZSE:000915
uv run vrt update --valuation-history --symbol SSE:600900
uv run vrt backfill --years 10 --symbol SSE:600900
uv run vrt update --universe --offset 0 --limit 20
uv run vrt screen
```

候选股票池位于 `config/universe.yaml`（124 条配置中启用 49 家、停用 75 家），与 `config/watchlist.yaml` 的 9 家自选重叠 8 家。首页默认显示去重后的 50 家，可切换到“仅自选”。质量筛选与行业统计使用同一去重池。OP2 权重见 `config/operating.yaml` 和 `config/industry_quality.yaml`。旧版筛选规则保留在 `config/screen.yaml`。人工复核的季报摘录位于 `config/quarterly.yaml`。历史估值使用 BaoStock 未复权数据（需安装 `baostock` 依赖），仅写入快照汇总分位，不嵌入原始日频表。静态站新增 `#screen`（质量筛选与二维散点图占位）、`#industries`（细分行业总览）、个股 `#latest`（最新季报 TTM）与 `#multiples`（历史估值分位，无有效窗口时自动隐藏）。当前已知缺口见 [KNOWN_ISSUES.md](KNOWN_ISSUES.md)。

## Phase 3 盈利与预测

进入个股的“盈利与预测”页查看经营结构、三种盈利口径、同比瀑布图、五年经营情景及参数来源。模型版本 3.1 的输出仅供研究。原始披露、审批格式、重新采集和案例结论见 [Phase 3](docs/PHASE3.md)。旧快照按原摘要保留，升级后运行 `vrt valuate` 和 `vrt build` 更新自选及候选档案。


## 财务完整性和运行诊断

先运行离线检查。审计仅覆盖启用的公司、七个季度报表模块，计划按指标、现金明细、利润与资产明细、其余摘要排序。默认请求预算为零。

```sh
uv run python -m vrt.audit
uv run python -m vrt.audit --archive-db /private/restored/vrt.sqlite
uv run python -m vrt.audit --symbol SSE:600566 --dataset cash_details --budget 1
```

最后一行在确有缺口且已到复查日期时会实际请求。先核对授权私有历史，使用同一条命令传入 `--archive-db` 可跳过远端有额外版本的模块。每次执行重读本地记录和尝试，无需从头重跑。预算包含 HTTP 重试。计划限定股票、模块和日期，记录按完整报表版本保存。原有 `vrt backfill` 仍用于历史估值。审计和队列保存在私有 data 目录，避免上传到公开仓库。

`config/providers.yaml` 的 parallel_fetch 控制并行度，`vrt update --serial` 或 `vrt pipeline --serial` 可临时串行。详见[实测和逐股缺口](docs/RELIABILITY.md)、[来源限制](docs/DATA_SOURCES.md)、[恢复流程](docs/DEPLOYMENT.md)。

## 独立估值与披露目录

[逐股验收与字段覆盖](docs/field_audit/README.md) 包含补采范围、缺失原因、原文抽查、测试及独立副本重放方法。个股页可切换参考模型并查看公式、敏感性与实算历史。逐期字段、财报和公告分别位于每个股票目录的 fields.html、filings.html 和 announcements.html。

日常工作流使用 `python -m scripts.notice_index --sync data 240` 续取历史公告，时间参数限制当轮补采时长。再用 `python -m scripts.report_index data` 更新巨潮定期披露，日常行情流程按披露日增量刷新公告。抓取进度保存在数据库，发布仍为静态文件。

## 纯经营价值与企业质量分析

在首页或个股选择「经营价值」。OP2 随 `vrt build` 离线重算，使用快照时点可见的东方财富合并报表，输出 `operating.json` 和 `operating/<市场-代码>.json`。保留默认模型选择和原始估值快照。发布门另核对全池评分及行业，导出的 research.json 包含全池计算后的 op2 和行业情景。原筛选器的年度杠杆分母保留为旧算法，仅用于旧分。

可合理估算的经营指标直接进入统一评分。审核标记、未分类明细及勾稽差异用于说明质量。标准 EBIT 为利润总额加费用化利息，Core EBIT 逐项剥离非经营和一次性损益。EBITDA 用同一期现金流补充表折摊。季度 TTM 和半年 TTM 单独标日。默认 Operating EV 扣可识别金融资产，不强制现金储备。真实缺项列出具体科目，银行与券商单列。

[公式与实库验收](docs/operating/unified/README.md) · [全池覆盖](docs/operating/unified/coverage.csv) · [剩余缺项](docs/operating/unified/missing.csv) · [评分配置](config/operating.yaml)

### 财报补采与复核

安装 Poppler 的 `pdftotext`，在有公告索引和财报的私有数据目录中运行。首次补采默认取最近 40 季的已索引报告，可用 `--since YYYY-MM-DD` 调整起点。日常构建只下载尚未入库的公告编号，保留原披露与修订。原 API 记录、财报候选、人工审核分开存储。

```bash
uv run python -m scripts.report_index data 180
uv run python -m scripts.operating_backfill data
uv run vrt valuate
uv run vrt build
uv run python -m scripts.operating_compare previous-site site data/op2-comparison
```

最后一步需要同一股票池、报告期集合的旧站点。财报 JSON 位于 `data/operating/代码/报告期/公告编号.json`。Pages 构建将该目录链接到私有历史仓库的 operating 目录。备份或迁移时应同时保留 SQLite 和该目录。已有财报字段扩大后，完整刷新三表明细可补齐历史行，增量刷新只处理新期和触发复查的期间。

### 历史财报维护

`vrt update` 和 `vrt pipeline` 采集三表后自动执行补采。每日工作流先同步公告目录。新增公司应先配置行业和上市时间，运行上述目录同步，随后按自选或候选范围更新。私有库的 records 表以 operating_filings 数据集保存各期公告版本，JSON 丢失可由数据库恢复。不要向公开源码仓库上传原始数据库、归档或 PDF。日常工作只处理新公告编号和未完成下载。已提取的科目若仍有疑义，需按公告 ID 查看原文并复核，不能以空值或模型判断替代。

财报日回放位于 operating/history，按公告日、报告期和编号依次读取当时已披露的 PDF，独立于使用最新修订的历史桥接。比较列不回填过去信号。财报披露、抓取、修订、审核是不同事件。核对记录与复现命令见[多频经营分析验收](docs/operating/history/README.md)。完整测试由 GitHub Actions 在推送后自动运行。
