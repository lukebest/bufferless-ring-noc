# 08 HBM（功能级带宽/延迟服务）

> 依据：`parameter_base/HBM/{hbmsystem.ini,48BA_zhuque_hbm3_9600M.ini}`、`parameter_base/public.ini`、`hha.conf` DMC 段、`AF01_L2_REPORT.md` §5.4。
> 本文是**简化 HBM 规范**：按 pseudo-channel 提供固定带宽、固定延迟和队列反压；不做 bank/row/refresh/DFI 时序。

## 1. 实现边界

**必须建模**

- 376 个 pseudo-channel（DMC），每 HHA 2 个。
- 每通道 38.4 GB/s 有效带宽、256 B 访问粒度（8 × 32 B burst）。
- 每通道固定读延迟、写确认延迟、队列容量与反压。
- 地址→DMC 通道映射（与 `09` 一致）。
- 可选的刷新/TDM 带宽折损（默认关闭或按固定比例）。

**不要求**

- bank/row/column 状态、tRCD/tRP/tRAS/tFAW、读写转向、row hit、refresh 调度。
- DFI 接口、WCK/CK、PAM、ECC、压缩、RMW、低功耗状态。
- DRAMSim 的 PERF/PTC/PBR 队列。

## 2. 12top 容量与通道

| 项 | 值 | 依据 |
| --- | --- | --- |
| HBM 类型 | HBM3 | `hbmsystem.ini:3` |
| 每 HHA DMC | 2 | `mbridge_channels 2`；`p_dmc_cnt_per_pipe=1.0` × 2 pipe |
| DMC 总数 | 376（188 × 2） | `log/HBMCLog` 752 份；`msd_interleave_way_cnt=376` |
| JEDEC 位宽 | 32 bit | `48BA_zhuque_hbm3_9600M.ini:1` |
| BL | 8 | 同上 `:8` |
| tDFI | 0.834 ns | 同上 `:7` |
| 有效带宽/通道 | 32 B / 0.834 ns = **38.4 GB/s** | 推导 |
| 全芯片峰值 | 38.4 × 376 = **14.44 TB/s** | 推导 |
| DMC 接口 | 256 bit @1.6 GHz = 51.2 GB/s | `p_dmcDatBusWidthInBit=256`；`hbm_dmc_clk_frequency=1.6` |
| 每次命令 | 256 B（8 × 32 B） | `p_ddr_acc_len=8`；`p_dmcBusrtSizeInByte=32` |
| 读延迟参数 | RL=51 DFI、tCMD_PHY=7、tDAT_PHY=13 | `48BA_...ini:12,56-57` |
| 写延迟参数 | WL=7 DFI | `48BA_...ini:11` |

> **口径**：`hbmsystem.ini:5` 的 `DMC_RATE=9600` 是接口速率标签，不是 DRAM 通道有效带宽。有效带宽由 32 bit × BL8 / tDFI 决定，即 38.4 GB/s；不要使用 307.2 GB/s（256 bit × 9600 Mbps 的错误口径）。见 `01` A2。

## 3. 通道服务模型

### 3.1 服务时间

每个 256 B 访问占用通道：

```
service_time = 256 B / 38.4 GB/s = 6.667 ns = 8 × tDFI
             = 10.67 DMC cycles @1.6 GHz
```

- 读、写共用同一带宽预算；读写转向不额外惩罚。
- 每通道最多同时有 `queue_depth` 个 256 B 请求在途；默认 `queue_depth=64`（`hbmsystem.ini` `PDU_DEPTH=64`），可配置为 `TRANS_QUEUE_DEPTH=25`/`PERF_DEPTH=80` 的等效值。
- 通道空闲时立即服务；忙时按 FIFO 排队（可选 QoS 优先，第一版 FIFO）。

### 3.2 固定延迟

| 路径 | 默认 | 组成 |
| --- | --- | --- |
| 读（REQ 入队→256 B 数据齐） | **60 ns** | RL 42.5 + tCMD_PHY 5.8 + tDAT_PHY 10.8 ≈ 59.2 |
| 写确认（命令入队→ACK） | **20 ns** | WL 5.8 + 写缓冲/流水，标定值 |
| 队列等待 | 动态 | 按通道服务率与队列长度 |

