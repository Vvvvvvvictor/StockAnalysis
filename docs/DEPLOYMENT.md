# 部署和恢复

## GitHub Pages

1. Fork 已提交本项目的仓库，或将本地 main 上传到自己新建的仓库。不要把 data、.env、site 放入源码仓库。检查 [Pages 发布源设置](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)。在 Settings → Pages → Build and deployment 选择 GitHub Actions。在 Actions 页启用工作流，Fork 还需确认计划任务已启用。
2. 创建专用**私有**历史仓库并初始化一个 README。为这个仓库单独生成限仓库的 fine-grained token，只给 Contents 读写权限。源码仓库 Settings → Secrets and variables → Actions，添加仓库 Secret VRT_DATA_TOKEN，变量 VRT_DATA_REPO 填 owner/private-history。不要在 Fork 或 PR 中提供 token。
3. 先确认行情、报表、公告和研报数据的访问、存储和再发布授权。获准后将仓库变量 VRT_DATA_RIGHTS 设为 confirmed，VRT_PUBLISH 设为 yes。没有授权请只在有权使用的环境本地研究。默认页面为 https://用户名.github.io/仓库名/ ，自定义域名或用户站点用变量 VRT_PUBLIC_URL 覆盖。为 github-pages 环境限制可部署分支到默认分支。
4. Actions → VRT Pages → Run workflow，选择默认分支，日常 symbol 留空，full 和 local 不选。空库会自动获取历史窗口，仅在需要强制刷新时勾选 full。观察构建摘要、历史仓提交、Pages 部署及 environment 链接，打开任一个股 research.html 检查。日常可传 SSE:600036 等局部采集。symbol 留空会先更新 31 家非自选候选，再运行 9 家自选股流水线，增量和 full 均只采集重叠公司一次。每次构建包含两份名单的并集，发布门核对全部 40 家目录，行情覆盖仍按自选股计算，部分更新跨交易日时可能阻止发布，改用全部更新。
5. 计划在 UTC 09:35（上海 17:35）触发，按最近一次计划时间对应的上海日期判断休市，延迟跨午夜仍可处理前一交易日。摘要显示实际检查时间和计划日期。延迟超过 24 小时或漏跑时请手动触发更新最新数据。仅部署失败可重跑 deploy，复用该次构建的产物。重跑全部任务会生成独立命名的产物。私有仓通过 gh api 检查，保存只追加的 gzip 行批次。记录包括来源版本、尝试、估值快照及任务摘要，不含模型密钥、AI 报告。每次从初始化空库核验恢复，优先使用可信 Checkpoint，禁止修改压缩包或重排批次。归档异常时从私有 Git 版本恢复。可手动执行 `uv run vrt init --data-dir /path/to/empty` 后 `uv run python scripts/archive.py restore /path/to/empty/vrt.sqlite /path/to/history`。
6. 全部目标失败、数据结构损坏、浏览器错误、当日覆盖不足三分之二、私有归档失败都会阻止新的 Pages 发布。Actions 日志检查失败阶段，已上线版本保持。不要把公开 Pages 当成私有空间。需私密访问时仅在本机回环地址提供服务，或在受控服务器上对静态站和 API 同时配置 HTTPS 与身份认证。

## CI 与发布依赖

- 源码 push 和 PR 运行 Ubuntu CI，macOS 兼容性由独立工作流报告，二者调用同一套测试。纯静态产物分支 vrt-site 的 push 不跑源码 CI。Pages 不监听 push，仅在定时或手动触发时执行 build → deploy。macOS 无需分配到机器即可发布。
- Pages 仅安装运行依赖和 Playwright。交易日判断后，build 在恢复私有历史前只读查询 ci.yml 同仓库、分支和 SHA 的最新 push 结果。排队或运行中最多查询 9 次，间隔 15 秒。未确认成功则停止发布，先检查独立 CI 后再重试 Pages。Pages 不执行源码测试或空库构建。正式站点仍须通过 scripts/gate.py 和 scripts/check_site.py 的浏览器检查后才能上传。
- 公告和财报分别在 240 秒和 180 秒预算耗尽后停止请求新页，步骤硬上限为 6 和 4 分钟。已提交页与游标一起归档，下一次全池更新续抓。步骤硬超时会使构建失败。构建默认上限 90 分钟，若设置了 VRT_BUILD_MINUTES，请为恢复、索引、采集、保存、浏览器和上传留足时间。

