# 可选分析

**手动模式**　进入个股 AI Research。六类任务共用 plugins/llm/prompts/research.md。完整指令包含当前报告 URL 与证据检查，复制合并版附带 JSON。精简模式会标明省略历史报表，只含最近四期指标。localhost 链接不能给外部模型访问，需上传导出文件或复制资料。令牌数仅为字节估计。

**API 模式**　默认关闭，显式调用可能计费。先 `uv sync --extra llm`，在 config/app.yaml 设置 llm.enabled、model、provider、api_base_url。api_url 为浏览器访问自己 FastAPI 的地址，例如 http://127.0.0.1:8000 ，与模型地址分开。origins 只写允许的页面源，含协议和端口。模型 API 根地址应包含版本前缀。

|provider|根地址示例|调用|
|---|---|---|
|openai|https://api.openai.com/v1|chat/completions|
|openai_compatible|自有兼容网关的 /v1|chat/completions|
|anthropic|https://api.anthropic.com/v1|messages|
|gemini|https://generativelanguage.googleapis.com/v1beta|generateContent|

通过私有 shell 环境或服务器 Secret 注入 VRT_LLM_API_KEY。另设独立、随机、高熵 VRT_ACCESS_TOKEN（至少 24 字符）。不读仓库 .env，不在浏览器输入模型密钥。按模型实际文档配置 capabilities，只有明确声明 reasoning_effort 才发送推理参数，兼容接口按需声明 max_completion_tokens。无自动能力发现。上限按输入字节与输出 token 分开约束，不保证适配每个模型上下文。

```bash
uv run --extra llm vrt build
uv run --extra llm vrt serve-api
# 或单次主动分析
uv run --extra llm vrt research --symbol SSE:600036
```

远端部署在受控 HTTPS 反向代理之后，回环端口不对公网开放，代理配置请求体上限和超时。单进程认证、白名单、8 KiB 请求体、快照 ID 比对、每分钟限流。静态文件本身没有认证，需要私密部署时由反向代理一并保护。网页 API 使用服务端同版本完整快照，精简选项仅影响手动复制。401 检查访问令牌，409 同步快照，413 缩短问题，422 检查预算，429 等待，502 检查服务端提供方。不要自动重试可能已计费的请求。

结果独立写入 data/research/股票/日期/时间与散列/，包含 report.md、report.json、metadata.json。失败只留元数据，未配置单价时成本为空。历史按钮返回最近十份供并列阅读。缓存按数据、模板、选项及配置区分。AI 输出仅为文本，需人工复核后另行编辑配置，永不被自动采纳或发布。
