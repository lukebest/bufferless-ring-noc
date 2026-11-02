# srcfc_pcb 平移手册（给自动编码 agent）

目标：把 `srcfc_pcb`（读侧源端流控：私有窗 + 共享池 + 3DIO 链路忙等级门控）移植到**另一个全量
ESL model**（同样有 `src/`、`lib/`，版本可能不同）。

本文写给一个**没有本会话上下文**的编码 agent。它分两部分：

- **已验证的落点**：本仓库（`totem_v2_chi_ring`，2026-11-02）把该方案实现在 `include/TSrcfcPcb.h`
  与 `TBridge` 里，跑过下面 §8 的所有数据。这部分写"这里实际是什么"，带文件:行号。
- **必须自己确认的部分**：目标仓库的桥/端口/配置体系可能完全不同。凡是函数名、行号、方向判断，
  都给了搜索方法和判据，而不是让你照抄路径。

行号是 2026-11-02 这棵树上的。**不要信行号，信函数名和注释**：`src/TBridge.cpp` 里每个钩子
都带 `srcfc_pcb:` 注释，`grep -n "srcfc_pcb" src/TBridge.cpp` 一次列出全部钩子位置——这是最省的
定位手段，移植时沿用这个约定。

---

## 0. 工作方式（先读这段）

1. **先读后写。** 每次改文件前先完整读到相关函数；不要根据函数名猜行为。
2. **小步前进，频繁编译。** 每一步改完就编译，编译不过不要继续下一步。
3. **默认关闭。** 所有新逻辑必须由一个开关控制，默认关；关闭时结果必须与改动前**逐位相同**。
4. **不要发明 API。** 目标仓库里没有的函数、字段、配置项一律不加（除非本文明确要求新增）。
5. **不碰 `lib/`。** 外部依赖，不在范围内。
6. **遇到本文未覆盖的情况：停下来，写清楚你看到什么、为什么要停，交回报告。** 不要猜一个"合理做法"。
7. 每完成一步，在 `PORT_LOG.md`（新建在目标仓库根目录）追加一行：步骤号、改了哪些文件、验证结果。
8. 每改一个文件先跑一次全量 grep（大仓库用 `rg`），确认**同一字段没有第二处写入者**再动手。
   本方案两次踩坑（`flit_cbusy` 的其他来源、`m_flitToCs` 的单槽）都是靠这一步提前发现的。

### 必须先回答的 8 个问题（不知道答案就不要动代码）

在目标仓库里用 `grep` / `rg` 找到并记录下来。"本仓库答案"一列是已验证的事实，**不是目标仓库的保证**：

| # | 问题 | 怎么找 | 本仓库答案（已验证） | 为什么重要 |
| --- | --- | --- | --- | --- |
| Q1 | CHI flit 结构体在哪，`flit_cbusy` / `flit_cbusy_src` 字段叫什么 | `grep -rn "flit_cbusy" --include=*.h*` | 在 DAT flit 结构里（`CHIDatInfo`）。仓库内可见的那份在 `tests/esl_wrapper/compat/chi_common.h:99-100`；全量构建用外部 `chi_interface` 头，两者字段同名（本仓库代码已编译通过，可直接用这两个名字） | 等级信号的载体 |
| Q2 | `flit_cbusy` 的枚举源标记有哪些 | `grep -rn "CBUSY_SRC" --include=*.h*` | 只有 `CBUSY_SRC_NONE=0` / `CBUSY_SRC_NOC_RB=1`（`tests/esl_wrapper/compat/chi_common.h:79`），且**在 tests/ 下**——所以不改枚举，用裸常量 `srcfc_pcb::kCbusySrcDio = 2`（`include/TSrcfcPcb.h:27`） | 判断是否需要新增源标记 |
| Q3 | AIC 侧"决定发下一笔读请求"的代码在哪 | `grep -rn "preXfer\|pick_NI_to_insert" --include=*.cpp` | 不是生成器，是 **AIC 端口的桥**：`TBridge::preXfer()` 的 `Req_CHANNEL` 分支（`src/TBridge.cpp:347`），实现在 `pcb_admit_req`（`:229`） | AIC 侧窗口逻辑的落点 |
| Q4 | 3DIO 设备在模型里怎么表示 | `grep -rn "0x50\|3DIO\|is3DioPort" --include=*.h* --include=*.cpp` | 顶层 die 的 0x50..0x57 **每个端口一个 `TBridge`**（实例名如 `top1_1x2bridge_0x10057`），一桥恰好一条链路。注意：`devTypeByPort()` 把这些端口报成 **COC**，底层 die 的 0x100.. 另有一组 3DIO 桥；角色判定必须用 `m_dieType`+原始端口号（§5.1） | 3DIO 侧状态挂哪；判错会一个 Dio 都没有，或把底层桥也算进来 |
| Q5 | 读请求下行的落点：环 → 3DIO 设备 | 3DIO 桥"发给设备"的函数 | `TBridge::sendFlitOutFromNI()` 的 `Req_CHANNEL`，**在 `chi_send_req` 之前**（`src/TBridge.cpp:700-706`）；此时 credit 已确认，flit 确实会下行 | 计数器递增点 |
| Q6 | 读数据上行的落点：3DIO 设备 → 环 | 3DIO 桥"从设备取 flit 送进环"的函数 | `TBridge::storeFlitFromOutside()` 的 `Dat_CHANNEL`，**`chi_get_flit` 之后、`new NetworkFlit` 之前**（`src/TBridge.cpp:639-650`）。3DIO 桥是"设备侧"，方向与 AIC 相反 | 等级写入点 + 递减点 |
| Q7 | 一笔读要回来的 64 B 拍数从哪个字段读 | `grep -rn "flit_paid" --include=*.h* --include=*.cpp` | `Reqflit->flit_paid` **就是拍数**；实现仍保留 `beats == 0 \|\| beats > 64 → read_beats(8)` 的钳位（`src/TBridge.cpp:701-704`） | 计数器递增的量 |
| Q8 | 构建入口 | `ls src/Makefile Makefile* CMakeLists.txt 2>/dev/null` | `python3 tests/soc_sim/run_soc.py --build-only --jobs N`（编译 `src/`+`tests/esl_wrapper/`），仿真同一入口 | 编译验证 |

把这 8 个答案写进 `PORT_LOG.md` 开头。**如果 Q3 或 Q4 找不到明确落点，停下报告**——这两个位置决定
整个移植是否可行。

**目标模型可能不同的地方（本仓库踩过的）：**

- 顶层 die 的 0x50..0x57 在 `m_top->devTypeByPort()` 眼里是 **COC**，不是 `T_3DIO`；底层 die 还有
  自己的 0x100.. 一组 3DIO 桥。角色判定不能只靠设备类型（见 §5.1）。
