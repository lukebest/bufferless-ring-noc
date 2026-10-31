# srcfc_pcb 交给 ESL 开发的对接说明

2026-10-30 · 以 `src/` 与 `include/` 为基线开发 · `lib/` 目前是空的（只有 `.gitkeep`）

本文说明：要集成的代码在哪、与 `src/` 的对接点、今天怎么在 soc_sim 里跑、怎么验证端口正确。方案与微架构分别见 `srcfc_pcb_design.md`、`srcfc_pcb_uarch.md`。

> `PcbCore` 抽取后的逐位回归已通过（7 个 pcb 格子与参考目录字段级一致，单测通过），记录见 `out/rwc_tools/regress.md`。集成后仍建议按 §4 复查一遍。

---

## 1. 要集成的代码

**`tests/soc_sim/platform/LinkBusyWindow.h` 就是要交付的实现。** 它不依赖仿真器（只 include `<algorithm> <array> <cstdint>`），并且**就是产出本文所有数字的那份代码**——仿真器调用的就是它，不是另写的参考实现。

| 类 | 作用 | 硬件对应 |
| --- | --- | --- |
| `lbw::DioMonitor` | `on_read_req` / `stamp` / `on_read_dat` / `owed_beats` | 每 3DIO 链路一个欠拍计数器 + 等级写入 |
| `lbw::PcbCore<8>` | `can_issue` / `window_limit` / `on_issue` / `on_release` / `on_read_beat` / `end_complete` / `strobe` | 每 AIC 核的私有窗 + 共享池 + 保持门控 |
| `lbw::PcbParams`、`Prescaler` | 参数与 ÷48 分频器 | 寄存器/常数 |
| `lbw::Params`、`DioMonitor` 的 `level_of` | 阈值 40/64/128、`cnt>>3` 比较 | 3DIO 阈值比较 |
| `lbw::Params`、`CoreWindow`、`CycleMerge`、`next_window` | 备选方案 srcfc_lbw（一级自适应窗口） | 可选，若要上 lbw 再集成 |

注意到 `PcbCore` **不持有**每链路的在途计数：srcfc 硬件已经有它（在途 < P 的比较入口），所以 `can_issue` / `on_issue` / `on_release` 都把"本次操作前的在途值"作为参数传进来。集成时把硬件里已有的在途计数器接上即可。

### 调用顺序（每 AIC 拍）

`soc_sim` 里的调用点（`tests/soc_sim/platform/TrafficGen.h`）：

- `tick()`：先 `lbw::Prescaler::strobe(pcb_p, aic_cycle)`，再对每核 `pcb.strobe(...)`；然后 `aic_cycle++`；然后 `issue()`；然后 `complete()`。
- `issue()`：准入用 `core.pcb.can_issue(pcb_p, link, core.link_inflight[link])`；窗口上限（供 4 项前瞻用一个非零上限）用 `core.pcb.window_limit(pcb_p)`；发出借用读时 `core.pcb.on_issue(pcb_p, link, core.link_inflight[link])`，随后 `++core.link_inflight[link]`。
- `complete()`：每拍读 DAT 都 `core.pcb.on_read_beat(t.link, cbusy)`；一笔读完成时 `release_link()` 里先 `core.pcb.on_release(pcb_p, t.link, core.link_inflight[t.link])` 再 `--core.link_inflight[t.link]`；每核 complete 末尾 `core.pcb.end_complete(pcb_p)`。
- 写路径不调用以上任何函数。

---

## 2. 与 `src/` 的对接点

两个集成点，都在现有模块里，不新增模块：

### 2.1 3DIO 顶侧（欠拍计数 + 等级写入）

`src/` 里 3DIO 是 `TCrossStation` / `TNetworkInterface` / `TNetworkInterfaceRbrg` 上的设备端口，Mux 模型是 `tests/soc_sim/platform/Mux3dio.h` 的 `pump_from` / `deliver`。集成位置与计数时刻：

