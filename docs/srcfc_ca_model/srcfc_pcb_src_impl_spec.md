# srcfc_pcb 在 include/ + src/ 中的实现规格

2026-11-02 · 目标：把 `srcfc_pcb` 直接实现在 ESL 模型本体（`include/`、`src/`），不依赖 `tests/` 下的任何代码。

本规格基于对 `src/TBridge.cpp`、`src/TMultiRing.cpp`、`include/TPortConfig.h`、`include/chi_ring_common.h`
以及 `tests/esl_wrapper/compat/chi_common.h` 的实际核对。`tests/soc_sim` 里的 `alw_sig==5` 实现只作参考，
交付时不使用（默认 `--alw-sig off`）。

---

## 0. 与参考实现的四点差异（先读，避免照抄错）

| 项 | 参考实现（tests/soc_sim） | 本实现（src/include） | 原因 |
| --- | --- | --- | --- |
| 核的概念 | 一个 core 有 2 个 AIC 端口，共享 P=12 / S=12 | ESL 无 core 概念，一个 AIC 端口一个 `TBridge`；**每端口 P=6 / S=6**，两端口合计 12/24 | 保持每核总量不变；避免跨桥共享状态（生命周期、多次运行残留） |
| 3DIO 计数器位置 | Mux 对象内，每链路一个 | 每个 3DIO `TBridge` 一个（0x50–0x57，一桥一链路） | ESL 中 3DIO 就是桥，天然每链路一份 |
| 请求拦截点 | 生成器发请求前 | `TBridge::preXfer()`（REQ 已进 `m_flitToCs` 单槽，尚未进 NI） | 此时已能读到目标链路，且不消耗设备侧 credit |
| 拍数来源 | 生成器已知 512 B | REQ 的 `flit_paid`（非 0 时），否则常数 8 | ESL 里 `flit_paid` 不是拍数，见 §3.4 |

**注意：** `tests/esl_wrapper/compat/TDaw.h++` 的 `getPaPort` 会抛异常，所以**不要**在运行期调用
`getPaPort` 求链路号；用 `flit->m_nocRouterInfo.m_localDiePortId`（两种构建都已填充）。

---

## 1. 新增文件 `include/TSrcfcPcb.h`

内容与 `docs/srcfc_ca_model/srcfc_pcb_port_playbook.md` §3 相同（已编译验证），增加：

```cpp
namespace totem_v2_chi_ring {
namespace srcfc_pcb {
inline constexpr uint32_t kCbusySrcDio = 2;   // flit_cbusy_src 的取值；compat 枚举在 tests/ 下，不改它

struct RunParams {          // 运行期参数，默认值经仿真筛选
    bool enabled = false;
    uint32_t priv = 6;      // 每 AIC 端口每链路私有在途读
    uint32_t pool = 6;      // 每 AIC 端口共享借入
    uint32_t gate = 1;
    uint32_t hold = 4;
    uint32_t hold_div = 48;
    uint32_t t1 = 40, t2 = 64, t3 = 128;   // 欠读笔数阈值（cnt>>3）
    uint32_t read_beats = 8;               // 一笔读的 64 B 拍数（flit_paid 为 0 时的兜底）
    static RunParams from_env();           // 见 §4
};
} // namespace srcfc_pcb
} // namespace totem_v2_chi_ring
```

其余类（`DioMonitor`、`PcbCore<8>`、`Prescaler`、`PcbLatch`）直接搬 playbook §3，不改逻辑。
`PcbCore` 的 `priv`/`pool` 从 `RunParams` 传入即可，不需要模板参数。

---

## 2. 状态挂在哪

### 2.1 `include/TBridge.h` 新增成员

```cpp
// srcfc_pcb (read-side source flow control). All state is per bridge; nothing is shared across bridges.
srcfc_pcb::RunParams m_pcbParams;              // parsed once in the ctor from the environment
srcfc_pcb::DioMonitor m_pcbDio;                // 3DIO bridge only: read beats owed on this link
srcfc_pcb::PcbCore<8> m_pcbCore;               // AIC bridge only: per-link window/pool/hold
uint32_t m_pcbLink = 0;                        // 3DIO bridge: own link index (own raw port - 0x50)
uint64_t m_pcbAicCycle = 0;                    // AIC bridge: free-running AIC-cycle counter for the strobe
struct PcbTxn { uint32_t link; uint32_t beats_left; };
std::unordered_map<uint32_t, PcbTxn> m_pcbTxn; // AIC bridge: txnid -> link + remaining read DAT beats
// diagnostics (printed once at destruction)
uint64_t m_pcbFirstBusyNs = 0;                 // 0 = never
uint64_t m_pcbBorrowIssues = 0;
uint64_t m_pcbPoolMismatch = 0;
uint64_t m_pcbBeatsReleased = 0;
```