- AIC 桥没有独立的"每拍"入口，用 `work_phase()` 的循环当 AIC 拍（见 §5.5）。
- 一个"核"在 ESL 里是**两个 AIC 端口**（两个桥），所以参数默认值是**每端口**的（见 §1）。

---

## 1. 方案是什么（一分钟版）

两条链路：

```
读请求下行（top → 3DIO → bottom）
   → 3DIO 桥该链路"欠拍计数" cnt += 这笔读要回来的 64B 拍数

读数据上行（bottom → 3DIO → top）
   → 按 cnt 算 2 bit 等级 level ∈ {0,1,2,3}，写进每一拍读 DAT 的 flit_cbusy
   → cnt -= 1
   → AIC 收到这一拍，若 level ≥ 1，把该链路的 hold 计数装成 4（每 48 个 AIC 拍减 1）

AIC 发读请求时（每条链路 L）：
   允许 = inflight[L] < P  或  (pool_used < S 且 hold[L] == 0)
   inflight[L] ≥ P 时算借用：pool_used += 1
   一笔读的最后一拍回来：若在途曾 > P，pool_used -= 1
```

参数（本仓库已验证的默认值，`srcfc_pcb::RunParams`）：

| 参数 | 值 | 单位 | 说明 |
| --- | ---: | --- | --- |
| P (`priv`) | 6 | 笔/链路 | **每 AIC 端口**。一核两端口 → 每核 12 |
| S (`pool`) | 6 | 笔/端口 | **每 AIC 端口**。一核两端口 → 每核 12；P+S 每端口 12、每核 24 |
| gate | 1 | 等级 | 等级 ≥ 1 即视为拥塞 |
| hold | 4 | strobe | 保持计数装载值 |
| hold_div | 48 | AIC 拍 | 每 48 拍一个 strobe（0.4 ns/拍，`tests/soc_sim/platform/TDaw.h++:202`） |
| t1 / t2 / t3 | 40 / 64 / 128 | **欠读笔数** | 与 `cnt >> 3` 比较（8 拍一笔） |
| read_beats | 8 | 64 B 拍 | `flit_paid` 不是合法拍数时的兜底 |
| beat_shift | 3 | — | 固定，不可配 |
| cnt_max | 4095 | — | 12 bit 饱和 |

**为什么 P/S 是每端口而不是每核**：ESL 里没有"核"对象，一个核 = 两个 AIC 端口 = 两个 `TBridge`。
按端口各给 6/6，两个端口加起来才回到参考实现的每核 12/12（总额 24），总量不变。代价是池不能
跨端口流动：一个端口打满时不能借另一个端口的 6 个名额，可能出现"一端口闲着、另一端口被门控"。
实测差异在大场景里可接受（见 §8：hotspot 比每核共享版慢 4.0%）。**若目标仓库里核是显式对象**，
正确做法是在桥的构造期建一个共享对象（引用计数或工厂持有），让同核的桥共享一个 `PcbCore`；
不要在桥上做跨实例静态指针——反复仿真会有残留状态。本仓库没有这么做，是因为 ESL 的桥生命周期
由仿真器管，跨实例共享的清理点不好放。

为什么这么设计（供你判断"翻译得对不对"）：

- 等级反映的是"这条链路还欠多少读数据"，不是队列深度。它天然包含在途、排队、返程。
- 信号走已有的 CBusy 字段，**不加线**。
- 门控是"快检测 + 一段保持"：检测在几十 ns，保持（4×48 拍）防止一闲下来就被下一波突发借满。
- 只作用于读；写路径不动。

---

## 2. 文件与改动清单（本仓库的实际改动面）

| 动作 | 文件 | 说明 |
| --- | --- | --- |
| 新增 | `include/TSrcfcPcb.h` | §3：从本仓库**逐字复制**，只改 namespace |
| 修改 | `include/TBridge.h` | 新增 `PcbRole` 枚举 + 8 个状态成员 + 4 个诊断计数 + 3 个私有函数声明（`:99-119`） |
| 修改 | `src/TBridge.cpp` | 构造（角色判定/解析参数）、析构（打印）、`work_phase`（strobe/latch）、`preXfer`（准入）、`storeFlitFromOutside`（槽占用跳过 + Dio DAT 印章/递减）、`sendFlitOutFromNI`（Dio REQ 递增 + Aic 收 DAT） |
| 修改 | `provenance/esl-2026-09-22-tagext.json` | 登记 `include/TBridge.h` / `src/TBridge.cpp` 的新 sha256（§11） |

五个钩子函数（本文用这五个名字指代，目标仓库名字一定不同）：

| 钩子 | 本仓库行 | 做什么 |
| --- | --- | --- |
| `TBridge::work_phase` | `198-213` | AIC 每拍：先 strobe，末尾 latch + 不变式自检 |
| `TBridge::preXfer` | `345-347` | AIC 读准入（拒绝时 `continue`，不动 credit） |
| `TBridge::storeFlitFromOutside` | `616-618`, `642-648` | AIC：槽占用时跳过；Dio：DAT 写等级 + 递减 |
| `TBridge::sendFlitOutFromNI` | `700-706`, `722-737` | Dio：REQ 递增；Aic：每拍收 DAT / 最后一拍释放 |
| 构造函数 / 析构 | `163-186` | 角色判定、`from_env()`、结束打印 |

**不要**改：`lib/`、写路径、`srcfc` 本身的令牌桶/限速、任何已有拥塞控制。

---

## 3. 核心头文件（复制，不要重写）

`include/TSrcfcPcb.h` 已经存在且被本仓库的仿真验证过。移植时**把它整份复制到目标仓库**，
只允许改一处：namespace（本仓库是 `totem_v2_chi_ring { namespace srcfc_pcb { ... } }`）。
若目标仓库的 flit 拍长不是 64 B，改 `beat_shift` 的注释含义即可，数值仍由参数推。

不要凭记忆重打这个头文件，也不要"顺手优化"——下面每个细节都在实测中起作用。

### 3.1 真实 API

| 类型 | 成员 | 语义 |
| --- | --- | --- |
| `kCbusySrcDio` | 常量 `= 2` | 写进 `flit_cbusy_src`，标明等级来自 3DIO。不新增枚举（枚举在 `tests/` 下，属 compat 层） |
| `RunParams` | `enabled, priv, pool, gate, hold, hold_div, t1, t2, t3, read_beats, beat_shift, cnt_max` | 运行期参数；`from_env()` 读环境变量（§6） |
| `level_of(p, owed_beats)` | 纯函数 | `owed>>3` 与 t1/t2/t3 比较，返回 0..3 |
| `DioMonitor` | `on_read_req(p, beats)` / `level(p)` / `on_read_dat()` / `owed_beats()` | 一个 3DIO 链路一个。`on_read_dat` 只减 1 拍且不借位 |
| `PcbCore<8>` | `set_params(p)` / `params()` / `reset()` / `can_issue(link, inflight)` / `window_limit()` / `on_issue(link, inflight_before)` / `on_release(link, inflight_before)` / `on_read_beat(link, level)` / `end_complete()` / `strobe(fire)` / `pool_used()` / `level(link)` / `hold(link)` | 一个 AIC 端口一个。模板参数是链路数（8） |
| `Prescaler::strobe(p, aic_cycle)` | 静态 | `hold && hold_div && aic_cycle % hold_div == hold_div - 1` |
| `PcbLatch` | `loads` / `busy` | `end_complete()` 的返回值，只用于诊断 |

