# 05 3DIO 与 SLLC（周期精确）

> 依据：`esl/MODEL/3DIO/`、`parameter_base/3Dio.cfg`、`esl/MODEL/SLLC/doc/sllc_model_spec.md`、`daw.cfg` 的 3DIO/SLLC 段。
> 拓扑基线见 `01` §3.2；本文定义外部实现的链路、缓冲、credit 与延迟模型。

## 1. 实现边界

**3DIO 必须建模**：TOP↔BOTTOM 的 CHI 四通道转发、每端口 RX/pipe/TX 缓冲、子通道、credit（含 `max_credit2NOC`）、cbusy、INTERLEAVE 端口选择、跨频。
**SLLC 必须建模**：D2D 的 28 条链路、2 个 CHIPort、HSCB+四通道、链路层 credit、打包/拆包、跨 TSV 延迟；D2U 只保留空桩（20 条配置连线指向未实例化的 IO die14/15，0 条有效）。
**不要求**：TSV/PHY 电气细节、低功耗 S0-S3 的精确停留统计（可保留计数）、SLLC 多路径 MPT 决策（第一版固定拓扑）。

## 2. 3DIO

### 2.1 实例与链路

| 项 | 值 | 依据 |
| --- | --- | --- |
| 链路总数 | 96（48/bottom die，8/top die） | `daw.cfg:129,133-239`（`3Dio_daw_entry` + 96 条 `3Dio_link_connect`）；`log/3DioLog` 96 份 |
| bottom ring port | `0x100-0x15f`（96 个，2/链路） | `manyring.csv:238-338` |
| top 侧 | COC IO port `0x50-0x57`（8 个/top die） | `daw.cfg:69-70` |
| 频率 | 2.5 GHz | `3Dio.cfg:2` |
| 子通道 | REQ 1 / RSP 2 / SNP 1 / DAT 2 | `3Dio.cfg:44` |
| 每条链路口径 | RSP/DAT 2×64 B = 128 B/cycle | `3Dio.cpp:230-245` |

链路映射（`3Dio_link_connect` `daw.cfg:133-239`；HA partition 表 `:244-260`）：

- die0 的 48 条链路按 `i=0..47` 映射到 top die `1+floor(i/8)`，top COC IO port = `0x50 + (i%8)`。
- die7 的 48 条链路按同样方式映射到 top die `8+floor(i/8)`。
- `3dio_port_by_HApartitionId 0..15` 为每个 HA partition 给出 12 个 top die 的 `(topDie, 3DioIdx, 3DioPort)`；TOP die 使用自己的表（`parameter_AI_top/daw.cfg:166-182`），其中 `3DioIdx` 是本 die 内 0..7；bottom 表（`parameter_AI_bottom/daw.cfg:244-260`）用 half 内全局 0..47，二者满足 `global=8*(half_pos-1)+local`。`3dio_port_by_sllcId 0x00-0x2f`（`parameter_AI_bottom/daw.cfg:339-445`）给出 D2D/D2U 的 3DIO 候选。
- 跨 half（die0↔die7）流量不走 3DIO，走 28 条 D2D SLLC。

> **异常**：`3Dio.cfg:1` `p_3D_io_cnt=1` 是配置段的实例计数语义；实际例化为 96 条链路（`SoC_MD.cpp:929-998` 按 `m_3DioConnectInfoList` 创建）。实现以“每链路一个 3DIO 端口组”为准。

### 2.2 端口与缓冲

| 参数 | 值 | 说明 |
| --- | --- | --- |
| `p_top_rx_{req,rsp,snp,dat}_buffer_size` | 7 | TOP 侧 RX |
| `p_bot_rx_*` | 12 | BOTTOM 侧 RX |
| `p_top_tx_*` / `p_bot_tx_*` | 2 | TX |
| `p_{req,rsp,snp,dat}_pipe_size` | 6 | 流水深度 |
| `p_*_trans_latency` | 4 / 5 / 4 / 5 | REQ/RSP/SNP/DAT |
| `p_rx_*_trans_latency` | 4 | 接收侧 |
| `p_resource_pool_size` | 2048 | 全局资源池 |
| `p_limit_enable` | true | 限流 |
| `p_max_credit2NOC` | 7 | BOTTOM RX 对 NOC 的 credit 窗口 |
| `p_tgt_port_select_strategy` | INTERLEAVE | 端口选择 |
| `p_3dio_has_xbar` | false | 非 xbar |
| `p_dat_flit_merge_enable` | false | 不合并 DAT |
| `p_bot_rxbuf_rr` | true | RX 缓冲 RR |

