# 2026-12-24 上游审计
临时浅克隆，未运行会推送远端的原 update_daily。对主仓全部 Python 做 AST 扫描，解析 JSON，重点人工检查主流程、配置、README、数据结构与估值路由，未逐行人工审查全部 9753 行脚本和嵌入式 JS。

|仓库 @ commit|许可|取舍|
|---|---|---|
|hzhuan717/valuation-radar-system @ 4cefb55|MIT，保留 LICENSE|沿用腾讯行情字段、行业质量门、历史分位函数和三栏交互。拆除全局 state 与发布副作用|
|DogInfantry/sellside-research-engine @ c06efe9|Apache 2.0|analytics/valuation.py 情景矩阵|
|ZhuLinsen/daily_stock_analysis @ 16cccf0|MIT|data_provider/base.py 策略切换|
|virattt/ai-hedge-fund @ 4b9a91e|MIT|signals/llm_agent.py 时点快照|
|rishabhkarnawat/valuationengine @ 272e703|MIT|core/dcf.py 资本成本|
|TauricResearch/TradingAgents @ d25ed95|Apache 2.0|src/agents/budget.ts 上下文预算|

辅助项目只参考思路。原版 scripts/build_dashboard.py:87 在 Linux 直接 FileNotFoundError，临时改 BASE 后原 state 可生成 32 只股票，Chromium 首屏有内容，未复现白屏。静态发现 update_daily:491 仅保存三键，随后补写 pe_history、market_screen、sector_strength 失败会丢失旧模块。538 起构建非零仅日志，部署与发布也捕获异常。419 已保留缺行情记录但涨幅默认零。scheduler_loop、数据脚本存在盘符依赖。未证实 CDN、浏览器缓存或线上部署是空白根因。