注意新版与旧版草稿的签名差异（照旧版写会编译不过）：

- `PcbCore` **持有** `RunParams`：`reset()` 是 `*this = PcbCore()`，会把参数一并抹回默认值。
  所以顺序永远是 **先 `reset()`、再 `set_params(m_pcbParams)`**（本仓库构造函数
  `src/TBridge.cpp:174-176` 就是这个顺序）；环境变量覆盖才不会丢。反复仿真时同样先 reset 再 set。
- `can_issue(link, inflight)`、`on_issue(link, before)`、`on_release(link, before)`、
  `strobe(fire)`、`end_complete()` 都**不再接收 `Params` 参数**。
- `DioMonitor` 仍需 `p`（它不持有参数）。

**未交付的东西**：参考头 `tests/soc_sim/platform/LinkBusyWindow.h` 里还有 `Params`、`CoreWindow`
（`srcfc_lbw` 方案的窗口类）。本仓库交付的 `include/TSrcfcPcb.h` **有意不含**它们——同进程里两套
方案并存会让人误改。目标仓库若也要移植 lbw，另开一个头文件。

### 3.2 不能走样的语义

- `on_issue` 的 `inflight_before` 是**加一之前**的值：第 7 笔（P=6）算借用。
- `on_release` 的 `inflight_before` 是**减一之前**的值：借来的那笔完成时它仍 ≥ P+1。
- 每拍先 `strobe` 再发请求；每拍末尾 `end_complete`。锁存是**寄存**的：本拍收到的等级，
  下一拍发射才生效。
- 同拍多拍：取最大等级；hold 只装一次。
- 计数器饱和在 `cnt_max`（4095），饱和不回绕。

---

## 4. 3DIO 侧集成（第一个改动点）

### 4.1 找到位置并确认方向

按 Q5/Q6 的答案，在目标模型里定位两个函数（本仓库都是 `TBridge` 的成员）：

- **A：读 REQ 从顶层环交给 3DIO 设备**（"下行"）。本仓库：`sendFlitOutFromNI()` 的 `Req_CHANNEL`。
- **B：读 DAT 从 3DIO 设备交给顶层环**（"上行"）。本仓库：`storeFlitFromOutside()` 的 `Dat_CHANNEL`。

**3DIO 桥的方向与 AIC 桥相反，这是本方案最常见的错误。** 3DIO 桥是"设备侧"：从设备取 flit 的
函数（`storeFlitFromOutside`）对应"设备→环"，即读数据上行；把 flit 交给设备/信用的函数
（`sendFlitOutFromNI`）对应"环→设备"，即请求下行。

判断方法：看 `chi_get_flit` / `chi_send_*` 出现在哪个函数里，以及 flit 的 src/dst 属于哪一侧。
本仓库 `storeFlitFromOutside` 里 `assert(chi_get_flit(...))` 之后立刻 `new NetworkFlit(pChiFlit)`、
再 `initializeRoutingInfo` 把路由装进环，所以它是"设备→环"。

**写反的症状**：计数器单调增长，或在另一个桥上恒 0。§4.6 给了唯一的判据。

### 4.2 加状态与链路号

每条 3DIO 链路一个 `DioMonitor`。挂法：

- 若 3DIO 是"每链路一个对象"（本仓库：每 3DIO 端口一个 `TBridge`，天然一桥一链路），直接作成员。
- 若是"一个对象管多条链路"，用 `std::array<DioMonitor, N>`，索引用链路号。

链路号必须与 AIC 侧 `m_pcbInflight[]` 用同一套编号。本仓库两边都用 **`0x50..0x57` 减 0x50**：

- 3DIO 桥（构造时一次）：`rawPort = m_pSocCfg->m_pDaw->getPortId(m_portId)` → `link = rawPort - 0x50`。
- AIC 桥（每笔读）：`getPortId(flit->m_nocRouterInfo.m_localDiePortId)` → 落在 0x50..0x57 才是
  跨 die 读，`link = localPort - 0x50`。

**不要**为了求链路号在运行期调 `getPaPort`：compat 构建（`tests/esl_wrapper/compat/TDaw.h++:53`）里
它会抛 `unsupported`。`getPortId` 两种构建都有（platform `TDaw::getPortId`，compat 同签名）。

### 4.3 改 A：REQ 下行时递增

在"REQ 确实交给设备"的那一点，且**只对读**。本仓库写法（`src/TBridge.cpp:700-706`）：

```cpp
if (m_pcbRole == PcbRole::Dio && cur_flit->Reqflit->flit_opcode == 0) {
    uint32_t beats = cur_flit->Reqflit->flit_paid;
    if (beats == 0 || beats > 64) beats = m_pcbParams.read_beats;   // 见下
    m_pcbDio.on_read_req(m_pcbParams, beats);
}
chi_send_req(*(cur_flit->Reqflit), default_portID, sub);
```

判据：递增点必须在**该读请求确实已经下行之后**（credit 已确认、马上 `chi_send_req`），
不能在"环上准备发出"就提前加——请求被环丢弃时计数器永远回不来。

**关于 `flit_paid`**：本仓库里它就是该读要回来的 64 B 拍数（不是旧稿说的"无关字段"）。流量发生器
在 `tests/soc_sim/platform/TrafficGen.h:1034` 用 `req.flit_paid = beats_per_txn`
（`bytes_per_txn / beat_bytes` = 512/64 = 8）写入，整条路径上没有第二处写它，到 3DIO 桥时仍是 8。

实现仍保留 `beats == 0 || beats > 64 → read_beats` 的钳位作为**防御**：因为这里的 8 恰好等于
`read_beats`，两条分支在本仓库数值上完全一致，**这套跑法其实没有真正走到钳位分支**。所以：

- 不要因为"它就是拍数"删掉钳位——目标仓库若用字节数或 flit 数填 `flit_paid`，钳位是唯一的护栏。
- 也不要以为钳位已被验证。若目标仓库的 `flit_paid` 单位不同，先在一个单核读场景里把
  `flit_paid` 和实际 DAT 拍数各打一次日志，确认单位后再决定用哪个分支。

### 4.4 改 B：DAT 上行时写等级并递减

在 B 点，分两步，顺序不能反（本仓库 `src/TBridge.cpp:642-648`）：

