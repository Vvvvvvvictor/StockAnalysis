0 · docs/AUDIT.md 与 ARCHITECTURE.md 已建立，原版构建及 Chromium 结果见审计。下一步接入真实 A 股。
1 · config、vrt/{providers,store,cli,schema.sql} 和 uv 环境完成。招商银行价格及 40 期指标、三表实测。test_data 两项通过，部分东财请求超时，下一步建模。
2 · vrt/models.py、snapshot.py、valuation_models.yaml，9 项数学测试通过。三股均产生独立示例情景，FCFF 和 DDM 缺证据时阻断。下一步静态站。
3 · frontend、vrt/web.py 和 tests/browser.py 完成。Playwright 三股、子路径、手机宽度、禁用 JS、图表及 JSON 下载通过。下一步接入两种研究模式。
4 · plugins/llm、config/app.yaml、前端和 CLI。四个模拟适配器与缓存测试、Playwright 复制通过。真实付费服务 UNVERIFIED。下一步自动化。
5 · .github/workflows、scripts、vrt/pipeline.py 实现定时与本地发布、私有增量归档和健康摘要。归档恢复后招商银行 JSON 字节一致，通过覆盖检查。未授权发布，下一步检查边界与文档。
