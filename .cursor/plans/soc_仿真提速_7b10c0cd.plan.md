---
name: SoC 仿真提速
overview: 在保证输出逐位一致（summary.json / events.csv / 各 CSV 完全相同）的前提下，分层提速 soc_sim：先改编译选项和批量并行度（零模型改动），再用 profiler 找热点做纯实现层面的优化，最后可选做按 die 多线程。
todos:
  - id: ref
    content: 用当前 -O1 构建生成一组短周期参考输出（read/write，uniform/hotspot，tagwin/etag_fc），并写一个逐文件比对脚本
    status: completed
  - id: flags
    content: run_soc.py 编译选项改为 -O2/-O3（带 -march=native 时加 -ffp-contract=off，可选 -flto），加 --opt 开关，逐位比对并测量拍/秒
    status: completed
  - id: workers
    content: 测单进程 RSS，按内存和 16 核上调 --batch-workers
    status: completed
  - id: profile
    content: 用 perf record 跑短用例，拿到真实热点分布
    status: completed
  - id: validate
    content: CHIPort::validate_all 改为每 N 拍加最后一拍校验，加 --strict-validate 开关
    status: completed
  - id: commit
    content: CHIPort::commit_all 改为 dirty-lane 列表并保持原提交顺序，逐位比对
    status: completed
  - id: hotpath
    content: 按 profile 结果优化热点（.at()、variant 临时对象、Endpoint::work 扫描等），每项都逐位比对
    status: completed
  - id: mt
    content: （可选）审计跨 die 共享的可写状态后，按 die 并行 work/xfer 阶段，并用 barrier 同步
    status: completed
isProject: false
---

# SoC 仿真提速（不改变结果）

## 现状（已确认）

- 一次 pareto4 运行 `hotspot_read_off`：135017 拍，墙钟时间约 63 分钟（13:09 到 14:12），也就是约 **36 拍/秒，每拍约 28 ms**。当时有 8 个进程在 16 核机器上同时跑。
- [tests/soc_sim/run_soc.py](tests/soc_sim/run_soc.py) 第 102-117 行的编译选项是 `-O1 -g -fno-omit-frame-pointer`。**这是最大、也最没有风险的提速点。**
- `-DRING_DEBUG` 和 `-DRING_PERF` 在 `src/`、`include/` 里没有被任何代码引用，是空宏。trace/debug 日志已经在 [tests/esl_wrapper/compat/TSpdLogger.h](tests/esl_wrapper/compat/TSpdLogger.h) 里被编译成 `((void)0)`，所以日志不是瓶颈。
- 每拍（0.2 ns）的 [`Soc::step()`](tests/soc_sim/soc.cpp)（第 754-830 行）都会执行这些工作：
  - 所有 endpoint 的 `refill_bw()` 和 `work()`
  - 所有 ring、CS、bridge 的 `work()` 和 `xfer()`（CS 内部用 `while (m_ringTime < socTime)` 做时钟门控）
  - 两次 `CHIPort::commit_all()`，每次都遍历**所有**端口的所有 lane
  - 一次 `CHIPort::validate_all()`，这是纯粹的守恒校验，对结果没有影响
- 构建目录按 flags 的哈希来命名（`artifacts/soc_sim/build/<sig>`），所以改 flags 会生成新的可执行文件，**不会影响正在跑的批量任务**。

## 精度的判定标准

每一项改动都用同一组参考用例做**逐位对比**：用 `--cycles` 限制成较短的 C stage，覆盖 read/write、uniform/hotspot，以及 `tagwin`、`etag_fc` 这些 cc 方案。对比的文件是 `summary.json`、`events.csv`、`cc_stats.csv`、`dbid_stats.csv`，以及 occupancy/group 采样。只要有任何一个字节不同，就不采纳这项改动。

## 第 1 层：零模型改动（预计 2-4 倍）

