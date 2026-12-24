# VRT
YAML 自选池 → 能力路由与字段校验 → SQLite 版本记录与独立请求状态 → 纯函数估值 → 版本化 JSON → Jinja 静态站与可选只读分析。只在单机本地磁盘使用 SQLite，跨任务以 Git 数据分支持久化。失败数据不替换成功记录，站点暂存后切换。前端无行情请求。

## 数据所有权

- vrt/store.py 和 schema.sql 管理 companies、watchlists、records、attempts、valuation_results、pipeline_runs。按提供方配置动态生成同名数据集视图。records 以股票、数据集、期间和采集时间为主键。attempts 独立保存失败、耗时、来源和最近成功时间。research_reports 以私有目录的 JSON 与 Markdown 表示。
- vrt/providers.py 负责 HTTPS、能力选择、重试、字段标准化与分模块事务。不同报表分别保留来源和时点，不跨来源取均值。vrt/models.py 对输入字典做确定性运算，不写库。vrt/snapshot.py 校验 schema 1.0，对除历史与自身 ID 外的快照做 SHA-256 内容校验。生成时间及采集状态参与版本，重算的快照 ID 会变化。每个历史文件保存当次数据和当次历史行，最新导出另组装所有运行索引。
- vrt/web.py 从数据库生成 Jinja 静态页面、相对路径资源、本地 SVG 所需数据与同源下载。插件只接收快照，写入独立目录。API 不允许浏览器指定上游地址、密钥或任意模型。部署检查与流水线摘要位于 scripts 和 vrt/pipeline.py。