不要新增外部依赖；`<unordered_map>` 已由 TBridge.h 引入。

### 2.2 角色判定（每桥只判一次，构造时缓存）

```cpp
enum class PcbRole { None, Dio, Aic };
PcbRole m_pcbRole = PcbRole::None;
```

构造末尾：
```cpp
if (m_pcbParams.enabled && m_top && m_pSocCfg) {
    const auto dt = m_top->devTypeByPort(m_portId);
    if (dt == chi_interface::T_3DIO) {
        m_pcbRole = PcbRole::Dio;
        m_pcbLink = (m_pSocCfg->m_pDaw->getPortId(m_portId)) - 0x50;   // 0..7
        assert(m_pcbLink < 8);
    } else if (dt == chi_interface::AIC) {
        m_pcbRole = PcbRole::Aic;
        m_pcbCore.reset();
        m_pcbCore.set_params(m_pcbParams);
    }
}
```

`m_pSocCfg->m_pDaw->getPortId(p)` 两种构建都有（platform `TDaw::getPortId`，compat `TDaw` 同签名）。

---

## 3. 三个钩子

### 3.1 AIC：受理（`TBridge::storeFlitFromOutside`，Req 通道）

`m_flitToCs` 每通道每子通道只有一个槽。窗口关上时必须**让请求留在设备端口**，因此：

1. 在 `chi_check_flit` 判断**之前**加槽占用判断（仅当 `m_pcbRole == Aic && enabled`）：
```cpp
if (m_pcbRole == PcbRole::Aic && m_flitToCs.at(chn_id).at(sub) != nullptr) continue;  // slot holds a gated REQ
```
理由：`m_flitToCs` 在 `preXfer` 里清空；若被门控的请求占着槽，再次写入会**丢掉前一个 flit**。

2. 其余逻辑不变：仍然 `chi_get_flit` → `initializeRoutingInfo` → 存入槽。
   `m_nocRouterInfo.m_localDiePortId` 此刻已可用。

### 3.2 AIC：准入（`TBridge::preXfer`，Req 通道）

在 `pick_NI_to_insert` **之前**插入：

```cpp
if (m_pcbRole == PcbRole::Aic && chn_type == Req_CHANNEL) {
    const uint32_t localPort = m_pSocCfg->m_pDaw->getPortId(flit->m_nocRouterInfo.m_localDiePortId);
    if (localPort >= 0x50 && localPort <= 0x57) {                 // only cross-die reads use a 3DIO link
        const uint32_t link = localPort - 0x50;
        const bool isRead = (flit->Reqflit->flit_opcode == 0);    // 0 = read, 1 = write（与生成器一致）
        if (isRead) {
            if (!m_pcbCore.can_issue(link, m_pcbInflight[link])) {
                gated = true;                                     // 见下
            } else {
                const uint32_t before = m_pcbInflight[link];
                m_pcbCore.on_issue(link, before);
                if (before >= m_pcbParams.priv) ++m_pcbBorrowIssues;
                ++m_pcbInflight[link];
                m_pcbTxn[flit->Reqflit->flit_txnid] = {link, m_pcbParams.read_beats};
            }
        }
    }
}
if (gated) continue;   // leave the flit in m_flitToCs; do NOT decrement m_credits_sent
```

`m_pcbInflight` 是 `uint32_t m_pcbInflight[8] = {};`（加在 TBridge.h）。
`gated` 分支必须在 `m_credits_sent--` 之前 `continue`——否则信用会漏。

> 非跨 die 的读（`m_localDiePortId` 落在 0x00–0x13 / 0x40–0x4f）不经过 3DIO，不设窗口。

### 3.3 AIC：读数据返回（`TBridge::sendFlitOutFromNI`，Dat 通道）

在 `chi_send_dat` 成功、`buf.pop_front()` 之后：

```cpp
if (m_pcbRole == PcbRole::Aic) {
    auto it = m_pcbTxn.find(cur_flit->Datflit->flit_txnid);
    if (it != m_pcbTxn.end()) {
        const uint32_t link = it->second.link;
        m_pcbCore.on_read_beat(link, cur_flit->Datflit->flit_cbusy);
        if (it->second.beats_left) --it->second.beats_left;
        if (it->second.beats_left == 0) {
            m_pcbCore.on_release(link, m_pcbInflight[link]);
            if (m_pcbInflight[link]) --m_pcbInflight[link];
            ++m_pcbBeatsReleased;
            m_pcbTxn.erase(it);
        }
    }
}
```