```cpp
CHIDatInfo* pChiFlit = new CHIDatInfo();
assert(chi_get_flit(chn_type, pChiFlit, default_chi_port, sub));
if (m_pcbRole == PcbRole::Dio) {
    pChiFlit->flit_cbusy     = m_pcbDio.level(m_pcbParams);   // 1) 先算等级：此时 cnt 还没减
    pChiFlit->flit_cbusy_src = srcfc_pcb::kCbusySrcDio;
    m_pcbDio.on_read_dat();                                   // 2) 这一拍已从设备端口取走，不再欠
}
newFlit = new NetworkFlit(pChiFlit);
```

- **只对读 DAT 计**：本仓库这条路径上到达 3DIO 桥的设备→环 DAT 只有读数据（写走 AIC 侧 DAT 下行），
  所以没加 opcode 判断；目标仓库若同一分支也承载别的 DAT，必须补判断，否则写场景会变。
- **递减绑定的是"这一拍离开设备端口"**，不是"环已经收下"：本仓库在 `chi_get_flit` 之后立刻调用，
  之后 `m_flitToCs` 的写入按该函数注释是"保证成功"。这是有意的简化（少一层状态），代价是
  3DIO 桥的 `m_flitToCs` 槽必须保证每拍都会被 `preXfer` 清空——所以 §5.2 的门控只加在 AIC 桥上，
  **绝不能加到 Dio 桥**，否则 3DIO 侧会出现"取走一拍但没送进环"，`owed_beats` 偏小而等级偏低。
- 若目标模型没有"取走即保证送达"的语义，改成在真正入环成功之后再减；两种都行，但递增和递减
  必须覆盖同一个集合。若在"被拒/放回队列"的分支也算递减，计数器会越来越小、最终恒 0，
  表现为"门永远开着、完全没效果"（不崩，结果等于 baseline）。

### 4.5 `flit_cbusy` 的来源标记（Q2）

- 本仓库：不加枚举，写 `kCbusySrcDio = 2`（`include/TSrcfcPcb.h:27`）。理由：compat 枚举在
  `tests/` 下，改它就越过了 `include/src` 边界。
- AIC 侧**不**按 `flit_cbusy_src` 过滤（本仓库实现直接读 `flit_cbusy`）。理由见下条：
  这条路径上没有别的写入者，加过滤只增加出错面。目标仓库若已有该字段的使用者，再按源过滤。
- 若目标仓库没有源标记字段：可以只写 `flit_cbusy`，但**必须先确认**这条路径上没有别的模块抬高
  CBusy。检查方法：`grep -rn "flit_cbusy" src/ include/`，逐处看是否落在"3DIO → AIC"这段上；
  再看 AIC 端口与 3DIO 端口的 `ejectCbusyEn` / `bufCbusyEn` 是否关闭（本仓库 `docs/port_3dio.toml:11,13`
  与 `docs/top_ring_cfg/ring_cfg/port_aic.toml:10` 都是 `false`；环上只有 `TCsHighWay` /
  `TNetworkInterface` 抬高 CBusy，且不在这一段）。若有关闭不了的来源，**停下报告**。

### 4.6 计数器标定（必做的唯一判据）

**不要用"owed_beats / 在途笔数 ≈ 8"这条旧规则。** 底层 die 走 128 B flit，同一笔读在 3DIO 侧的
64 B 拍数与 AIC 侧登记的拍数不必相等，而且在途笔数本身也在变；按这个比值判断，单位正确时也可能
落不到 8 附近，会把对的实现误判成"单位错了"。本仓库没有把这条比值作为判据（也没有记录过它的实测值）。

正确判据只有两条：

1. **会涨会落**：跑单核均匀读，在 3DIO 桥里临时把 `owed_beats()` 每若干拍打进日志，
   曲线必须上下波动；**单调增长或恒 0 都是错的**。
2. **最后回 0**：仿真结束时该桥打印的 `owed_beats=0`（§7）。因为 `on_read_dat` 按拍递减，
   只有"读 REQ 加 8、读 DAT 逐拍减"两边对上了才会归零。

再看等级分布是否合理：满载链路上 `owed_beats >> 3` 应明显超过 t1(40)，即本应出现 level 1 以上；
若 `owed_beats` 明显非零而 level 恒 0，说明 `level_of` 的 `beat_shift` 或阈值单位被改过
（本仓库 `beat_shift = 3`，即 8 拍折 1 笔）。

---

## 5. AIC 侧集成（第二个改动点）

### 5.1 找到位置并判定角色（Q3）

本仓库的 AIC 侧是**端口的桥**，不是生成器：读请求由设备侧送进 AIC 桥的 `m_flitToCs` 单槽，
再在 `preXfer()` 里交给 NI。所以窗口逻辑放在桥上，用不上生成器的 `outstanding`。

**角色判定（本仓库已验证的写法）**：

```cpp
m_pcbParams = srcfc_pcb::RunParams::from_env();
if (m_pcbParams.enabled && m_top != nullptr && m_pSocCfg != nullptr) {
    const uint32_t rawPort = m_pSocCfg->m_pDaw->getPortId(m_portId);
    if (m_pSocCfg->m_dieType == soc_platform::DIE_TYPE::AI_TOP_DIE && rawPort >= 0x50 && rawPort <= 0x57) {
        m_pcbRole = PcbRole::Dio;
        m_pcbLink = rawPort - 0x50;
    } else if (m_top->devTypeByPort(m_portId) == chi_interface::AIC) {
        m_pcbRole = PcbRole::Aic;
        m_pcbCore.reset();
        m_pcbCore.set_params(m_pcbParams);
    }
}
```

**必须用 `m_dieType` + 原始端口号判 3DIO，不能只用 `devTypeByPort`**：顶层 die 的 0x50..0x57 在
`devTypeByPort()` 眼里是 **COC**，永远不会返回 `T_3DIO`；而底层 die 的 0x100.. 是另一组 3DIO 桥
（`is3DioPort` 同时认这两段），它们不该加入窗口——只有链路"上端"才计拍。AIC 仍可按设备类型判。

在途计数：本仓库用 `uint32_t m_pcbInflight[8]` + `std::unordered_map<uint32_t, PcbTxn> m_pcbTxn`
（txnid → {link, 剩余拍数}）。桥本来就能看到 REQ 和该 txn 的每一拍 DAT，不需要额外接线。

### 5.2 为什么 AIC 准入**不能**放在 `storeFlitFromOutside`

`m_flitToCs` 每个通道每个子通道**只有一个槽**：

```
storeFlitFromOutside:  chi_check_flit？ → chi_get_flit → 装路由 → m_flitToCs[ch][sub] = newFlit
preXfer:               m_flitToCs[ch][sub] → 推 NI → flit = nullptr
```