1. [run_soc.py](tests/soc_sim/run_soc.py) 的 flags 改成 `-O2`（或 `-O3`），保留 `-g`（`-g` 不影响运行速度，还方便 profile）。可以考虑去掉 `-fno-omit-frame-pointer`。
   - **不要**加 `-ffast-math`。
   - 如果要加 `-march=native`，必须同时加 `-ffp-contract=off`。原因是 clang 在目标机支持 FMA 时，默认会把乘加合并成 FMA 指令，这会改变 `clock_edge` 累加器、`g_soc_time`、`rd_bw` 这些 double 的计算结果，时钟沿的位置可能因此偏移一拍。
   - 可选：加 `-flto`，链接阶段也要带上同样的 flags。
2. 加一个 `--opt` 参数（或环境变量）用来保留旧的 `-O1` 构建，方便对照调试。
3. 提高批量并行度：[collapse_batch.py](tests/soc_sim/collapse_batch.py) 已经在用 `ThreadPoolExecutor`。现在是两个批次各开 4 个 worker，16 核只用了 8 个。先按单进程的 RSS 估算内存，再把 `--batch-workers` 提到大约 14。

## 第 2 层：先 profile，再做纯实现优化（预计再快 1.5-3 倍，具体取决于热点）

1. 用 `perf record -g` 跑一个短用例（例如 `--cycles 20000`），拿到真实的热点分布。下面几条是根据代码读出来的候选热点，要以 profile 结果为准。
2. `CHIPort::validate_all()`：改成默认每 N 拍（比如 4096 拍）校验一次，最后一拍再强制校验一次；再加一个 `--strict-validate` 开关，打开后恢复每拍校验。它只做断言，不会修改状态，所以结果完全一致。
3. `CHIPort::commit_all()`：`send_flit` 和 `send_credit` 调用时把 lane 记进一个 dirty 列表，`commit_all` 只处理 dirty lane，不再全量遍历。
   - **注意：** dirty 列表必须按端口在 `registry()` 里的顺序（或 lane 下标）排序后再提交，这样才能保持和原来一样的提交顺序。
4. 热路径上的 `.at()` 越界检查、`std::variant` 构造临时对象（`Flit(value).index()`）、`std::deque`，以及 `Endpoint::work()` 里的扫描：按 profile 的结果逐个替换成等价写法。

## 第 3 层（可选，改动较大）：按 die 多线程

一共有 14 个 die，每拍 28 ms 的工作量相比线程同步的开销（微秒级）大得多，所以理论上接近线性加速。做法是把 `step()` 里每个 die 的 `ring->work()`、`xfer()` 和 endpoint 的 `work()` 分给线程池执行，阶段之间用 barrier 同步；`commit_all`、`mux.tick()`、`traffic.tick()`、`congestion` 保持串行。

- **前提：** 先审计这几个阶段里有没有跨 die 共享、会被写入的状态：
  - `CHIPort` 的 staged 字段只由发送端写，这一点没问题
  - `g_soc_time` 在这些阶段里只读
  - `TMultiRing` 和 spdlog 的 perf logger 需要确认
  - `TrafficGen`、`CongestionCtrl` 里 endpoint 回调写入的计数器需要确认
- 完成后同样要求逐位一致。

另外，第 3 层与第 1 层第 3 步提高批量并行度会争抢同一批核心。只跑单个长用例时用多线程，跑批量时用多进程。

## 明确不做的事（这些会改变结果）

- 把固定的 0.2 ns 步进改成直接跳到下一个真实时钟沿。这会改变各时钟沿的量化方式。只有在"跳过没有任何时钟域出沿的拍"并且确认 `refill_bw` 能批量补偿的情况下，才能保证等价，收益估计在 20-30% 左右，优先级放在最后。
- 缩短仿真拍数、降低采样精度、使用 `-ffast-math`。

```mermaid
flowchart TD
    baseline["O1 baseline reference outputs"] --> flags["Tier1: O2/O3 + batch workers"]
    flags --> cmp1{"bit-identical?"}
    cmp1 -->|yes| perf["perf profile short run"]
    perf --> impl["Tier2: validate_all sparse, dirty commit, hot-path fixes"]
    impl --> cmp2{"bit-identical?"}
    cmp2 -->|yes| mt["Tier3 optional: per-die threads"]
    mt --> cmp3{"bit-identical?"}
```