**顺序不能反**：`on_release` 用减一**之前**的在途数，再减计数。
若 `beats_left` 配错（拍数与实际不符），`m_pcbTxn` 会残留、在途不会下降 → 死锁；见 §6 的校验。

### 3.4 3DIO：REQ 下行与 DAT 上行

3DIO 桥上方向与 AIC 相反（3DIO 是"设备"侧）：

- **读 REQ 下行（环 → 设备）**：`sendFlitOutFromNI` 的 `Req_CHANNEL`，`chi_send_req` 之后：
```cpp
if (m_pcbRole == PcbRole::Dio && cur_flit->Reqflit->flit_opcode == 0) {
    uint32_t beats = cur_flit->Reqflit->flit_paid;
    if (beats == 0 || beats > 64) beats = m_pcbParams.read_beats;   // flit_paid 不是拍数时兜底
    m_pcbDio.on_read_req(m_pcbParams, beats);
}
```
- **读 DAT 上行（设备 → 环）**：`storeFlitFromOutside` 的 `Dat_CHANNEL`，在 `chi_get_flit` 之后、
  存入 `m_flitToCs` 之前：
```cpp
if (m_pcbRole == PcbRole::Dio) {
    pChiFlit->flit_cbusy     = m_pcbDio.level(m_pcbParams);
    pChiFlit->flit_cbusy_src = srcfc_pcb::kCbusySrcDio;
    m_pcbDio.on_read_dat();          // accepted into the ring: one beat no longer owed
}
```
> 读 DAT 在 3DIO 桥上是"设备→环"，所以是 `storeFlitFromOutside` 的 Dat 分支，**不是** `sendFlitOutFromNI`。
> 实现时先加临时计数验证方向：单核均匀读时 `owed_beats / 该链路在途笔数` 应≈8；若比值反向增长或恒 0，说明方向选错了。

### 3.5 每拍推进（strobe 与 latch）

AIC 桥没有天然的"每拍"入口，用 `work_phase()` 的循环（`while (m_ringTime_work < *m_pSocCfg->m_pSocTime)`，
`m_belongRingCycle_work` 每拍自增）。在该循环内、`sendFlitOutFromNI()` 之前：

```cpp
if (m_pcbRole == PcbRole::Aic) {
    if (srcfc_pcb::Prescaler::strobe(m_pcbParams, m_pcbAicCycle)) m_pcbCore.strobe(m_pcbParams, true);
    ++m_pcbAicCycle;
}
```

`end_complete`（latch）在**每拍末尾**（`sendFlitOutFromNI()` 之后、循环体结束处）：
```cpp
if (m_pcbRole == PcbRole::Aic) {
    const auto lat = m_pcbCore.end_complete(m_pcbParams);
    if (lat.busy && !m_pcbFirstBusyNs) m_pcbFirstBusyNs = <当前仿真时间 ns>;
    if (m_pcbCore.pool_used() != DerivedPool()) ++m_pcbPoolMismatch;
}
```
`DerivedPool()` = `Σ_L max(0, m_pcbInflight[L] − priv)`，实现为 TBridge 私有小函数。

时间单位：`m_pcbFirstBusyNs` 用 `m_belongRingCycle_work * m_pSocCfg->m_nocClkPeriod`（0.4 ns/拍）。

---

## 4. 开关与参数（只用环境变量，不改 tests/ 下的 toml 生成器）

`RunParams::from_env()` 在 `TBridge` 构造函数里调用一次：

| 变量 | 默认 | 说明 |
| --- | ---: | --- |
| `SRCFC_PCB_EN` | `0` | `1` 打开；**为 0 时所有钩子都不执行，行为与改动前逐位相同** |
| `SRCFC_PCB_PRIV` | 6 | 每 AIC 端口私有窗 |
| `SRCFC_PCB_POOL` | 6 | 每 AIC 端口共享池 |
| `SRCFC_PCB_GATE` | 1 | 等级门限 |
| `SRCFC_PCB_HOLD` | 4 | 保持计数装载值 |
| `SRCFC_PCB_HOLD_DIV` | 48 | 每多少 AIC 拍一个 strobe |
| `SRCFC_PCB_T1/T2/T3` | 40/64/128 | 欠读笔数阈值 |
| `SRCFC_PCB_BEATS` | 8 | 一笔读的 64 B 拍数 |

