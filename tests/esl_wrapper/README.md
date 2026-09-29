# 先运行外部 ESL 测试

当前状态：`--no-sanitize` 下 **7/7 通过**；开启 sanitizer 且 `--initialization explicit` 时 **6/7**（S3 深背压下在 `TCsHighWay.cpp:535` 访问空 CHI flit，因此全套返回非零退出码）。见[主 README](../../README.ch.md#单环单元用例)。

1. 在仓库根目录下载固定版本的公共依赖：

   ```sh
   python3 tests/esl_wrapper/bootstrap.py
   ```

2. 编译原 NoC 源码，用明确记录的初始条件运行第一批激励：

   ```sh
   python3 tests/esl_wrapper/run.py --initialization explicit
   ```

3. 打开命令最后显示的 `Evidence` 目录，先看 `summary.json`；全部用例通过时，汇总为 `"status": "passed"`。

时间预算：首次预留 10 分钟（包括依赖下载），缓存就绪后预留 1 分钟。需要 Python 3.9+ 和支持 C++17 的 `clang++`；当前验证环境为 macOS arm64。默认保留 AddressSanitizer、UndefinedBehaviorSanitizer 和原算法断言；对象生命周期的内存泄漏检查不在本批验收范围。

## 这次运行什么

外部 harness 构造原 `TMultiRing`，通过原 `connectDevice()` 接入有限容量 CHI 端口。原源码负责路由、转发、NI 队列、仲裁、credit 计算和环内流控。

第一批包含空载、双方向单包、连续发送、背压恢复、多源竞争，以及相同激励下流控关闭/开启的比较。每周期核对包 ID、数据、真实在途集合、容量和 credit 守恒。详细配置与验收条件见 [TEST_PLAN.md](TEST_PLAN.md)。

范围为**单 die、单环、普通端点、单播 REQ**。配置数字仅是测试输入，未写入 DV baseline。由于原配套 CHI/SoC 框架缺失，端口可见延迟和调度阶段是兼容假设；周期与吞吐用于这个测试环境的功能及相对行为观察，**不能称为已校准的生产 ESL 或硬件性能**。

## 原文件保护与两个外部补充

[原 ZIP 清单](../../provenance/esl-2026-09-15.json)记录 35 个导入文件的 SHA-256。运行入口在构建前、构建后和仿真后核对；不一致会报错。新增代码、配置放在本目录，下载、生成头文件、构建与结果放在 `artifacts/esl_wrapper/`；原 `include/`、`src/` 和下载的原始 Boost 文件保持原样。

| 外部补充 | 做了什么 | 边界 |
|---|---|---|
| `--initialization explicit` | 第一次 tick 前，仅将 16 个 NI 的 `m_injectFailByFc` 设为 `false` | 补充原构造遗漏的初始值；记录字段、值、数量和时点，不修改源文件。不得与 raw 模式混用或称作完整原环境。 |
| 默认 Boost 头文件覆盖 | `prepare_boost.py` 在独立目录生成头文件，仅把 `add/sub` 中两处 `n - capacity()` 改为 `n - (m_end - m_buff)` | 回移[官方 Boost 1.85 的有符号偏移写法](https://github.com/boostorg/circular_buffer/blob/boost-1.85.0/include/boost/circular_buffer/base.hpp)，不改容量、队列策略或 NoC 算法。保存原/生成 SHA、两行差异和来源。 |

Boost 补充通过独立 `dependency_contract.cpp` 与 `std::deque` 对照检查；原 Boost 1.60 的两元素合法回绕访问会触发 UBSan。初始化补充则是显式测试初始条件，不能据此推断原配套工程如何初始化。

## 缺失依赖如何接入

| 依赖 | 当前来源与角色 |
|---|---|
| Boost 1.60.0 | 真实公共头文件，提供有限容量 `circular_buffer`；默认叠加上述两行偏移修复。 |
| spdlog 1.8.5 | 真实公共头文件及自带 fmt，输出日志和性能计数；外部 `TSpdLogger` 负责原工程日志接口。 |
| toml11 3.7.1 | 真实公共头文件解析端口配置；外部同名头仅补充原调用所需的默认值重载。 |
| CHI、SoC 与调度基础 | `compat/` 中按实际调用重建的数据结构、端口、时钟、地址映射、文本解析与调度接口。它们是测试适配器，不是找回的原厂实现。端口从零 credit 开始，有限接收容量，每周期边界提交数据及 credit。 |
| SystemC、全局 FCU、功耗框架 | 原代码无 `sc_*` 调用，外部显式推进周期，不模拟 SystemC kernel。全局 FCU 关闭且误调用会报错；功耗接口仅记录活动，不能产生功耗结论。原环内流控仍实际运行。 |

公共依赖版本、下载地址和归档 SHA 固定在 [dependencies.json](dependencies.json)。完整端口与调度契约见 [compat/RUNTIME_CONTRACT.md](compat/RUNTIME_CONTRACT.md)。

## 复现原始问题

1. 保留原对象初始化行为。`raw` 是省略参数时的默认模式；拥塞用例可能被未初始化 bool 的检查中止：

   ```sh
   python3 tests/esl_wrapper/run.py --initialization raw
   ```

2. 保留原 Boost 指针计算，复现独立容器契约失败。默认 sanitizer 下，预期在运行 NoC 激励前失败：

   ```sh
   python3 tests/esl_wrapper/run.py --initialization explicit --original-boost
   ```

这些失败记录用于定位差异，不能作为通过的仿真结果。正式比较时保持相同源码哈希、依赖模式、初始化模式、fixture 和激励。

## 查结果

1. `summary.json`：总体状态、各用例结果、初始化模式、原文件哈希。
2. `build.json`、`runtime-contract.log`、`dependency-contract.log`：编译环境与独立契约证据。
3. 每个用例的 `result.json`、`events.csv`、`cycles.csv`：包事件、延迟、背压、流控活动与真实在途记录。
4. 每个用例的 `stimulus.csv`、`effective_topology.csv`、`console.log`：实际输入及错误定位。

只重跑一个用例时，例如：`python3 tests/esl_wrapper/run.py --initialization explicit --cases S3`。