如果在 `storeFlitFromOutside` 里做门控，被拒的 flit 仍占着槽；下一拍 `storeFlitFromOutside` 会
再从设备端口读一个 REQ 写进同一个槽——**前一个被门控的读被覆盖丢失**。不崩、不报错，只是少发
请求且 `m_pcbTxn` 残留（`txn_residual` 变大，AIC 侧在途数永不下降 → 最终死锁）。

所以必须拆成两步：

1. **`storeFlitFromOutside` 入口**：槽非空就 `continue`，不读新 flit（让请求留在设备端口 = 天然反压）。
2. **`preXfer`**：真正做准入，拒绝时 `continue`（flit 留在槽里，下拍重试）。

本仓库实现（`src/TBridge.cpp:616-618` / `:225-227` / `:345-347`）：

```cpp
// storeFlitFromOutside，循环体第一句（在 chi_check_flit 之前）
if (pcb_req_blocked(chn_id, sub)) continue;              // Aic 且槽非空

// preXfer，取到 flit 之后
if (chn_type == Req_CHANNEL && !pcb_admit_req(flit)) continue;
```

### 5.3 准入与记账

```cpp
bool TBridge::pcb_admit_req(NetworkFlit* flit) {
    if (m_pcbRole != PcbRole::Aic || flit->Reqflit->flit_opcode != 0) return true;   // 只读
    const uint32_t localPort = m_pSocCfg->m_pDaw->getPortId(flit->m_nocRouterInfo.m_localDiePortId);
    if (localPort < 0x50 || localPort > 0x57) return true;    // 只有跨 die 读用 3DIO 链路
    const uint32_t link = localPort - 0x50;
    if (!m_pcbCore.can_issue(link, m_pcbInflight[link])) return false;
    const uint32_t before = m_pcbInflight[link];
    m_pcbCore.on_issue(link, before);                         // 传加一之前的值
    if (before >= m_pcbParams.priv) ++m_pcbBorrowIssues;
    ++m_pcbInflight[link];
    m_pcbTxn[flit->Reqflit->flit_txnid] = {link, m_pcbParams.read_beats};
    return true;
}
```

- **拒绝分支什么都不能动**：不能在 `m_credits_sent.at(chn_id).at(sub)--` **之后** `continue`。
  `preXfer` 里推 NI 之后紧跟着 `assert(m_credits_sent > 0); m_credits_sent--;`，
  在减完之后拒绝会让信用永久少一个（发送侧以为还有一个在途，实际没有）→ 慢慢死锁。
  拒绝必须在 `pick_NI_to_insert` **之前**、任何 credit 操作之前。
- 同 die 读（`m_localDiePortId` 落在 0x00..0x13 / 0x40..0x4f）不经过 3DIO，不设窗口。
- `m_pcbTxn` 的拍数用 `read_beats`，与 §4.3 里 3DIO 侧计入的拍数同值。两边必须一致：
  3DIO 侧加了几拍，AIC 侧就要等几拍才会释放，否则要么 `txn_residual` 残留，要么提前归还。
  **本仓库这里有一个潜在的坑**：3DIO 侧用的是 `flit_paid`（钳位后），AIC 侧固定用
  `read_beats`。当前两者都是 8 所以没问题；若把 `SRCFC_PCB_BEATS` 或事务大小改了，
  3DIO 侧会变成 16 而 AIC 侧仍登记 8 → 每笔读只等一半的拍就释放。改事务大小必须两处一起改，
  或把 3DIO 侧实际的 `beats` 通过 flit（比如 `flit_paid`）传到 AIC 桥再登记，而不是各算各的。

### 5.4 收 DAT 与释放

AIC 桥的 DAT 来自 NI（`sendFlitOutFromNI()` 的 `Dat_CHANNEL`，注意与 3DIO 桥的
`storeFlitFromOutside` 不是同一个函数）。本仓库 `src/TBridge.cpp:722-737`：

```cpp
if (m_pcbRole == PcbRole::Aic) {
    auto it = m_pcbTxn.find(cur_flit->Datflit->flit_txnid);
    if (it != m_pcbTxn.end()) {
        const uint32_t link = it->second.link;
        m_pcbCore.on_read_beat(link, cur_flit->Datflit->flit_cbusy);   // 每拍都传，同拍取最大
        if (it->second.beats_left) --it->second.beats_left;
        if (it->second.beats_left == 0) {
            m_pcbCore.on_release(link, m_pcbInflight[link]);           // 先归还（传减一之前的值）
            if (m_pcbInflight[link]) --m_pcbInflight[link];            // 再减计数
            ++m_pcbBeatsReleased;
            m_pcbTxn.erase(it);
        }
    }
}
```

顺序不能反：先 `on_release` 再 `--inflight`，否则借用归还判断会错，`pool_used` 一直漂。
`m_pcbBeatsReleased` 名字叫 beats，实际记的是**完成的事务数**（打印成 `released_txns`），
别拿它当拍数用。

### 5.5 每拍顺序与锁存

AIC 桥没有独立时钟回调，用 `work_phase()` 的 `while (m_ringTime_work < *m_pSocTime)` 当 AIC 拍
（本仓库 `src/TBridge.cpp:198-213`）：

```
每拍开始： if (Prescaler::strobe(params, aic_cycle)) core.strobe(true);  ++aic_cycle;
           —— 必须在发请求之前，让上一拍末尾装的 hold 先减
中间：     sendCredit(); sendFlitOutFromNI();
每拍末尾： latch = core.end_complete();
           if (latch.busy && !first_busy_ns) first_busy_ns = cycle * clk_period;
           if (core.pool_used() != Σ_L max(0, inflight[L] - priv)) ++pool_mismatch;
```

- `m_pcbAicCycle` 随 `work_phase` 每拍自增，与 `m_belongRingCycle_work` 平行；不要直接拿
  `m_belongRingCycle_work` 当 strobe 相位（它另有 `m_freqDivision` 的取模逻辑，混用会让 strobe
  周期不再等于 `hold_div`）。
- 时间单位：`m_pcbFirstBusyNs = m_belongRingCycle_work * m_pSocCfg->m_nocClkPeriod`
  （本仓库 0.4 ns/拍）。
- 如果目标模型"发请求"和"收数据"不在同一个函数里，也必须在**每一拍**的边界上各调用一次，
  并保证"发"发生在"latch"之前。

### 5.6 前瞻（本仓库未移植）

参考实现有 4 项前瞻（端口队头被堵时，在前 4 项里找第一条 `can_issue` 为真的链路先发）。
ESL 的 AIC 桥每通道一个单槽，天然是**严格顺序**，所以本移植没有前瞻：

- 均匀读 makespan 因此 +2.24%（§8.2，时延反而 −49.9%）；hotspot 比每核共享参考慢 4.0%。
- 目标仓库若已有乱序/扫表能力，把它的"上限"改成 `pcb.window_limit()`（= `priv + pool`）即可。
- 若没有：**先不做前瞻**，把 §5.3 当成严格的队头阻塞。功能正确，只是单端口表现略差。
  报告里注明"未实现前瞻"，不要自行发明队列结构。

