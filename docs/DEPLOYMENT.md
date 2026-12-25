# 部署和恢复

## GitHub Pages

1. Fork 已提交本项目的仓库，或将本地 main 上传到自己新建的仓库。不要把 data、.env、site 放入源码仓库。检查 [Pages 发布源设置](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)。在 Settings → Pages → Build and deployment 选择 GitHub Actions。在 Actions 页启用工作流，Fork 还需确认计划任务已启用。
2. 创建专用**私有**历史仓库并初始化一个 README。为这个仓库单独生成限仓库的 fine-grained token，只给 Contents 读写权限。源码仓库 Settings → Secrets and variables → Actions，添加仓库 Secret VRT_DATA_TOKEN，变量 VRT_DATA_REPO 填 owner/private-history。不要在 Fork 或 PR 中提供 token。
3. 先确认行情、报表、公告和研报数据的访问、存储和再发布授权。获准后将仓库变量 VRT_DATA_RIGHTS 设为 confirmed，VRT_PUBLISH 设为 yes。没有授权请只在有权使用的环境本地研究。默认页面为 https://用户名.github.io/仓库名/ ，自定义域名或用户站点用变量 VRT_PUBLIC_URL 覆盖。为 github-pages 环境限制可部署分支到默认分支。
4. Actions → VRT Pages → Run workflow，选择默认分支，首次 symbol 留空，full 打勾，local 不选。观察构建摘要、历史仓提交、Pages 部署及 environment 链接，打开任一个股 research.html 检查。日常可传 SSE:600036 等局部采集。symbol 留空会先更新候选池，再运行自选股流水线。每次构建包含两份名单的并集，覆盖门仍按自选股计算，部分更新跨交易日时可能阻止发布，改用全部更新。
5. 计划在 UTC 09:35（上海 17:35）触发，按最近一次计划时间对应的上海日期判断休市，延迟跨午夜仍可处理前一交易日。摘要显示实际检查时间和计划日期。延迟超过 24 小时或漏跑时请手动触发更新最新数据。超时会指数退避，仅部署失败可重跑 deploy，复用该次构建的产物。重跑全部任务会生成独立命名的产物。私有仓通过 gh api 检查，保存只追加的 gzip 行批次。记录包括来源版本、尝试、估值快照及任务摘要，不含模型密钥、AI 报告。每次从空库顺序恢复，禁止修改压缩包或重排批次。归档异常时从私有 Git 版本恢复。可手动执行 `uv run vrt init --data-dir /path/to/empty` 后 `uv run python scripts/archive.py restore /path/to/empty/vrt.sqlite /path/to/history`。
6. 全部目标失败、数据结构损坏、浏览器错误、当日覆盖不足三分之二、私有归档失败都会阻止新的 Pages 发布。Actions 日志检查失败阶段，已上线版本保持。不要把公开 Pages 当成私有空间。需私密访问时仅在本机回环地址提供服务，或在受控服务器上对静态站和 API 同时配置 HTTPS 与身份认证。

## 自有主机

- Linux self-hosted Runner 可设置 VRT_RUNNER=self-hosted，使用专用干净的临时 runner，预装 git、gh、tar 及 Chromium 运行库。勿在执行不可信 PR 的持久机器暴露 Secret。
- macOS / Linux 本地更新后发布可在已登录 gh、可推送 origin 且配置了 Pages 变量的克隆中执行 `VRT_DATA_RIGHTS=confirmed VRT_PUBLIC_URL=https://用户名.github.io/仓库名/ bash scripts/publish.sh`。该脚本会真实推送公开的 vrt-site 分支并触发 local 模式，跳过私有归档步骤。本地模式应禁用独立的云端计划或保持历史源一致，避免覆盖。公开分支的旧提交仍然可见。
- cron 示例为 `35 9 * * * /path/to/uv run --project /path/to/project vrt pipeline`（主机 UTC，每天执行）。macOS launchd 的 ProgramArguments 使用相同参数数组，StartCalendarInterval 按机器时区配置。需要交易日过滤可使用工作流中的 session 判断。远端 Linux 可用 SSH 隧道访问 127.0.0.1:8000。
