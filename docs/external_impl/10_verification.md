# 10 验证与验收（12top_2bot / af01）

> 本文定义外部仿真器的验证流程、af01 基线、分模块验收门槛和 ESL 日志口径。
> 基线数值来自 `AF01_L2_REPORT.md` 与 12top 实测日志；周期基准是 **SoC 2.8 GHz**。

## 1. 验证层次

| 层次 | 规模 | 目的 | 通过标准 |
| --- | --- | --- | --- |
| L0 冒烟 | `./sim 200` | 启动/配置解析/退出 | `whole system exit at cycles : 200`，无断言 |
| L1 地址 | 纯函数 | MSD/DAW/COC/L2Buf | `09` §7 全部自检通过 |
| L2 单链路 | 1 AIC + 1 COC + 1 3DIO + 1 HHA/L2Buf + HBM | flit/credit 闭环 | 注入=弹出，credit 守恒，无死锁 |
| L3 半芯片 | 6 top + 1 bottom，af01 子集（`block_dim=60`） | 3DIO/COC 映射 | 端口/链路映射一致；完成周期与单 block 同量级（约 43k），HBM 流量减半 |
| L4 全芯片 | 12 top + 2 bottom，完整 af01 | 性能/功能验收 | §4 门槛全部满足 |

## 2. 运行 ESL 基线（只读参考，不改配置）

```csh
cd esl/TOP/top_Davinci/export_dv200_12top_2bot
csh run.csh 0 make
# 将 case/top.toml 临时指向 af01（当前默认是 d03）：
# chip0.die0 ./case/mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0/ sq_top.toml
setenv LD_LIBRARY_PATH ${PWD}/../lib
timeout 1800 ./sim 3000000
```

- af01 墙钟约 20 分钟（1192 s），`sim` 参数是最大周期，不是目标周期。
- `run.csh 0 run` 会修改 `soc_mp.cfg` 的线程数、重建 `log/`、复制 `parameter_IO_14/15`；需要保留现场时直接 `./sim`。
- af01 的 `.bin` 在当前 AIC 模型下需要 ISA 补丁（`AF01_L2_REPORT.md` §4）；**外部仿真器不执行 `.bin`，因此不需要补丁**。
- 6top_1bot 工程在本机不可运行，不得作为基线。

## 3. af01 基线（L4 唯一基准）

| 指标 | 值 | 来源 |
| --- | --- | --- |
| 完成周期 | **43,120** SoC cycles @2.8 GHz = 15.4 μs | 主日志 |
| 墙钟 | 1192 s | 主日志 |
| block | 120（2 group × 60） | `mb_test_self_task.toml` |
| 每 block 读 | 903,168 B = 3528 × 256 B，stride 512 B | 同上 |
| 每 block 写 | 903,168 B = 3528 × 256 B，stride 512 B | 同上 |
| HBM 读 | **423,360 × 256 B = 108,380,160 B** | `HBMCLog` |
| HBM 写 | **9,227 × 256 B = 2,362,112 B** | `HBMCLog` |
| L2 TAG hit / Dir hit / Miss | 37 / 21 / 321,489（AF01 报告口径，见下方说明） | `HALog` |
| L2 命中率 | **0.018%**（全芯片按 pipe 求和约 0.0162%） | 同上 |
| 平均读带宽 | 108.4 MB / 15.4 μs = **7.04 TB/s** | 推导（峰值 14.44 TB/s 的 49%） |
| 每通道读命令 | 423,360 / 376 = **1126** | 推导 |

- `HALog` 的每个 `Pipeline sum` 段有两条 `TAG hit/Dir hit/Miss` 行（pipe0/pipe1）。AF01 报告的 awk 脚本只保留最后一条，且部分文件最后一段没有 TAG 行，因此 37/21/321,489 约为全芯片的 1/4，不是完整总量；对 188 个 HHA、每段两条 pipe 行求和为 149/59/1,284,864（0.0162%）。实现侧按 pipe 分开计数后求和，验收只比命中率（0.018% ±0.05 个百分点），不比对绝对计数。
- 写流量远小于读是 clean-evict 特征：输出行大部分仍在 L2，只有少量 dirty victim 写回；外部模型的 L2 容量/替换必须能复现这一比例。
- `L2cache_stats.log` 为空（`THhaL2CacheLog::update()` 无调用点），不得用它做验收；用 `HALog/HA_*_state.txt` 的 `Pipeline sum`。

## 4. 分模块验收门槛

### 4.1 地址映射

1. `09` §7 的锚点：`0x90c0000000 → haId=141, dmcChannel=283, coc_set=28, channel=0`。
2. af01 423,360 个读地址：每 HHA 2251-2252 次，每 DMC 1125-1126 次（CV <0.01）。
3. 同一 PA 在 AIC/COC/3DIO/HHA/L2Buf/DMC 解码一致（抽样 1000）。

### 4.2 Ring / NoC

| 指标 | 门槛 |
| --- | --- |
| 拓扑 | 端口数/ConnectPoint/swap 主环 100% 一致 |
| 路由 hop 分布 | 与 ESL 100% 一致（0/1/2-hop） |
| flit 数 | 每通道误差 ≤1% |
| credit | 无泄漏、无负值；空载归零 |
| 延迟 | REQ p50 ≤5%，p95 ≤10% |

### 4.3 COC

| 指标 | 门槛 |
| --- | --- |
| 实例/端口 | 96 实例，8/die，ring 0x40-0x4f，IO 0x50-0x57 |
| 合并/旁路请求数 | 误差 ≤2% |
| DAT 字节 | 误差 ≤2% |
| REQ/SNP 通道分布 | 误差 ≤1 个百分点 |
| 死锁 | 空载/满载均无 |