有效 RX credit 窗口 = `min(p_bot_rx_*, p_max_credit2NOC) = 7`（`3Dio.cpp:395-410`）。

### 2.3 数据通路

```
recvChiFlit()                       # 每端口/子通道收包，检查 credit
while (socTime > m_time):
    tick()                          # pipe/RX/TX 状态推进
    sendChiFlit()                   # 向下游发送
    sendChiCredit()                 # 返还 credit
    getCbusyStatus()                # 计算 cbusy 级别
    rx2pipe() → pipe2tx()           # store-and-forward
```

- **store-and-forward**：整事务进入 `rxBuf` 后再转发；不做 cut-through。
- `portSelect()` 按 `p_tgt_port_select_strategy`：INTERLEAVE 用 `ioPortId % size`；RR/MAXCREDIT 可选。
- 跨频：3DIO 2.5 GHz ↔ bottom NoC 1.8 GHz；第一版按“源域发送 + 目标域周期延迟”，不额外加异步 FIFO 延迟。

### 2.4 cbusy

| 方向 | 阈值/规则 |
| --- | --- |
| RX heavy/middle/light | 12 / 8 / 4 |
| TX heavy/middle/light | 7 / 5 / 3 |
| 映射 | 占用 ≥heavy → 3；≥middle → 2；≥light → 1；否则 0 |
| 计入 | `p_cbusy_dat_rxbuf_to_dat=true`；REQ/RSP/SNP 的 txbuf 影响关闭 |

cbusy 作为反压信号送给上游 COC/Ring；第一版可实现为“级别 → 降速/暂停注入”。

## 3. SLLC（D2D）

### 3.1 链路与端口

| 项 | 值 | 依据 |
| --- | --- | --- |
| D2D 链路 | 28 条（die0→die7） | `daw.cfg:497-524` `sllc_d2d_link_connect`：28 行均为 0→7，按同一物理链路双向处理 |
| D2D port | 32 个/bottom（`0x00-0x1f`），实际用 28 个 | `manyring.csv` |
| D2U port | 16 个/bottom（`0x20-0x2f`）；每 bottom 10 条配置连线指向 die14/15，0 条有效 | `daw.cfg:528-547` `sllc_d2u_link_connect`（20 行）；IO die 未实例化 |
| CHIPort | 2 个/实例 | `sllc_model_spec.md` §4.1 |
| 通道 | HSCB + REQ/RSP/SNP/DAT | 同上 |
| 子通道 | `[[1,2,1,2],[1,2,1,2]]` | 同上 |
| PHY 频率 | 1.8 GHz（D2D） | `sllc_d2d_common.toml [phy] sllc_phy_clk_GHz`；`TopologyAndIDMap.cfg:50` 同值 |
| 每 PHY 周期 | 1 个 SLLC flit/方向，打包 HSCB/REQ/SNP/RSP/DAT | 同上 §5.2 |
| DAT 拆包 | 64 B → 最多 9 个 payload unit | `p_txPLD_dat=9` |

D2D Xbar：`xbar_id = srcSllc/2`，`port = srcSllc%2 + 2`（`sllc_model_spec.md` §10.3）。

### 3.2 数据通路与 credit

- 7 级：Ring→RX buf → SLLC 打包 → SIOE 异步 FIFO → 跨 TSV → SIOE → 解包 → Ring TX buf。
- CHI credit（CHIPort 内置）+ SLLC 链路层 credit（12 组）+ Idle flit + Line Back Pressure。
- 外部实现至少保留：每通道/端口 credit 计数、SLLC credit RR、idle flit 不占有效带宽、line pressure 反压。