- **读 REQ 下行**：flit 从顶层 3DIO 端口进入下行方向、被链路 FIFO 接收时 `on_read_req(flit_paid)`。只对读（`flit_opcode == 0`）。
- **读 DAT 上行**：flit 从上行方向、被顶层 3DIO 端口接收时先 `stamp(cbusy)` 写入 `flit_cbusy`（与 `flit_cbusy_src`）再 `on_read_dat()`。
- 顶层环里的 CBusy 传播路径见 `TCsHighWay.cpp:310-346`（只有"抬高"），`TNetworkInterface.cpp:711` / `TNetworkInterfaceRbrg.cpp:294`（输出 buffer 占用）；本方案要求在这一段**没有别的来源**，当前端口配置满足（`docs/port_aic.toml` 的 `ejectCbusyEn`、`bufCbusyEn` 为 false；顶层环无 ChangeRing）。

### 2.2 AIC 侧

AIC 在 `src/` 里是 `TCrossStation` 上的 AIC 端口（`port_aic.toml`）。需要在 AIC 的读发射路径上加：

1. 每链路在途 5 bit（已有，若目前计数在别处，把入口接过来）。
2. `PcbCore` 实例（每核一个）。
3. 发射准入：原 `inflight < W` 改成 `pcb.can_issue(...)`；`pool_used` 记账按 §1 顺序放在 `++inflight` 前后。
4. DAT 完成路径：每拍 `pcb.on_read_beat(link, flit.flit_cbusy)`；每拍末尾 `pcb.end_complete(...)`。
5. 每 48 个 AIC 拍一个 strobe，先 `pcb.strobe(...)` 再发射。

### 2.3 CHI flit 与配置

- flit 结构：仿真用 `tests/esl_wrapper/compat/chi_common.h` 的 `CHIFlitFields`（`flit_cbusy` 在 99 行、`flit_cbusy_src` 在 100 行），`src/` 用 `include/chi_ring_common.h`。两边字段同名同义。
- **建议新增 `CBUSY_SRC_DIO`**：在 `tests/esl_wrapper/compat/chi_common.h:79` 的 `ECbusySource` 里加一项（`CBUSY_SRC_NONE=0, CBUSY_SRC_NOC_RB=1, CBUSY_SRC_DIO=2`），3DIO 写等级时置它。AIC 侧只认 `CBUSY_SRC_DIO`。这样将来打开 `bufCbusyEn` 也不会把出口 buffer 满误判为链路忙。
- 配置：`TPortConfig`（`include/TPortConfig.h:158` `m_ejectCbusyEn` 一带）增加新开关/参数，读取方式照 `src/TPortConfig.cpp:157` 的 `toml::find_or`。建议项：`lbwEn`、`lbwT1/T2/T3`、`lbwPriv`、`lbwPool`、`lbwHold`、`lbwHoldDiv`。默认关闭 = 行为与今天逐位相同。
- 时钟：Mux 2.5 GHz 与 AIC 1.5 GHz 跨时钟，等级随 flit 走，进入 AIC 再按 AIC 时钟锁存，无需握手。

---

## 3. 今天怎么在 soc_sim 里跑

`soc_sim` 已经实现了 pcb（`alw_sig = 5`）与 lbw（`alw_sig = 4`）。配置走 `collapse_batch.py` 的 robust 第 8 字段（`key=value` 加号连接）：