### 4.4 3DIO / SLLC

| 指标 | 门槛 |
| --- | --- |
| 链路映射 | 96 条 3DIO + 28 条 D2D，端口对端一致 |
| flit 数 | 每链路误差 ≤2% |
| 延迟 | p95 ≤10%；SLLC 端到端 19 PHY 周期 ±1 |
| 跨 half | die0↔die7 只走 D2D，无 3DIO 绕行 |

### 4.5 AI Core

| 指标 | 门槛 |
| --- | --- |
| block/事务 | 120 block，每 block 3528 读 + 3528 写 |
| 地址 | base/stride 与 `mb_test_self_task.toml` 一致 |
| opcode | `ReadNoSnp` / `WriteNoSnp`（≥99%） |
| 完成周期 | 43,120 ±1% |
| 读写字节 | 108,380,160 / 108,380,160（AIC 侧发出） |

### 4.6 HHA / L2Buf

| 指标 | 门槛 |
| --- | --- |
| HBM 读 | 423,360 ±1%（行数） |
| HBM 写 | 9,227 ±2% |
| L2 命中率 | 0.018% ±0.05 个百分点 |
| 平均读延迟 | 与 ESL 差 ≤15%，p95 ≤20% |
| 队列 | 无溢出；miss buffer 峰值可解释 |

### 4.7 HBM

| 指标 | 门槛 |
| --- | --- |
| 通道数 | 376，2/HHA |
| 总读字节 | 108,380,160 B ±1% |
| 每通道读命令 | 1126 ±20% |
| 平均读带宽 | 7.04 TB/s ±10% |
| 平均读延迟 | 60 ns ±15% |

## 5. 日志与计数器口径

| ESL 产物 | 用途 | 外部实现对应 |
| --- | --- | --- |
| `log/HALog/HA_*_state.txt` | `Pipeline sum` 的 TAG/Dir/Miss（每段 2 条 pipe 行，需分别累加） | `hha.tag_hit/dir_hit/miss` |
| `log/HBMCLog/HBMC_*_state.txt` | `Total 256B Read/Write` | `hbm.rd_cmd_256B/wr_cmd_256B` |
| `log/CoalesceLog/coalesce_*_perf.txt` | 合并/旁路、读写字节、64/128/256/512B | `coc.*` |
| `log/3DioLog/3Dio_*_stats.txt` | 每链路 rx/tx、credit | `dio3d.*` |
| `log/RingLog/ManyRing_*{Req,Rsp,Snp,Dat}_sub*_{Perf.csv,Debug.txt}` | ring 端口/CS 统计 | `ring.*` |
| `log/IntlvLog/{Topdie,Botdie}_*_intlv_state.txt` | HA/pipe/ioPort 分布 | `addr.*` 分布自检 |
| `log/L2Log/L2Buf_*_state.txt` | L2Buf rx/tx DAT | `l2buf.*` |
| `log/SmmuLog/AIC_*_ChiWrap_perf.txt` | AIC 带宽/请求数 | `aic.*` |
| `log/L2cache_stats.log` | **空文件，勿用** | — |

- 周期：SoC cycle = 2.8 GHz；HHA 日志的 `current time` 是 1.8 GHz 周期（如 27721 ≈ 15.4 μs）。
- 字节：HBM 以 256 B 行为单位；AIC 以有效载荷计；COC DAT 以 64 B flit 累加。
- 延迟：统一 ps，从 REQ 注入到 `Comp/CompData` 最后 flit。

## 6. 已知环境问题

| 问题 | 影响 | 处理 |
| --- | --- | --- |
| `case/top.toml` 默认指向 d03 | 直接跑不是 af01 | 临时改成 af01 行；不要提交该改动 |
| af01 `.bin` ISA 不兼容 | 未打补丁在 5664 周期断言 | 外部 core 不执行 `.bin`；ESL 参考跑需按报告打补丁 |
| `run.csh` 会改 `soc_mp.cfg` 线程数、删 `log/` | 现场丢失/配置漂移 | 对比时直接 `./sim` |
| `log/L2cache_stats.log` 为空 | 无 L2 细分 | 用 HALog |
| 6top_1bot 不可运行 | 旧文档基线失效 | 只用 12top_2bot |
| `log/` 体积大 | 磁盘 | 每轮前备份/清理；不要提交 |

## 7. 外部仿真器回归清单

1. 配置解析：die 数/类型、端口表、DAW/MSD、HBM ini 全部加载成功；缺项即报错。
2. 空载：全芯片注入 0 流量跑 10 μs，无 flit、无 credit 变化。
3. 单链路：1 AIC→1 HHA 读写各 1000 次，数据长度/完成数正确。
4. 映射：`09` §7 锚点与分布。
5. af01 半规模：`block_dim=60`，每 block 工作量不变，完成周期约 43,120（±10%，不随 block 数减半），HBM 读约 54.2 MB。
6. af01 全规模：§3/§4 指标。
7. 稳定性：连续 3 次运行结果一致（确定性调度）；线程数变化不影响功能指标。

## 8. 源码/索引

- `AF01_L2_REPORT.md` §3-§5
- `case/mbtest_af01_*/{mb_test_self_task.toml,sq_top.toml}`
- `log/{HALog,HBMCLog,CoalesceLog,3DioLog,RingLog,IntlvLog,L2Log,SmmuLog}`
- `esl/TOP/top_Davinci/export_dv200_12top_2bot/{run.csh,soc_md.cfg,case/top.toml}`
- `docs/dv200_external_impl/{01,02,09}.md`