环境变量方案的理由：用户要求改动只在 `include/` 与 `src/`；而 AIC/3DIO 的 toml 由 `tests/soc_sim/gen_config.py`
生成或从 `docs/` 原样复制，加 toml key 会越界。若以后要进配置系统，再按 `TPortConfig` 的
`toml::find_or` 模式（`include/TPortConfig.h:158` / `src/TPortConfig.cpp:157` / `:285`）补三行即可。

---

## 5. 诊断输出

在 `~TBridge()` 里，仅当 `m_pcbRole != None`：

```
[srcfc_pcb] <moduleName> role=Dio|Aic link=<n>
   first_busy_ns=<..> borrow_issues=<..> pool_mismatch=<..> released_txns=<..>
   owed_beats=<..> txn_residual=<m_pcbTxn.size()>
```

**必须满足**：`pool_mismatch == 0`；关闭时无任何输出。

---

## 6. 验收（按顺序，每步不过就停）

1. **编译**：`python3 tests/soc_sim/run_soc.py --build-only --jobs 6` 通过，无警告增加。
2. **关闭时逐位不变**（最重要）：
   ```
   SRCFC_PCB_EN=0 SOC_TOP_DIES=6 SOC_ROBUST_CONFIGS="off:off:0:0" SOC_ROBUST_SCENES=uniform_read \
     SOC_ROBUST_ORDER_SEEDS=0 python3 tests/soc_sim/run_soc.py --batch-robust --output out/pcb_src_off
   ```
   与 `out/rwc_regress_8s/uniform_read_off_s0`（或任意已有 off 基线）比较 makespan/ticks/latency/goodput，
   **必须完全相同**。不同 → 说明关闭路径仍有副作用。
3. **打开后不崩、不死锁**：`SRCFC_PCB_EN=1`，同一场景跑完，`done == expected`。
4. **方向正确**：单核均匀读，`owed_beats` 稳态应≈该链路在途笔数×8；`first_busy_ns` 应为 0 或很晚
   （单核不该判出拥塞）。若 `owed_beats` 单调增长不回落 → §3.4 方向反了。
5. **有收益**：hotspot 读（`f50n6`，inject seed 1）打开 vs 关闭，makespan 应明显下降；
   `first_busy_ns` 在几十 ns 量级。
6. **写不变**：`uniform_write` 打开 vs 关闭逐位相同。
7. **无残留**：结束时 `txn_residual == 0`（所有读的拍数都对上了）。

---

## 7. 改动清单与来源校验

| 文件 | 改动 |
| --- | --- |
| `include/TSrcfcPcb.h` | 新增（不受 `verify_originals` 检查） |
| `include/TBridge.h` | 新增成员与两个私有函数声明 |
| `src/TBridge.cpp` | 构造函数解析参数；`storeFlitFromOutside` / `preXfer` / `sendFlitOutFromNI` / `work_phase` 四处钩子；析构打印 |

`tests/soc_sim/run_soc.py:verify_originals()` 会比对 `provenance/esl-2026-09-15.json` 与
`provenance/esl-2026-09-22-tagext.json` 里每个文件的新 sha256。修改 `include/TBridge.h` 与 `src/TBridge.cpp`
之后必须把二者加进 `provenance/esl-2026-09-22-tagext.json` 的 `files`（写入新的 `sha256`，
`baseline_sha256` 取 `esl-2026-09-15.json` 里的原值）。这是该文件既定的用途，但等于显式登记
"这两个基线文件被有意修改"。新增的 `include/TSrcfcPcb.h` 不在清单里，无需登记。

**行为等价性**：`SRCFC_PCB_EN` 未设置时，所有新代码路径都不执行；provenance 只影响校验登记，不影响仿真结果。

---

## 8. 已知局限（写进交付说明）

1. 每端口 P=6/S=6 与参考的每核共享 P=12/S=12 不完全等价（池不跨端口流动）。总量一致，实测差异应在噪声内，需验证。
2. 拍数用常数 8 兜底；若目标拓扑事务大小不同，设 `SRCFC_PCB_BEATS`。
3. 只处理跨 die 读；同 die 读不经过 3DIO，不设窗口。
4. 依赖 `flit_cbusy` 在 3DIO→AIC 路径上无其他写入者（已核对：`port_aic.toml`、`port_3dio.toml` 的
   `ejectCbusyEn`/`bufCbusyEn` 均为 false）。
5. 前瞻（4 项）未移植：ESL 的 AIC 桥每个通道有一个单槽，天然是严格顺序。单核读均匀会略慢于参考实现，
   这是预期的、可接受的差异。