---

## 6. 配置（只加开关，参数走环境变量）

本仓库实现：`srcfc_pcb::RunParams::from_env()`，在 `TBridge` 构造函数里**每桥调用一次**。

| 变量 | 默认 | 说明 |
| --- | ---: | --- |
| `SRCFC_PCB_EN` | `0` | `1` 打开；为 0 时 `m_pcbRole` 保持 `None`，所有钩子都不执行 |
| `SRCFC_PCB_PRIV` | 6 | 每 AIC 端口私有窗 |
| `SRCFC_PCB_POOL` | 6 | 每 AIC 端口共享池 |
| `SRCFC_PCB_GATE` | 1 | 等级门限 |
| `SRCFC_PCB_HOLD` | 4 | 保持计数装载值（0 = 关掉 hold，直接按等级门控） |
| `SRCFC_PCB_HOLD_DIV` | 48 | 每多少 AIC 拍一个 strobe |
| `SRCFC_PCB_T1` / `_T2` / `_T3` | 40 / 64 / 128 | 欠读笔数阈值 |
| `SRCFC_PCB_BEATS` | 8 | 一笔读的 64 B 拍数（`flit_paid` 钳位后的兜底值） |

**为什么这里不用 toml**：本仓库的 AIC/3DIO 端口 toml 由 `tests/soc_sim/gen_config.py` 生成
（顶层 `port_aic.toml` 还是从 `docs/top_ring_cfg/ring_cfg` 原样复制、并做逐字节一致性校验）。
往 toml 里加 key 会越过 `include/`+`src/` 的改动边界，还会让生成器与 docs 的校验失败。
`TPortConfig` 这边的默认值也要在 `applySection` 里写死一份，否则"库里没这个 key"就不生效。

**目标仓库若本来就有配置系统**，三条即可接上（本仓库模式，`include/TPortConfig.h:158` /
`src/TPortConfig.cpp:157` / `:285`）：

1. `include/TPortConfig.h`：在端口配置类里加成员，声明处给默认值，例如
   `bool m_srcfcPcbEn = false; uint32_t m_srcfcPcbPriv = 6; uint32_t m_srcfcPcbPool = 6;`
2. `src/TPortConfig.cpp` 的 `applySection` 里，逐行 `toml::find_or<bool>(sec, "srcfcPcbEn", m_srcfcPcbEn);`
3. `reset()`/默认值函数里再写一份同样的默认值（库里没有该 key 时走这条）。

之后把 `RunParams::from_env()` 换成"从 `m_portCfg` 读"，构造函数里依然只调用一次。

**不要**把 t1/t2/t3、`beat_shift`、`cnt_max` 做成配置项（除非目标仓库本来就有同类常量表）——
这些做成配置明显增加出错面，且没有对应的调优需求。

---

## 7. 可观测项（必须加，用来判断对错）

本仓库在 `~TBridge()` 里为每个参与（`m_pcbRole != None`）的桥打印**一行**：

```
[srcfc_pcb] <moduleName> role=Dio|Aic link=<n> first_busy_ns=<..> borrow_issues=<..>
            pool_mismatch=<..> released_txns=<..> owed_beats=<..> txn_residual=<..>
```

（实际是一行，上面为排版折行。）字段读法：

| 字段 | 含义 | 期望 |
| --- | --- | --- |
| `role` / `link` | 桥的角色与链路号 | 顶层 0x50..0x57 → `Dio link=0..7`；AIC → `Aic` |
| `first_busy_ns` | 第一次锁存到 level ≥ gate 的仿真时间 | 0 = 从未。实测 46–364 ns（uniform 中位 73），hotspot 48–540 |
| `borrow_issues` | 借用（`inflight ≥ P`）发出的读笔数 | 轻载 > 0；重载可接近 0（本仓库 uniform 每桥 33–78，中位 55） |
| `pool_mismatch` | `pool_used` 与 `Σ max(0, inflight−P)` 不一致的次数 | **必须恒为 0** |
| `released_txns` | 完成并释放的读笔数 | 全部桥之和 = 完成事务数（本仓库 23040） |
| `owed_beats` | 结束时该 Dio 链路的欠拍数（Aic 桥恒 0） | **Dio 桥必须为 0** |
| `txn_residual` | 结束时未释放的 txn 表项（Dio 桥恒 0） | **必须为 0** |

读法很省事：`grep '\[srcfc_pcb\]' <log>` 一个桥一行。Dio 行看 `owed_beats`，Aic 行看
`first_busy_ns` / `borrow_issues`。关闭时**一行都不应出现**（`m_pcbRole == None`）。

可选（本仓库未做，但排查时好用）：在 3DIO 桥里每 N 拍打一次 `owed_beats` 曲线，用于 §4.6 的
"会涨会落"判据；确认方向正确后删掉。

---

## 8. 验收（本仓库实测数据，可按此量级对照）

环境：1 个 bottom die + 6 个 top die，`bytes_per_txn=512`，`txns_per_pair=4`，`bottom_flit_bytes=128`，
flow control 关闭，seed 与 deck 基线一致（uniform s0 / hotspot f50n6 s1）。命令都是
`run_soc.py --batch-robust --output out/pcb_v2_*`。

### 8.1 关闭时逐位不变（第一道关）

| 检查 | 结果 |
| --- | --- |
| `out/pcb_v2_off` 的 `summary.json` 与改动前基线（`out/pcb_base`） | **byte-identical**（`cmp` 通过；3423.2 ns / 17120 ticks / lat 1639.83 / gp 3811.33 完全相同） |
| 关闭时的 `[srcfc_pcb]` 行数 | **0** |
| 写场景 off vs on | `summary.json` **byte-identical**（4712 ns / 23564 ticks / lat 2302.52 / gp 2775.77） |

不通过 → 说明新代码在关闭时仍有副作用（最常见：钩子没判 `m_pcbRole`，或 `flit_cbusy` 被无条件写）。
修到逐位一致再继续。

### 8.2 打开后的行为（本仓库数据）

| 检查 | cell | off | on | 结论 |
| --- | --- | --- | --- | --- |
| 均匀读 | `uniform_read` s0 | 3423.2 ns / 17120 ticks / lat 1639.83 / gp 3811.33 | 3500 ns / 17504 ticks（+2.24%）/ lat 822.32（−49.9%）/ gp 3745.02 | 跑完，无死锁 |
| 热点读 incast | `hotspot_read_f50n6` s1 | 26844.6 ns / 134227 ticks / lat 5978.49 | 14734 ns / 73674 ticks / lat 1785.07 | **makespan −45.1%** |
| 写（不应受影响） | `uniform_write` s0 | 4712 ns / 23564 ticks / lat 2302.52 | 同左 | byte-identical |
| 结构不变式 | 所有运行 | — | 48 个 Dio + 120 个 Aic 桥；`pool_mismatch` 全 0；`txn_residual` 全 0；`released_txns` 合计 23040 = done | 通过 |
| 检测速度 | — | — | `first_busy_ns` 46–364（uniform 中位 73），hotspot 48–540 | 几十 ns 量级 |

