Keep real data out of fixtures and secrets out of snapshots. Update progress per phase.

Phase 3 financial changes must preserve raw revisions and publication dates. Use signed attributable events and verify source hashes, taxes, minority interests and duplicate recognition before approval. Model suggestions remain PENDING_REVIEW. Never silently impute absent line items, sum balance-sheet stocks or train against future filings. Keep structural breaks and uncalibrated assumptions visible. See docs/PHASE3.md for the case evidence and targeted checks.

## Mandatory Development and Release Workflow

以下规则是所有 Coding Agent 必须遵守的项目级长期约束。不得为了缩短任务时间或减少 Token 消耗而跳过必要验证。未经授权不得发布。

### 1. 修改前检查

- 先阅读 `AGENTS.md`、`PROGRESS.md` 和 `KNOWN_ISSUES.md`。
- 检查相关代码、最近的 commit 和实际运行日志，定位根本原因，避免只修复下游报错。
- 保留用户已有修改，聚焦当前任务，避免无关重构。

### 2. 本地开发与测试

本地只运行与改动相关的定向测试、检查 diff，并在隔离副本完成下述适用的真实数据验收。完整 pytest、空库初始化、估值、Build 和 Chromium 集成测试由 GitHub Actions 在 push 后自动执行，见 [CI 测试步骤](.github/actions/test/action.yml)。不要在本地跑全套测试。

财报更新必须复用私有 operating 缓存。按公告编号保留原版和修订，核对合并范围、金额单位和披露日。API 空项不得冲掉有效金额。附注候选保留 PENDING_REVIEW，解析失败不得认定未披露。按各输入最近共同完整期间计算 TTM，禁止跨期拼接。新股与历史缺口按 README 的增量流程补采。

### 3. 真实数据验收

涉及财务数据、估值模型、历史归档、数据质量或发布检查的修改，还必须完成以下验收。空数据库和模拟数据测试均不能替代真实数据验收。

1. 使用经过授权的真实历史数据库副本，重新构建全部启用公司的估值结果和站点。
2. 与上一次成功部署的结果逐股、逐模型比较。
3. 使用上一次成功发布的 `coverage.json` 对新站点执行 Gate 检查。
4. 对真实数据生成的站点执行 Playwright 浏览器验收。
5. 检查估值覆盖率、数据完整性、回退模型和数据时效性，查明异常原因。

### 4. Commit 和 Push 的强制前置条件

只有上述适用的本地验证全部通过，才能 commit 和 push。任何必要测试失败后，必须先修复问题，再重新执行相关本地验证并检查新 SHA 的完整 CI。若环境阻止必要验证，必须明确报告阻断原因，不得宣称验收成功。

纯文档修改可以免除程序测试，但必须检查 diff。配置文件和 Workflow 修改不属于纯文档修改。

以下行为一律禁止。

- 明知测试失败仍提交或推送代码，或仅运行少量测试就宣称全部验证通过。
- 通过删除测试、跳过测试或弱化断言掩盖程序错误。确实过时的测试应按新设计目标更新，并补充相应的回归测试。
- 通过修改覆盖率基准、伪造数据或降低 Gate 要求实现部署。
- 将本地未提交的修改视为已经通过 GitHub CI 验证的代码。

### 5. GitHub CI 验证

Push 后必须检查当前 commit SHA 对应的 Ubuntu push CI。只有同一 SHA 的 CI 已完成且成功，才能进入正式部署。不得沿用旧 commit 的 CI 结果。

macOS 兼容性测试独立运行。其 Runner 资源问题不得阻塞 Ubuntu 部署，实际兼容性错误仍须记录并修复。

### 6. 正式构建与部署

只有获得发布授权且当前 SHA 的 Ubuntu push CI 成功后，才能触发 VRT Pages。CI 失败时禁止反复触发正式 Build，以免浪费 API 请求、GitHub Actions 资源和运行时间。

必须保留 `scripts/check_push_ci.sh`、私有数据库完整性检查、财务数据有效性检查、估值覆盖率检查、Gate、Playwright 和发布后版本验证。

部署失败时，检查最早发生错误的步骤，定位根因，返回本地修复并重新执行相关本地验证并检查新 SHA 的完整 CI。

### 7. 完成报告

每次任务完成后必须报告以下各项。未执行、不适用或受阻的项目须明确标注并说明原因。

- 修改的文件及主要逻辑。
- 完整 pytest 测试结果、本地估值和 Build 结果、Playwright 验证结果。
- 真实数据 Gate 结果（如适用）。
- Commit SHA、GitHub CI 状态及链接。
- Pages 部署状态及链接（如已授权部署）。
- 尚未解决的问题或未完成的验证。

不得将跳过实际发布的绿色 Workflow 视为网站已成功更新。

### 经营核心利润与真实数据验收

复用私库 operating 的公告、文件哈希、原始修订及回放。先核对 SQLite、PDF JSON、字段映射和导出，再针对缺口补采。合并人民币累计表统一经过 merge、cumulative、period。标准 EBIT 用利润总额加费用化利息，重构税前利润须核对。核心桥逐笔扣有符号非经营及一次性损益，损失为负。同一事件只计一次，不得整行剔除投资、政府补助或减值。审核要核资产、税效、少数权益及版本。参考假设和缺项保持可见，不能生成审批或参与正式排名。

现金流折摊须检查互斥、资本化、存货、使用权资产和非经营归属。季度利润和半年附注各按完整共同期滚动，资产负债表用期末值。Core EBITDA 与利润率分母必须取折摊同一期，基础 EV 单列。发布前对隔离副本跑 operating_backfill、估值、Build 和上一版 Gate，执行 python -m scripts.operating_ledger data/operating 上次发布目录 site 私有输出目录，核对分众五个基准、两笔数禾事件、全池模型和回放，再用 Playwright 检查金额、期间和证据。银行、券商单列。见 docs/operating/core/README.md。
