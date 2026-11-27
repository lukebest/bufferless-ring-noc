# 07 AI Core（算子/block 级，无 ISA/opcode）

> 依据：`parameter_AI_top/TopologyAndIDMap.cfg`、`SoC.cpp:95-127`、`case/mbtest_af01_*/mb_test_self_task.toml`、`AF01_L2_REPORT.md`。
> 本文定义**简化 Core 模型**：以 block/算子为单位产生 CHI 读写流量，不执行 `.bin`、不解析指令、不做核内流水线。

## 1. 实现边界

**必须建模**

- 120 个 AIC（10/top die），每核 2 个 CA port；AIV 与 AIC 共用 CA port 列表，af01 基线只让 AIC 产生数据面流量，AIV 默认空载。
- block 级工作负载：每个 block 的读/写地址模式、请求大小、并发度、issue 速率、完成条件。
- 2 个 CA port 的轮询注入、CHI REQ/DAT 拆分、credit 背压、完成统计。
- block→AIC 的映射与 group 同步（af01 的 2×60）。

**不要求**

- ISA/opcode 执行、SPR、寄存器堆、SIMT/DCU、cache/UB、指令 cache、`.bin` 装载。
- 核内计算周期、流水线冒险、算子内部 tiling。
- 数据正确性（读回数据可丢弃；写数据可用固定 pattern）。
- AICPU、DVPP/ISP、L3TAG/L4DAT、IO die。

## 2. 12top 实例与端口

| 项 | 值 | 依据 |
| --- | --- | --- |
| AIC 总数 | 120（10/top die ×12） | `TopologyAndIDMap.cfg:85,89`；`1981_model.toml num_aic=120` |
| 每 top die CA port | 20（`0x0-0x13`） | `manyring.csv:7-27` |
| port/核 | 2 | `port_cnt_per_aic=2` |
| AIC 频率 | 1.5 GHz | `TopologyAndIDMap.cfg:35` |
| 最小请求 | 64 B | `ai_flit_min_size=64` |
| AIV | 10/top，共用 `ai_vector_port_list` | `num_aiv=120`；`ai_vector_ca_en=true` |
| bottom die | 无 AIC（`ai_core_ca_en=false`） | bottom `TopologyAndIDMap.cfg` |

- 每 top die 的 20 个 CA port 中，偶数在 ring0、奇数在 ring1（`manyring.csv`）。
- 全局 core ID 按 top die 顺序连续编号：die1-6 → core 0-59，die8-13 → core 60-119（`SoC.cpp:100-127` 的 `m_startCoreId` 递增）。
- AIC 的 2 个 port 对应 `core_local*2` 与 `core_local*2+1`；流量按 port 轮询。

## 3. Block 级工作负载

### 3.1 输入格式

外部仿真器读一个 workload 文件（TOML/JSON 均可），至少包含：

```toml
block_dim   = 120
group_dim   = 2
group_slice = 60

[[block]]
id          = 0
read_base   = 0x90c0000000
read_bytes  = 903168        # 有效载荷
read_req    = 256
read_stride = 512
write_base  = 0x90d9d70000
write_bytes = 903168
write_req   = 256
write_stride= 512
# 可选
issue_interval_cycles = 3   # AIC 周期
overhead_cycles       = 1932
```

- 若 `read_bytes/read_req = N`，则 block 发出 N 个 `ReadNoSnp`，地址为 `read_base + i*read_stride`，每个请求 `read_req` 字节。
- 写同理，默认 `WriteNoSnp`（整 256 B 写）。
- 读写默认 1:1 交替；可用 `phase` 指定“先读完再写”或自定义比例。
- 同一 block 的请求保序；不同 block 无依赖。

### 3.2 Block→AIC 映射

- `block_id % 120` → 全局 core ID；`core_id/10` → top die 序号（0-11，对应 die1-6、die8-13），`core_id%10` → 该 die 内 AIC。
- `group = block_id / group_slice`（af01：0-59→group0，60-119→group1）。group 是调度/同步域，不改变地址映射；group 内全部 block 完成后可触发 barrier（可选）。
- 地址的 home HHA 由 `09` 解码，不由 core 决定；因此一个 block 的流量可跨 half。

### 3.3 af01 基线

`case/mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0/mb_test_self_task.toml`：

| 项 | 值 |
| --- | --- |
| `block_dim` / `group_dim` / `group_slice` | 120 / 2 / 60 |
| 输入区 | `0x90c0000000`，总 216,760,320 B（`0xceb8000`） |
| 每 block 输入跨度 | 216,760,320 / 120 = 1,806,336 B（`0x1b9000`） |
| 每 block 读 | 903,168 B = 3528 × 256 B，stride 512 B |
| 输出区 | `0x90d9d70000`，同样 216,760,320 B |
| 每 block 写 | 903,168 B = 3528 × 256 B，stride 512 B |
| 参数区 | `0x9080000000` |
| BIN | `0x9040000000`（新模型不装载） |
| 实测完成 | 43,120 SoC cycles @2.8 GHz = 15.4 μs |
| HBM 读/写 | 423,360 / 9,227 × 256 B |