```bash
export SOC_TOP_DIES=6
L="0:0:1:4:0"                       # dst_win_read:write:port:lookahead:fc_rate —— 前瞻 4，写窗口 0
PCB="pcb:srcfc:$L:sig=pcb+priv=12+pool=12+gate=1+hold=4+hold_div=48+t1=40+t2=64+t3=128"
LBW="lbw:srcfc:$L:sig=lbw+t1=28+t2=48+t3=96+winit=24+wmin=12+wmax=24+grow=12+cut=12"
PSW="psw:srcfc:$L:sig=psw+priv=12+pool=12+epoch_ns=128+k=4+hyst=2"

# 8 场景读（UR/HR1-3，每格 3 个种子）
env SOC_ROBUST_CONFIGS="$PCB" SOC_ROBUST_SCENES=uniform_read,hotspot_read \
    SOC_ROBUST_HOT_PATTERNS=f25n6,f50n6,f50n2 \
    SOC_ROBUST_ORDER_SEEDS=0,1,2 SOC_ROBUST_INJECT_SEEDS=1,2,3 \
    python3 tests/soc_sim/run_soc.py --batch-robust --batch-workers 5 --output out/rwc_x
# 少核 F5
env SOC_ROBUST_CONFIGS="$PCB" SOC_ROBUST_SCENES=uniform_read SOC_ROBUST_ORDER_SEEDS=0,1 \
    SOC_ROBUST_ACTIVE="F5=0,1,2,3,4,5,6,7,8,9" \
    python3 tests/soc_sim/run_soc.py --batch-robust --batch-workers 5 --output out/rwc_x
# 汇总（对 v4/v5 同种子基线）
python3 out/rwc_tools/ana.py out/rwc_x
```

完整验证的脚本与结果：`out/rwc_tools/full.sh`、`out/rwc_tools/full.json`、参考目录 `out/rwc_full_8s`、`out/rwc_full_few`。批量阶段末尾的 `ModuleNotFoundError: matplotlib` 是报告出图缺依赖，所有 run 已完成，可忽略。

单测：

```bash
clang++ -std=c++17 -O2 -Wall -Wextra -Werror -I tests/soc_sim/platform \
  tests/soc_sim/platform/test_link_busy_window.cpp -o /tmp/test_lbw && /tmp/test_lbw   # 打印 ok
```

---

## 4. 怎么判断端口正确

1. **`pcb_first_busy_ns` ≈ 45–73**（第一次检出拥塞的时间）。psw 是 256。若 > 150，先查 3DIO 有没有在写等级。
2. **`pcb_pool_mismatch` = 0**：增量维护的 `pool_used` 与 `Σ max(0, inflight−P)` 每拍相等。不为 0 一定是 `on_issue`/`on_release` 的先后或参数放错。
3. **`lbw_owed_beats_residual` = 0**：所有读都回来了，欠拍计数没有漂移。不为 0 查 REQ 递增与 DAT 递减是否成对（重试不能重复减）。
4. **写场景逐位不变**：`UW` / `HW1–HW3` / `F2w` 应与 `srcfc` 完全相同（makespan、ticks、avg_latency）。变了说明写路径被动了。
5. **回归对比**：

```bash
python3 out/rwc_tools/regress_cmp.py out/rwc_full_8s out/rwc_new_8s \
  uniform_read_pcb_s0 hotspot_read_f50n6_pcb_s1 uniform_write_pcb_s0 ...
```

比较 makespan、ticks、avg_latency、goodput 和 `summary.json` 的 `alw` 全部字段，任一不同即报错退出。

---

## 5. 未决项

1. **地址交织**：本仿真的 HA→链路映射是"12 笔一块"，P=12 与此相关；真实交织下需重调 P、t1/t2/t3。
2. **HBM 延迟**：仿真取 0，空载 RTT 109.5 ns 是下界；真实延迟下 `W_min = 80×RTT/512` 会超过 24，P+S 上限可能要从 24 抬高。
3. **`CBUSY_SRC_DIO`** 需要 `src/` 与 `compat` 两边同时加，合并前要确认没有别的地方按"任意非零 cbusy_src"分支。
4. **顶层 3DIO 是合成设备**（真实 top manyring 无 3DIO ConnectDev），硬件取值待确认。
5. 硬件侧确认 3DIO 能否对每条链路维护欠拍计数，是本方案唯一的硬件前提（见 design §8）。
