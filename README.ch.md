# NoC ESL 外部仿真入口

[English](README.en.md) · [原有架构说明](README.md) · [完整测试说明](tests/esl_wrapper/README.md)

`zjc-tryrun` 在原 NoC 代码外增加可复现的测试封装。35 个原文件与 `main@362c1c68e440279e2473b9ea73b479b2f628fa69` 逐文件 SHA-256 一致；`include/`、`src/`、`lib/` 均未修改。见[来源与核对记录](provenance/esl-2026-09-15.json)。

## 运行第一批激励

在仓库根目录执行，需要 Python 3.9+ 和支持 C++17 的 `clang++`：

```sh
python3 tests/esl_wrapper/bootstrap.py
python3 tests/esl_wrapper/run.py --initialization explicit
```

首次预留 10 分钟，包括依赖下载；构建缓存就绪后预留 1 分钟。默认启用 ASan/UBSan。结果写入忽略目录 `artifacts/esl_wrapper/`，命令最后显示证据位置。当前验证环境是 macOS arm64。

当前已知结果为 **explicit 6/7 通过**，S3 深背压触发原代码空 DAT 指针，全套应返回非零退出码；raw 模式保留原初始化行为，另可复现未初始化 bool 的问题。迁入后的实际复跑结果见[验证记录](docs/ch/tryrun-results.md)。

## 本分支包含什么

| 入口 | 内容 |
|---|---|
| [tests/esl_wrapper/](tests/esl_wrapper/) | 外部 CHI 端口、时钟/调度兼容层、完整原始模型构建入口、容量与 credit 守恒检查 |
| [测试计划](tests/esl_wrapper/TEST_PLAN.md) | 空载、双向单包、连续发送、背压恢复、多源竞争、流控开/关对比；fixture 与激励均纳入版本管理 |
| [依赖与初始条件](tests/esl_wrapper/README.md#原文件保护与两个外部补充) | 固定版本公共依赖、独立 Boost 两行修复覆盖、显式 NI 初始值及其适用边界 |
| [跨环路由探针](tests/esl_wrapper/ROUTING_PROBE.md) | 1H1V、2H1V、2H2V half-ring 构造及 REQ 路由表检查 |
| [复跑记录](docs/ch/tryrun-results.md) | 本次迁入后的检查结果、已知失败与复现命令 |

## 使用边界

本批流量测试覆盖单 die、单环、普通端点、单播 REQ。原配套 CHI/SoC 框架缺失，兼容层的调度和端口延迟是明确记录的测试假设；这些结果尚不能作为校准后的硬件性能。跨环探针只检查构造与路由表，不验证跨环流量或 RBRG 吞吐。

源代码哈希在构建前后和仿真后检查。下载依赖、生成 Boost 覆盖、对象文件和完整运行日志均留在 `artifacts/`，不纳入提交。原有架构说明保留在 [README.md](README.md)，可执行范围以测试记录为准。