### 3.3 延迟（D2D，12top 生效值，PHY 周期）

| 参数（`sllc_d2d_common.toml`） | 12top 值 |
| --- | --- |
| `ring2sllc*Delay` | 1 |
| `sllc2ring*Delay` | 1（DAT 也是 1） |
| `decoderDelay` | 0 |
| `sllcToSioeDelay` | 1 |
| `sllcCrossSioDelay` | 8 |
| `syncLat` | 3（跨 SIO 与 SIOE 各加一次） |
| `sioeToSllcDelay` | 1 |
| 端到端 | **19 PHY 周期**（见下方分解；不含排队/credit） |

- 19 的分解（按 `T3_SLLC_TOP::work_phase()` 的 tick 顺序）：1 入队（代码用 `sllc2ring*Delay`）+ 1 `sllcToSioe` + (8+3) `sllcCrossSio`+SIO `syncLat` + (3+1) SIOE `syncLat`+`sioeToSllc` + 1 解包（`ring2sllc*Delay`）+ 1 本拍搬入 TX buf、下一拍 `sendFlitToRing`。
- 注意：ESL 代码的参数命名与方向相反（`processReqFlitFromRing` 用 `sllc2ring*Delay`，RX 解包用 `ring2sllc*Delay`）；按上表的位置/数值实现，不要按名字猜方向。
- 12top 的 `parameter_base/sllc_d2d_common.toml:80-97` 覆盖了代码默认值（默认表见 `sllc_model_spec.md` §7.3，数值不同，不可直接使用）。
- 实现必须读该 TOML 的 `[latency]` 与 `[phy] sllc_phy_clk_GHz=1.8`，不硬编码。

### 3.4 低功耗

S0/S1/S2/S3 状态机、活跃度窗口、状态迁移计时。第一版可只实现 S0/S3 两态（活跃/空闲），保留停留计数；不得影响有效 flit 的延迟口径。

## 4. 计数器

| 模块 | 计数器 |
| --- | --- |
| 3DIO | 每链路/端口/通道 rx/tx flit、pipe/RX/TX 占用、credit stall、cbusy 级别分布 |
| SLLC | 每端口/通道 in/out flit、DAT 读写、延迟累计、cbusy、低功耗停留（`sllc_model_spec.md` §11） |

`log/3DioLog/3Dio_*_stats.txt` 与 SLLC PMU 输出是 ESL 侧口径；外部实现的字段命名可不同，但语义必须一一对应。

## 5. 验收

1. 96 条 3DIO 链路与 28 条 D2D 链路的端口/对端映射与 `daw.cfg` 一致。
2. 空载：credit 守恒，pipe 不溢出，store-and-forward 不丢包。
3. 单链路扫描：128 B/flit、4/5/4/5 延迟与 SLLC 19 PHY 周期端到端在 ±1 周期内。
4. af01：3DIO/SLLC 的 flit 数误差 ≤2%，延迟 p95 ≤10%；跨 half 流量只走 D2D。

## 6. 源码/配置索引

- `esl/MODEL/3DIO/include/3Dio.h`、`src/{3Dio.cpp,3DioConfig.cpp,3DioPerfCnt.cpp}`
- `parameter_base/3Dio.cfg`
- `esl/MODEL/SLLC/doc/sllc_model_spec.md` §4-§11；`SLLC/{include,src}`；`parameter_base/sllc_d2d_common.toml`（UT 配置同源）
- `esl/MODEL/SoC_MP_1982/src/SoC_MD.cpp:398-587,929-998`
- `parameter_AI_bottom/daw.cfg:129-548`（3DIO 链路、HA partition、SLLC D2D/D2U）
- `parameter_AI_top/ring_cfg/{manyring.csv,port_coc.toml}`；`parameter_AI_bottom/ring_cfg/{manyring.csv,port_3dio.toml,port_sllc_d2d.toml}`
- `log/3DioLog/`