**参数化校准**：

```
每 block 事务数 = 3528 读 + 3528 写 = 7056
AIC 周期 = 7056 × issue_interval + overhead
43,120 SoC cycles = 43,120 × (1.5/2.8) = 23,100 AIC cycles
取 issue_interval = 3 → 21,168；overhead = 1,932
```

`issue_interval=3`、`overhead_cycles=1932` 是 af01 的标定值，不是硬件承诺。实现必须允许按 workload 覆盖；`10` 用该组合复现 43,120 cycles（±1%）。

## 4. CHI 注入契约

| 项 | 规则 |
| --- | --- |
| 读 opcode | `ReadNoSnp`（af01 实测 COC `READ_NO_SNP` 占绝大多数；少量 `READ_ONCE` 可忽略） |
| 写 opcode | `WriteNoSnp`，整 256 B（`WRITE_NO_SNP_FULL`） |
| 原子 | `atomic=0`，不产生 |
| REQ flit | 1 个（含 addr/size/txnid/srcid/tgtid） |
| DAT flit | 256 B = 4 × 64 B；写数据用固定 pattern，读数据丢弃 |
| 端口选择 | 2 个 CA port 轮询；同一请求的所有 flit 走同一 port |
| credit | 每 port/通道按 ring NI 深度（`03` §3.2：AIC 13/9/13/11）；无 credit 时阻塞 |
| 完成 | 读收到 `CompData`（4 flit）；写收到 `Comp`；全部完成 → block done |
| 顺序 | 同 block 同 port 保序；不同 block 无跨 block 顺序要求 |

- `srcid` = AIC CA port 的全局 port ID；`tgtid` 由 `09` 的 COC 解码给出。
- `txnid` 每 port 独立递增；`dbid` 由 HHA 返回，写数据必须带回。
- 不要求 AIC 发送 `CompAck`；COC 对严格序不可缓存读回的 `CompAck` 只计数，不作为 AIC 的阻塞条件（`04` §4.4）。

## 5. 时序模型

```
t=0: 所有 block 同时启动（可选 stagger）
每个 issue_interval（AIC 周期）:
    port = next_port()
    若读阶段: 发 1 个 ReadNoSnp（256 B）
    否则:     发 1 个 WriteNoSnp（256 B，4 个 DAT flit）
block 完成 = 最后一个事务的 Comp/CompData 到达
```

- `issue_interval` 可固定或按“计算/访存重叠”模型动态计算；第一版固定。
- 若上游 credit 不足，请求在 port 上排队，不消耗 issue slot（或消耗后重试，二选一，需固定并在 `10` 记录）。
- block 结束到 group barrier 之间可加 `drain_cycles`（默认 0）。
- 总完成时间由最慢 block 决定；af01 所有 block 同构，≈单 block 完成时间 + 启动偏差。

### 5.1 带宽自检

- 单 AIC 峰值：2 port × 64 B × 1.5 GHz = 192 GB/s。
- af01 单 block：1,806,336 B / 15.4 μs = 117 GB/s（读+写），占峰值 61%。
- 全芯片读：108.4 MB / 15.4 μs = 7.04 TB/s，低于 HBM 峰值 14.44 TB/s。

## 6. 计数器与验收

| 计数器 | 口径 |
| --- | --- |
| `block_start/end` | block id、core id、时间 |
| `rd_req`, `wr_req` | 每 AIC/port |
| `rd_bytes`, `wr_bytes` | 有效载荷 |
| `dat_flits` | 4/请求 |
| `issue_stall_cycles` | 无 credit/端口忙 |
| `comp_latency_hist` | REQ→Comp/CompData |
| `block_cycles` | 单 block 完成周期 |

验收（`10`）：

1. 120 个 AIC、20 CA port/die、core→die 映射与 `manyring.csv`/`TopologyAndIDMap.cfg` 一致。
2. af01：每 block 3528 读 + 3528 写，地址 stride 512 B，opcode 为 `ReadNoSnp`/`WriteNoSnp`。
3. 完成周期 43,120 SoC cycles（±1%）；HBM 读 108.4 MB（±1%）、写 2.36 MB（±2%）。
4. 不执行 `.bin`：不得因缺少/不兼容的二进制而失败；BIN 地址仅作记录。

## 7. 源码/配置索引

- `esl/MODEL/SoC_MP_1982/src/SoC.cpp:95-127`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/parameter_AI_top/TopologyAndIDMap.cfg:35,69,77-90,107-108`
- `parameter_AI_top/ring_cfg/manyring.csv:7-27`
- `case/mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0/{mb_test_self_task.toml,sq_top.toml}`
- `AF01_L2_REPORT.md` §1-§5
- `log/SmmuLog/AIC_*_ChiWrap_perf.txt`；`log/CoalesceLog/`（opcode 比例）