## 自有主机

- Linux self-hosted Runner 可设置 VRT_RUNNER=self-hosted，使用专用干净的临时 runner，预装 git、gh、tar 及 Chromium 运行库。勿在执行不可信 PR 的持久机器暴露 Secret。
- macOS / Linux 本地更新后发布可在已登录 gh、可推送 origin 且配置了 Pages 变量的克隆中执行 `VRT_DATA_RIGHTS=confirmed VRT_PUBLIC_URL=https://用户名.github.io/仓库名/ bash scripts/publish.sh`。该脚本会真实推送公开的 vrt-site 分支并触发 local 模式，跳过私有归档步骤。本地模式应禁用独立的云端计划或保持历史源一致，避免覆盖。公开分支的旧提交仍然可见。
- cron 示例为 `35 9 * * * /path/to/uv run --project /path/to/project vrt pipeline`（主机 UTC，每天执行）。macOS launchd 的 ProgramArguments 使用相同参数数组，StartCalendarInterval 按机器时区配置。需要交易日过滤可使用工作流中的 session 判断。远端 Linux 可用 SSH 隧道访问 127.0.0.1:8000。


## 私有归档 v2

- 仅使用已授权的专用私有仓。工作流先验证 private，历史 checkout 独立于 site。原批次永不改写。使用同一个 vrt-pages 并发组，保存时锁住目录，Git 普通 push 遇到非快进会失败。推送失败后间隔 10 秒重试同一提交一次。仍失败则停止发布，重跑 build 时重新取私有仓最新历史。没有新增记录且清单已同步时不生成空批次。不要强推或由其他工作流同时写入。
- 默认每 30 个批次或自上次 Checkpoint 起累计 64 MiB 压缩增量创建一次快照。仓库变量 VRT_CHECKPOINT_BATCHES、VRT_CHECKPOINT_BYTES 可覆盖。用 SQLite Backup API 取得一致视图，批次保留五张历史表的实际 rowid 和最大值。旧包按原全量插入顺序迁移。Checkpoint 包含完整数据库，manifest.json 记录最后批次、UTC 时间、schema 指纹和 user_version、历史表计数与水位、压缩和解压 SHA256 以及批次前缀摘要。
- 单个包在同目录写完后无覆盖发布，最后原子替换 manifest，Git 一次提交。中断留下连续的完整尾包会被回放。缺包、摘要不符、重复主键、计数或水位错误会终止。快照缺失、不兼容或损坏则从第一包重放。验证在私有临时目录执行，检查 integrity_check 后同步当前 companies、watchlists 再用 Backup API 写回初始化空库。恢复失败禁止运行后续更新。恢复前确认仓库及预期批次数，首次无任何包仅用于新建历史。恢复后的审计无需联网。
- 可设 VRT_BUILD_MINUTES、VRT_RESTORE_MINUTES、VRT_FETCH_MINUTES、VRT_SAVE_MINUTES、VRT_BROWSER_MINUTES 和 VRT_DEPLOY_MINUTES。恢复成功后即使更新阶段失败，仍尝试保存已提交的私有历史。失败不部署。整机中断不保证保存。各步骤显示墙钟耗时，独立 time 行给出保存、推送和 Playwright 耗时。
- 构建门核对 40 家集合、9 家自选标记、39 家筛选、目录和历史文件身份。部署后只读核对首页 SHA256 和完整代码集合，抽查两个保留 URL 与四个停用 URL，最多五轮。验证失败会明确报错，无法自动撤销已发布的 Pages。私有快照、审计、进度及缓存均不得进入 site 或公共 Artifact。