参照：`tests/soc_sim` 里的**每核共享**变体（`--alw-sig pcb`，`out/rwc_regress_8s/hotspot_read_f50n6_pcb_s1`）
在同一个 hotspot cell 上 makespan 14166.6 ns。本移植 14734 ns，**慢 4.0%**，仍比无控制低约 45%。
这就是"每端口 P/S + 无前瞻"的代价，属预期。

**数据在哪**：`out/pcb_v2_off`、`out/pcb_v2_on`（uniform）、`out/pcb_v2_hs_off`、`out/pcb_v2_hs_on`
（hotspot）、`out/pcb_v2_w_off`、`out/pcb_v2_w_on`（write）。makespan 在
`<cell>/C/out/phase_summary.csv`，`g_soc_time`/`avg_latency`/`goodput` 在 `<cell>/C/summary.json`。

### 8.3 结构不变式（每个场景都要看）

- `pool_mismatch == 0`
- Dio 桥 `owed_beats == 0`、所有桥 `txn_residual == 0`
- 没有死锁（`done == expected`，本仓库 23040）
- 没有信用/缓冲区泄漏的断言

### 8.4 单元测试（本仓库已提供，实测通过）

`out/rwc_tools/srcfc_pcb_test/test_srcfc_pcb.cpp` 直接 `#include "TSrcfcPcb.h"`（靠 `-I include` 引到
**真实的交付头文件**，不是副本），10 组断言、20,160 次检查：

```bash
cd <repo> && clang++ -std=c++17 -O2 -Wall -Wextra -Werror -I include \
  out/rwc_tools/srcfc_pcb_test/test_srcfc_pcb.cpp -o /tmp/t_srcfc_pcb && /tmp/t_srcfc_pcb
# 输出：ok (20160 checks)
```

覆盖点（移植到目标仓库后应逐条对应）：

1. `level_of` 边界：默认阈值下 319 拍 → 0、320 → 1、511 → 1、512 → 2、1023 → 2、1024 → 3；
   再用一组非默认阈值证明参数生效、不是写死的常数。
2. `DioMonitor`：累加；在 `cnt_max` 饱和不回绕；`on_read_dat` 不借位；成对的加/减回到 0。
3. `PcbCore` 私有与借用（P=6/S=6）：前 6 笔 `pool_used()==0`；第 7 笔借用后为 1；池满拒绝；
   另一条链路仍可用私有名额；`window_limit()==12`。
4. 归还记账：`inflight_before > P` 的完成释放一个池位，`<= P` 的不释放；
   `pool_used == Σ max(0, inflight−P)` 始终成立。
5. 等级与门：`level >= gate` 在 `end_complete()` 锁存并装载 hold；低于 gate 既不装载也不清除；
   没有数据时 `end_complete()` 不改变任何状态；锁存是寄存的（`level()` 在 `end_complete()` 前不变）。
6. hold 相位：`hold=4, hold_div=48`，装载后到第 4 个 strobe 才开门；`Prescaler::strobe` 在
   47/95/143/191 触发、0–46 不触发。
7. `hold==0`：门改看锁存等级。
8. `gate==2`：level 1 不关门，level 2 关门。
9. 随机不变式 2 万步（固定种子 `0x5EED1234`，可复现）：`pool_used` 恒等于导出式、恒 ≤ S、
   无在途下溢；并断言确实发生过借用。
10. `RunParams::from_env()`：默认 `enabled==false`；`SRCFC_PCB_EN=1` 时为 true、其余取默认值。

两个实现细节，移植时照做：

- `reset()` 用整体赋值重建对象（含参数），因此顺序必须是 `reset()` 再 `set_params()`。
- 第 9 条把 `hold_div` 设为 1 再跑随机压力：默认 48 时一个忙拍会让门关约 192 步，
  2 万步内一次借用都不会发生，随机测试就测不到借用路径。不变式本身不变。

### 8.5 已知局限（写进交付说明）

1. 每端口 P=6/S=6 与每核共享 P=12/S=12 不等价（池不跨端口流动）；hotspot 实测 +4.0%。
2. 拍数走常数兜底 `read_beats=8`（本仓库 `flit_paid` 也是 8，两者一致；换事务大小时改
   `SRCFC_PCB_BEATS`，并先确认 `flit_paid` 的单位）。
3. 只处理跨 die 读；同 die 读不经过 3DIO，不设窗口。
4. 无 4 项前瞻：AIC 桥每通道单槽，严格顺序；均匀读 makespan +2.24%（平均时延 −49.9%）。
5. 依赖 `flit_cbusy` 在 3DIO→AIC 路径上无其他写入者（`ejectCbusyEn`/`bufCbusyEn` 为 false）。

---

## 9. 排查表

| 现象 | 最可能的原因 | 查什么 |
| --- | --- | --- |
| 开关打开完全没效果 | ① DAT 上行没写 CBusy；② 递减在"被拒"分支也执行了，cnt 恒 0；③ AIC 侧读到的 `flit_cbusy` 被 NI 清零 | §4.4、§4.5、Q1 |
| 一个 Dio 都没打印 / Dio 数为 0 | **角色用 `devTypeByPort()` 判 3DIO**：顶层 0x50..0x57 报的是 COC，永远不返回 `T_3DIO` | §5.1；应改判 `m_dieType == AI_TOP_DIE && rawPort in 0x50..0x57` |
| Dio 数为 2 倍（96） | 底层 die 的 0x100.. 3DIO 桥也加入了 | §5.1；只有顶层侧计拍 |
| `first_busy_ns` 一直 0 | 等级恒 0：`beats` 为 0（`flit_paid` 没取到且兜底被删）或阈值太大 | §4.3、§4.6 |
| `owed_beats` 结束时非 0 | 递增/递减不成对：请求被丢弃仍加了；或重试时重复减；或 `on_read_dat` 放错分支 | §4.3/§4.4 的判据 |
| `owed_beats` 单调增长不回落 | **DAT 上行方向反了**：把递减/印章放在了 `sendFlitOutFromNI`（环→设备）而不是 `storeFlitFromOutside`（设备→环） | §4.1；单核读一次，看曲线是否回落 |
| `txn_residual` 涨、最终死锁 | ① 被门控的 REQ 被 `m_flitToCs` 覆盖丢失；② `beats_left` 与实际拍数不符（3DIO 加 8、AIC 等别的数）；③ AIC 桥的 DAT 钩子放在了 3DIO 分支上 | §5.2、§5.3、§5.4 |
| 打开后慢慢卡死、信用越来越少 | 在 `m_credits_sent--` **之后**才 `continue` 拒绝 | §5.3；拒绝必须在 `pick_NI_to_insert` 之前 |
| `pool_mismatch != 0` | `on_issue`/`on_release` 传的是加/减**之后**的值；或先减计数再 `on_release` | §5.3/§5.4 顺序 |
| 写场景变慢 | 写路径也被门控了（`flit_opcode` 判断漏，或 DAT 钩子没区分方向） | §5.3、§4.4 |
| 门永远关、死锁 | hold 从不递减（strobe 没接上，或 `Prescaler` 用错了 cycle 计数） | §5.5 |
| 关闭时结果变了 | 钩子没判 `m_pcbRole`，或 `set_params` 没调（默认值不同） | §8.1、§3.1 |
| 单端口退化很多 | 没有前瞻，且 P+S 太小 | §5.6；可把端口 P+S 从 6/6 提到 12/12（等于每核总额翻倍，先量再定） |
| `run_soc.py` 拒绝运行（原始源码与基线不符） | 改了 `include/TBridge.h` / `src/TBridge.cpp` 但没登记 provenance | §11 |