- 延迟单位 ns，内部换算为 DMC 周期（1.6 GHz）或 ps。
- 允许按 workload 覆盖 `read_latency_ns` / `write_ack_latency_ns`；`10` 用平均读延迟与 ESL 对齐（±15%）。

### 3.3 刷新/TDM/ECC 折损（可选）

| 项 | 默认 | 说明 |
| --- | --- | --- |
| 刷新折损 | 可选 0.03（默认 0） | 等效带宽降为 37.2 GB/s；设为 0 即关闭 |
| 全 bank 刷新 | 336/4680 DFI = 7.2% | 仅在需要精确对齐 DRAMSim 时启用 |
| TDM | 关闭 | `pi_tdm.ini` `TDM_BYP=false`、`TDM_TH=159`；第一版不实现共享总线仲裁 |
| ECC | 关闭 | `IECC_ENABLE=false` |
| 压缩 | 关闭 | `p_dmc_compress_enable=false` |

第一版建议 `refresh_overhead_ratio=0`，把刷新影响留给 `10` 的带宽校准；若 ESL 对比显示平均带宽偏低 3%~7%，再打开。

## 4. 地址映射

- 全局 256 B 行按 MSD 的 376-way 交织选择通道（`msd_interleave_way_cnt=376`）。
- 每个 HHA 只访问自己的 2 个 DMC；HHA 内的 DMC 选择由地址位/哈希决定（`09` §6.3）。
- 通道内不再区分 bank/row；同一通道的 256 B 请求严格按到达顺序服务。
- 自检：对 af01 的 423,360 个读地址，每通道计数应接近 `423360/376 = 1126`（±20%）；总字节必须等于 108,380,160 B。

## 5. 反压

```
DMC queue 未满  → 接受 HHA 的 256 B 读写命令
DMC queue 满    → canAccept=false → HHA miss buffer 占用上升
HHA miss buffer 满 → HHA cbusy → ring 反压 → COC/AIC 降速
```

- 不实现 RETRY/PCrdGrant；用 credit/`canAccept` 表达。
- 写命令为 posted：DMC 接受后即可释放 HHA 资源，ACK 按固定延迟返回。
- 读命令占用 HHA miss buffer 直到 4 个 64 B sector 全部返回。

## 6. 计数器与验收

| 计数器 | 口径 |
| --- | --- |
| `rd_cmd_256B`, `wr_cmd_256B` | 每通道 |
| `rd_bytes`, `wr_bytes` | 256 B/命令 |
| `queue_occupancy` | 每通道平均/最大 |
| `service_cycles` | 通道忙周期 |
| `latency_hist` | 入队→数据/ACK |
| `refresh_stall_cycles` | 若启用折损 |

验收（`10`）：

1. 376 通道、2 DMC/HHA、38.4 GB/s/通道，与 `HBMCLog`/`msd.cfg` 一致。
2. af01：读 423,360 × 256 B（±1%）、写 9,227 × 256 B（±2%）；总读字节 108,380,160 B。
3. 每通道读命令数 1126 ±20%；无通道长期饥饿或溢出。
4. 平均读延迟 60 ns ±15%；全芯片平均读带宽 7.04 TB/s（108.4 MB / 15.4 μs）±10%。

## 7. 源码/配置索引

- `parameter_base/public.ini:1,42`；`parameter_base/HBM/hbmsystem.ini:1-10`；`parameter_base/HBM/48BA_zhuque_hbm3_9600M.ini:1-80`
- `parameter_base/pi_tdm.ini:1-8`
- `parameter_base/msd.cfg:4-18`
- `parameter_AI_bottom/hha.conf:446-470`
- `esl/MODEL/HBM_121/DDR_MST/MemorySystemTop.cpp:835-840`（ini 选择）
- `AF01_L2_REPORT.md` §5.4；`log/HBMCLog/`
