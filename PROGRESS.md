0 · docs/AUDIT.md 与 ARCHITECTURE.md 已建立，原版构建及 Chromium 结果见审计。下一步接入真实 A 股。
1 · config、vrt/{providers,store,cli,schema.sql} 和 uv 环境完成。招商银行价格及 40 期指标、三表实测。test_data 两项通过，部分东财请求超时，下一步建模。
2 · vrt/models.py、snapshot.py、valuation_models.yaml，9 项数学测试通过。三股均产生独立示例情景，FCFF 和 DDM 缺证据时阻断。下一步静态站。