---

## 10. 不要做的事（常见跑偏）

- 不要把等级做成"每笔读一个标记、逐笔判定"——它是**链路级**的共享信号。
- 不要用 Mux FIFO 占用率代替欠拍计数（那是另一种信号，本仓库实测收益很小）。
- 不要把 hold 做成"收到就永久关"——它会饿死链路。
- 不要在 3DIO 侧读取 AIC 侧状态（跨模块反压）；两边只通过 flit 上的 CBusy 耦合。
- 不要在 AIC 侧的 `storeFlitFromOutside` 里做门控（单槽会被覆盖，见 §5.2）。
- 不要在 `preXfer` 里 `pick_NI_to_insert` 之后、`m_credits_sent--` 之后才决定拒绝（信用泄漏）。
- 不要为了求链路号调用 `getPaPort`（compat 构建会抛异常）。
- 不要用"`owed_beats` ≈ 在途笔数 × 8"标定（该比值在单位正确时也未必接近 8，见 §4.6）。
- 不要动 `srcfc` 的令牌桶/限速、也不要动写路径的拥塞控制。
- 不要为了让结果"看起来更好"去调参数；先让结构不变式成立。

---

## 11. 交付报告模板

```
## srcfc_pcb 移植报告
- 目标仓库/分支/构建入口：
- Q1..Q8 的答案（每个一行，带文件:行号）：
- 新增文件：
- 修改文件（每处：文件:行号，改了什么；五个钩子逐条列出）：
- 角色判定方法（Dio / Aic 各一行，说明为什么不会误判到 COC 或底层 3DIO 桥）：
- 链路编号来源（AIC 侧 / 3DIO 侧是否同一函数）：
- 配置开关名与默认值（含 P/S 是每端口还是每核）：
- provenance 登记（改了哪些基线文件、新 sha256 写进哪个 json；或"未改动基线文件"）：
- 8.1 关闭逐位不变：通过 / 未通过（贴对比方式与数据）
- 8.2 场景结果表（场景 / 改动前 / 改动后 / makespan / first_busy_ns）：
- 8.3 不变式：pool_mismatch=… owed_beats=… txn_residual=… 死锁=…
- 8.4 单测：命令与输出
- 未实现项（如前瞻）与原因：
- 停下来过的问题与结论：
```

### provenance 登记（改基线文件时必做）

本仓库 `tests/soc_sim/run_soc.py:30 verify_originals()` 的做法（它在 `build()` 第一行调用，
`--build-only` 也绕不过去）：以 `provenance/esl-2026-09-15.json` 为基线清单，若某文件出现在
`provenance/esl-2026-09-22-tagext.json` 的 `files` 里，就比对该 json 的 `sha256`，否则比对基线
清单的 `sha256`；不一致直接抛
`RuntimeError("Original source differs from the locked baseline: ...")`，连编译都起不来。

因此：

- 改 `include/TBridge.h` 与 `src/TBridge.cpp` 后，必须把这两个条目（已存在）的 `sha256`
  更新为**新文件**的哈希，`baseline_sha256` 保持 `esl-2026-09-15.json` 里的原值。
  `python3 -c "import hashlib;print(hashlib.sha256(open('src/TBridge.cpp','rb').read()).hexdigest())"`。
- 新增的 `include/TSrcfcPcb.h` **不在清单里**，不需要登记（`verify_originals` 只遍历基线清单）。
- 这是**纯数据变更，不影响任何仿真行为**；但它等于显式登记"这两个基线文件被有意修改"，
  报告里要写清楚。目标仓库若没有这类校验，就在报告里写"无 provenance 机制"。

---

## 12. 参考：本仓库的真实实现（结构可抄，路径不要抄）

- 头文件（**逐字复制**）：`include/TSrcfcPcb.h`
- 桥头成员与声明：`include/TBridge.h:99-119`（`PcbRole`、`m_pcbParams`、`m_pcbRole`、`m_pcbDio`、
  `m_pcbCore<8>`、`m_pcbLink`、`m_pcbAicCycle`、`m_pcbInflight[8]`、`m_pcbTxn`、4 个诊断计数、
  `pcb_derived_pool`/`pcb_req_blocked`/`pcb_admit_req`）
- 五个钩子：`src/TBridge.cpp`
  - `work_phase()`（`198-213`）：strobe、latch、`first_busy_ns`、`pool_mismatch`
  - `preXfer()`（`345-347`）：`pcb_admit_req` 拒绝即 `continue`
  - `storeFlitFromOutside()`（`616-618` 槽占用跳过；`642-648` Dio DAT 印章 + 递减）
  - `sendFlitOutFromNI()`（`700-706` Dio REQ 递增；`722-737` Aic 收 DAT / 释放）
  - 构造/析构（`163-186`）：角色判定、`from_env()`、结束时一行打印
- 实现规格（与代码一一对应，可对照抄决策）：`docs/srcfc_ca_model/srcfc_pcb_src_impl_spec.md`
- 参考实现（`tests/soc_sim`，**未在交付路径上使用**，`--alw-sig pcb` 才启用）：
  `tests/soc_sim/platform/LinkBusyWindow.h`、`Mux3dio.h`、`TrafficGen.h`
- 实测数据目录：`out/pcb_v2_{off,on,hs_off,hs_on,w_off,w_on}`；改动前基线 `out/pcb_base`；
  每核共享参考 `out/rwc_regress_8s/hotspot_read_f50n6_pcb_s1`
- 设计方案（为什么这么设计）：`docs/srcfc_ca_model/srcfc_pcb_{design,uarch}.md`

数据量级（仅作 sanity check，目标拓扑不同不要直接对比）：hotspot 读 makespan −45%，均匀读
平均时延 −50%、makespan +2.2%，写逐位不变，首次检测 46–364 ns（对比 psw 的 256 ns 量级）。
