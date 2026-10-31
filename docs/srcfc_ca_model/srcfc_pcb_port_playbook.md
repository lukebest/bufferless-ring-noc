# srcfc_pcb 平移手册（给自动编码 agent）

目标：把 `srcfc_pcb`（读侧源端流控：私有窗 + 共享池 + 3DIO 链路忙等级门控）从本仓库的 soc_sim
移植到**另一个全量 ESL model**（同样有 `src/`、`lib/`，版本可能不同）。

本文写给一个**没有本会话上下文**的编码 agent。请严格按步骤做：每步都有"完成判据"和"出错就停"。
本文不假设目标仓库与本源相同——所有需要定位的东西都给了搜索方法，而不是写死行号。

---

## 0. 工作方式（先读这段）

1. **先读后写。** 每次改文件前先完整读到相关函数；不要根据函数名猜行为。
2. **小步前进，频繁编译。** 每一步改完就编译，编译不过不要继续下一步。
3. **默认关闭。** 所有新逻辑必须由一个开关控制，默认关；关闭时结果必须与改动前**逐位相同**。
4. **不要发明 API。** 目标仓库里没有的函数、字段、配置项一律不加（除非本文明确要求新增）。
5. **不碰 `lib/`。** `lib/` 是外部依赖，不在本次范围。
6. **遇到本文未覆盖的情况：停下来，写清楚你看到什么、为什么要停，交回报告。** 不要"猜一个合理做法"。
7. 每完成一步，在 `PORT_LOG.md`（新建在目标仓库根目录）追加一行：步骤号、改了哪些文件、验证结果。

### 必须先回答的 8 个问题（不知道答案就不要动代码）

在目标仓库里用 `grep` / `rg` 找到并记录下来：

| # | 问题 | 怎么找 | 为什么重要 |
| --- | --- | --- | --- |
| Q1 | CHI flit 结构体在哪，`flit_cbusy` / `flit_cbusy_src` 字段叫什么 | `grep -rn "flit_cbusy" --include=*.h` | 等级信号的载体 |
| Q2 | `flit_cbusy` 的枚举源标记有哪些 | `grep -rn "CBUSY_SRC" --include=*.h` | 判断是否需要新增 `CBUSY_SRC_DIO` |
| Q3 | AIC 侧"决定发下一笔读请求"的代码在哪（traffic generator / source model / AIC 端口） | `grep -rn "dst_win_read\|outstanding\|txns_per_pair" --include=*.{h,cpp,h++}` | AIC 侧窗口逻辑的落点 |
| Q4 | 3DIO 设备在模型里怎么表示（独立 cross station？桥接器？） | `grep -rn "3DIO\|3dio" --include=*.{h,cpp,h++,md} \| head -50` | 3DIO 侧计数器的落点 |
| Q5 | 读请求下行的落点：顶层环 → 3DIO 设备的 REQ 接收 | 3DIO 设备端口的 Req 通道接收函数 | 计数器递增点 |
| Q6 | 读数据上行的落点：3DIO 设备 → 顶层环的 DAT 发送 | 3DIO 设备"从设备取 flit 送进环"的函数 | 等级写入点 + 计数器递减点 |
| Q7 | 一笔读要回来的 64 B 拍数从哪个字段读（`flit_paid`？） | `grep -rn "flit_paid" --include=*.{h,cpp}` | 计数器递增的量 |
| Q8 | 构建入口 | `ls src/Makefile Makefile* CMakeLists.txt 2>/dev/null` | 编译验证 |

把这 8 个答案写进 `PORT_LOG.md` 开头。**如果 Q3 或 Q4 找不到明确落点，停下报告**——这两个位置决定整个移植是否可行。

---

## 1. 方案是什么（一分钟版）

两条链路：

```
读请求下行（top → 3DIO → bottom）
   → 3DIO 侧该链路"欠拍计数" cnt += 这笔读要回来的 64B 拍数

读数据上行（bottom → 3DIO → top）
   → 按 cnt 算 2 bit 等级 level ∈ {0,1,2,3}，写进该拍读 DAT 的 flit_cbusy
   → cnt -= 1
   → AIC 收到这一拍，若 level ≥ 1，把该链路的 hold 计数装成 4（每 48 个 AIC 拍减 1）

AIC 发读请求时（每条链路 L）：
   允许 = inflight[L] < P  或  (pool_used < S 且 hold[L] == 0)
   inflight[L] ≥ P 时算借用：pool_used += 1
   一笔读的最后一拍回来：若在途曾 > P，pool_used -= 1
```

参数（推荐值，来自本仓库的筛选与验证）：

| 参数 | 值 | 说明 |
| --- | ---: | --- |
| P (`priv`) | 12 | 每链路私有在途读笔数 |
| S (`pool`) | 12 | 每核共享借入名额；P+S = 24 |
| gate | 1 | 等级 ≥ 1 即视为拥塞 |
| hold | 4 | 保持计数装载值 |
| hold_div | 48 | 每 48 个 AIC 拍一个 strobe（1.5 GHz 下 32 ns） |
| t1 / t2 / t3 | 40 / 64 / 128 | 欠读**笔数**阈值（cnt>>3 与之比较） |
| 前瞻 | 4 项 | 端口队头被堵时可跳到别的链路（若目标模型没有前瞻，见 §5.5） |

为什么这么设计（供你判断"翻译得对不对"）：

- 等级反映的是"这条链路还欠多少读数据"，不是队列深度。它天然包含了在途、排队、返程。
- 信号走已有的 CBusy 字段，**不加线**。
- 门控是"快检测 + 一段保持"：检测在几十 ns，保持 128 ns 防止一闲下来就被下一波突发借满。
- 只作用于读；写路径不动。

---

## 2. 文件与改动清单

| 动作 | 文件 | 说明 |
| --- | --- | --- |
| 新增 | `include/TSrcfcPcb.h`（或目标仓库已有的私有头目录） | §3 全文照抄，改 namespace |
| 修改 | 3DIO 设备侧（Q5/Q6 的位置） | 3 个调用点：REQ 下行 +、DAT 上行写等级并 − |
| 修改 | AIC 侧发读请求的位置（Q3） | 准入判断、借用记账、完成归还、每拍 latch |
| 修改 | AIC 侧收 DAT 的位置 | 每拍传等级给 `on_read_beat` |
| 修改 | AIC 每拍调度处 | 先 strobe，再发请求；每拍末尾 latch |
| 新增/修改 | 配置读取处 | 一个使能开关，默认 false |
| 新增 | 单元测试（可选但强烈建议） | §8 |

**不要**改：`lib/`、写路径、`srcfc` 本身的令牌桶/限速、任何已有拥塞控制。

---

## 3. 核心头文件（照抄）

把下面内容保存为 `include/TSrcfcPcb.h`。只允许改两处：`namespace` 名（改成目标仓库的命名空间或不加），
以及（若目标仓库的 flit 拍长不是 64 B）改 `beat_shift` 的含义。**其余逻辑一行都不要改。**

> 这段代码已单独抽出并编译验证（`-std=c++17 -Wall -Wextra -Werror` 无警告），冒烟测试通过：
> 等级边界（319/320 拍）、计数器饱和与不借位、私有 12 + 借用 12 后拒绝、忙拍装载 hold、
> 第 4 个 strobe 打开门、归还借入读释放池位。可照抄。

```cpp
#pragma once
// srcfc_pcb: read-side source flow control, per (AIC core, 3DIO link).
//   DioMonitor  one per 3DIO link, top-die side. Counts the read data still owed on the link
//               (beats requested by read REQs going down, minus read DAT beats coming up) and stamps
//               a 2-bit busy level into the CBusy field of every read DAT flit leaving for the top ring.
//   PcbCore     one per AIC core. A private in-flight window P per link plus one shared pool S per core.
//               A link may exceed P only by borrowing, and only while its gate is open (hold == 0).
// The per-link in-flight counter is NOT owned here: it belongs to the existing request-issue logic and
// is passed in. Nothing here depends on any simulator.
#include <algorithm>
#include <array>
#include <cstdint>

namespace srcfc_pcb {

// ---- 3DIO side -------------------------------------------------------------
struct DioParams {
    // Thresholds in read transactions owed on the link. The counter counts 64 B beats and is compared
    // after >> beat_shift (8 beats per 512 B transaction). Constants: do not make them configurable
    // unless the target model already has a place for such constants.
    uint32_t t1 = 40;   // >= t1: level 1
    uint32_t t2 = 64;   // >= t2: level 2
    uint32_t t3 = 128;  // >= t3: level 3
    uint32_t beat_shift = 3;
    uint32_t cnt_max = 4095;  // 12-bit saturating counter
};

inline uint32_t level_of(const DioParams& p, uint32_t owed_beats) {
    const uint32_t txns = owed_beats >> p.beat_shift;
    if (txns >= p.t3) return 3;
    if (txns >= p.t2) return 2;
    if (txns >= p.t1) return 1;
    return 0;
}

class DioMonitor {
 public:
    // A read REQ for `beats` 64 B beats was accepted going towards the bottom die.
    void on_read_req(const DioParams& p, uint32_t beats) {
        cnt_ = std::min<uint32_t>(p.cnt_max, cnt_ + beats);
    }
    // Level to stamp into a read DAT flit leaving for the top ring.
    uint32_t level(const DioParams& p) const { return level_of(p, cnt_); }
    // That DAT beat was accepted by the top ring: one beat is no longer owed.
    void on_read_dat() {
        if (cnt_) --cnt_;
    }
    uint32_t owed_beats() const { return cnt_; }

 private:
    uint32_t cnt_ = 0;
};

// ---- AIC side --------------------------------------------------------------
struct PcbParams {
    uint32_t priv = 12;     // P: private in-flight reads per link
    uint32_t pool = 12;     // S: shared borrow slots per core
    uint32_t gate = 1;      // borrow blocked once the latched level reaches this
    uint32_t hold = 4;      // a busy beat loads hold[L] = hold; 0 disables the hold (gate on level)
    uint32_t hold_div = 48; // hold[L] counts down once per this many AIC cycles
};

// One prescaler per core in hardware. `aic_cycle` is the core's own cycle counter, incremented after
// the strobe is consumed, so the strobe fires on cycles where aic_cycle % hold_div == hold_div - 1.
struct Prescaler {
    static bool strobe(const PcbParams& p, uint64_t aic_cycle) {
        return p.hold && p.hold_div && aic_cycle % p.hold_div == p.hold_div - 1;
    }
};

struct PcbLatch {
    uint32_t loads = 0;  // links whose hold a busy beat reloaded this cycle
    bool busy = false;   // some beat this cycle latched a level >= gate
};

template <uint32_t kLinks = 8>
class PcbCore {
 public:
    PcbCore() { cb_new_.fill(-1); }
    // Private slot, or a borrow while the pool has room and the link's gate is open.
    bool can_issue(const PcbParams& p, uint32_t link, uint32_t inflight) const {
        const bool open = p.hold ? hold_[link] == 0 : cb_lv_[link] < p.gate;
        return inflight < p.priv || (pool_used_ < p.pool && open);
    }
    // Ceiling for a lookahead/scan window. Admission is can_issue, not this value.
    uint32_t window_limit(const PcbParams& p) const { return p.priv + p.pool; }
    // A read was issued on `link`; `inflight_before` is the count before it is incremented.
    void on_issue(const PcbParams& p, uint32_t /*link*/, uint32_t inflight_before) {
        if (inflight_before >= p.priv) ++pool_used_;
    }
    // A read on `link` released its slot; `inflight_before` still counts it.
    void on_release(const PcbParams& p, uint32_t /*link*/, uint32_t inflight_before) {
        if (inflight_before > p.priv && pool_used_) --pool_used_;
    }
    // One read DAT beat on `link` carrying CBusy `level`. Same-cycle beats keep the worst level.
    void on_read_beat(uint32_t link, uint32_t level) {
        const int8_t lv = static_cast<int8_t>(std::min<uint32_t>(level, 3));
        if (lv > cb_new_[link]) cb_new_[link] = lv;
    }
    // End of the AIC cycle: latch this cycle's levels (visible to the next cycle's issue).
    PcbLatch end_complete(const PcbParams& p) {
        PcbLatch r;
        for (uint32_t l = 0; l < kLinks; ++l) {
            if (cb_new_[l] < 0) continue;
            cb_lv_[l] = static_cast<uint8_t>(cb_new_[l]);
            if (cb_lv_[l] >= p.gate) {
                r.busy = true;
                if (p.hold) {
                    hold_[l] = static_cast<uint8_t>(std::min<uint32_t>(p.hold, 255));
                    ++r.loads;
                }
            }
            cb_new_[l] = -1;
        }
        return r;
    }
    // Start of the cycle, before issue: count hold down on the strobe. Returns links still gated.
    uint32_t strobe(const PcbParams& /*p*/, bool fire) {
        uint32_t closed = 0;
        for (uint32_t l = 0; l < kLinks; ++l) {
            if (fire && hold_[l]) --hold_[l];
            if (hold_[l]) ++closed;
        }
        return closed;
    }
    uint32_t pool_used() const { return pool_used_; }
    uint32_t level(uint32_t link) const { return cb_lv_[link]; }
    uint32_t hold(uint32_t link) const { return hold_[link]; }

 private:
    uint32_t pool_used_ = 0;
    std::array<uint8_t, kLinks> cb_lv_{};
    std::array<int8_t, kLinks> cb_new_{};
    std::array<uint8_t, kLinks> hold_{};
};

} // namespace srcfc_pcb
```

**关键语义，移植时不能走样：**

- `on_issue` 的 `inflight_before` 是**加一之前**的值：第 13 笔（P=12）算借用。
- `on_release` 的 `inflight_before` 是**减一之前**的值：借来的那笔完成时它仍 ≥ P+1。
- 每拍先 `strobe` 再发请求；每拍末尾 `end_complete`。锁存是**寄存**的：本拍收到的等级，下一拍发射才生效。
- 同拍多拍：取最大等级；hold 只装一次。

---

## 4. 3DIO 侧集成（第一个改动点）

### 4.1 找到位置

按 Q5/Q6 的答案，在目标模型里定位两个函数：

- **A：读 REQ 从顶层环交给 3DIO 设备**（读请求"下行"）。等价物：3DIO 设备端口的 Req 接收、
  或桥接器把 flit 交给设备的那一步。
- **B：读 DAT 从 3DIO 设备交给顶层环**（读数据"上行"）。等价物：桥接器从设备取 flit
  （`chi_get_flit` 类调用）之后、把 flit 送进环之前。

判断方向的方法：看 flit 的源/目的。A 处 flit 的 src 属于顶层环、dst 属于 3DIO/底层；
B 处恰好相反。**如果分不清哪个是 A 哪个是 B，停下报告**（写反了会导致计数器永远在增长）。

### 4.2 加状态

每条 3DIO 链路一个 `DioMonitor`。放哪：

- 若 3DIO 设备是"每链路一个对象"（如每链路一个 cross station / 每链路一个 NI 实例），
  就直接作为该对象成员。
- 若是"一个对象管多条链路"，用 `std::array<DioMonitor, N>`，索引用链路号。

链路号必须与"AIC 侧用来索引 `inflight[]` 的链路号"是同一套编号（0..7 每 top die）。
目标仓库里通常已有 HA→3DIO 链路的映射函数（本仓库是 `ha_3dio_route(ha_partition, top_die)`
返回 `dio_idx`）。**在 AIC 侧和 3DIO 侧都记录你用哪个函数得到链路号，确保两边一致。**

### 4.3 改 A：REQ 下行时递增

在"REQ 被 3DIO 侧接收/链路接受"的那一点，且**只对读**：

```cpp
// 只在读请求上计数（opcode 判断按目标仓库的写法）
if (读请求) {
    uint32_t beats = flit_paid;                       // 目标仓库的字段名按 Q7
    if (beats == 0) beats = 事务字节数 / 64;           // 兜底：512 B → 8
    monitor[link].on_read_req(p, beats);
}
```

判据：**递增点必须在该读请求确实已经下行之后**（被设备接收 / 进入下行链路队列），
不能在"环上准备发出"就提前加——否则请求被环丢弃时计数器永远回不来。

### 4.4 改 B：DAT 上行时写等级并递减

在 B 点，分两步，顺序不能反：

```cpp
// 1) 先算等级并写入 flit（此时 cnt 还没减）
flit->flit_cbusy      = monitor[link].level(p);       // 0..3
flit->flit_cbusy_src  = CBUSY_SRC_DIO;                // 见 §4.5；没有该枚举就先不加 sourced 判断
// 2) 只有该 flit 真正被顶层环接收（调用返回成功）后，才递减
if (送进环成功) monitor[link].on_read_dat();
// 若被拒（credits 不够 / 放回队列），flit 原样保留，cnt 不变，下一拍重试
```

判据：**递减必须与"被接收"绑定**。若在被拒的分支也减，计数器会越来越小，最终恒为 0，
表现为"门永远开着、完全没效果"（这种错误不会崩，只会让结果等于 baseline）。

### 4.5 `flit_cbusy` 的来源标记（Q2）

- 若目标仓库已有源标记枚举：新增 `CBUSY_SRC_DIO`（值取下一个未使用的整数），B 点写入它。
  AIC 侧只认 `CBUSY_SRC_DIO` 的等级。
- 若没有源标记：可以只写 `flit_cbusy`，但**必须先确认**这条路径上没有别的模块抬高 CBusy。
  检查方法：`grep -rn "flit_cbusy" src/`，逐处看是否在"3DIO → AIC"这段上；再看 AIC 端口与
  top 3DIO 端口的 `ejectCbusyEn` / `bufCbusyEn` / `cbusyAicEn` 之类开关是否关闭。
  若有关闭不了的来源，**停下报告**，不要硬上。

### 4.6 计数器标定（必做）

跑一个最简单的场景：**1 个核、只读、均匀**。稳态下该链路的 `cnt` 应该约等于
"该链路在途读笔数 × 8"（Little 定律）。检查方法二选一：

- 打印 `cnt` 与 AIC 侧 `inflight[L]` 的比值，稳态应在 8 左右（允许 6–10）。
- 或看等级直方图：单核场景不应长时间出现 level ≥ 2。

若比值是 1 或 64 之类的整数量级偏差，说明 `beats` 的单位错了（拍/字节/笔数混用），
**停下来修正单位，再继续**。

---

## 5. AIC 侧集成（第二个改动点）

### 5.1 找到位置（Q3）

目标模型里"每次决定发下一笔读请求"的地方，通常是：

- AIC 的 traffic generator / source model（本仓库在 `TrafficGen::issue`）；
- 或 AIC CHI 端口上的请求发送函数。

如果目标模型**根本没有读窗口/在途上限**（即所有请求一有信用就发），则你还需要补一个
**每 (core, link) 在途计数**：

- 发读请求时 `++inflight[link]`，并记 `txnid → link`；
- 该 txn 的**最后一拍** DAT 回来时 `--inflight[link]`；
- "最后一拍"的判断：该事务剩余拍数为 0 的那一拍（按目标模型的写法）。

这一步没有现成实现可抄时，**先只做计数、不接门控，跑一次确认在途数会涨会落**，再接 §5.2。

### 5.2 改发请求的准入

原来发读请求前的判断（可能是 `outstanding < limit` 或 `inflight < W`）改成：

```cpp
const uint32_t link = link_of(dst);                 // 与 3DIO 侧同一套链路编号
if (!pcb.can_issue(pp, link, inflight[link])) {      // 不满足：本拍不发这笔
    // 保持原代码"队列头不动、下拍重试"的写法，不要丢弃或重排
    return / continue;                               // 按原函数结构
}
// 发出成功之后（不是之前）：
pcb.on_issue(pp, link, inflight[link]);              // 传入加一之前的在途数
++inflight[link];
```

### 5.3 改读数据完成

在 AIC 侧收到读 DAT 的**每一拍**：

```cpp
pcb.on_read_beat(link, flit->flit_cbusy);            // 每拍都传，同拍取最大
```

在该读事务**完成**（最后一拍）时，先归还再减计数：

```cpp
pcb.on_release(pp, link, inflight[link]);            // 传入减一之前的在途数
if (inflight[link]) --inflight[link];
```

顺序不能反：先 `on_release` 再 `--inflight`，否则借用归还判断会错，`pool_used` 会漂移。

### 5.4 每拍顺序与锁存

AIC 每拍的主循环里，顺序必须是：

```
1) if (Prescaler::strobe(pp, aic_cycle)) { for each core: pcb.strobe(pp, true); }
   aic_cycle++;
2) 发读请求（准入用 can_issue，发出后 on_issue）
3) 收 DAT（每拍 on_read_beat；完成时 on_release + 减计数）
4) 每核每拍末尾：pcb.end_complete(pp)
```

如果目标模型的"发请求"和"收数据"不在同一个函数里，也必须在**每一拍**的边界上各调用一次，
并保证"发"发生在"latch"之前。

### 5.5 前瞻（可选）

本仓库的参考实现有 4 项前瞻（端口队头被堵时，在前 4 项里找第一条 `can_issue` 为真的链路先发），
去掉时单核均匀读退化约 12%。

- 若目标 AIC 源已有类似的乱序/扫表能力，把它的"上限"改成 `pcb.window_limit(pp)` 即可。
- 若没有：**先不做前瞻**，把 §5.2 当成严格的队头阻塞。功能正确，只是单核表现略差。
  在报告里注明"未实现前瞻"，不要自行发明队列结构。

---

## 6. 配置（只加一个开关）

推荐做法：参数用 §3 里的默认常数，**只增加一个使能开关**，默认关闭。

- 在目标仓库读配置的地方（`grep -rn "flowCtrl_En\|congestion\|unit_test" --include=*.{toml,csv,cpp,h}`）
  加一项，例如 `srcfcPcbEn`（或沿用目标仓库的命名风格）。
- 关闭时：`DioMonitor` 不计数、不写 CBusy；`PcbCore` 的 `can_issue` 恒真（等价于没有窗口）。
- 若目标仓库有"per-port 配置"体系（本仓库是 `TPortConfig` + toml），开关放在 AIC 端口与
  3DIO 端口两处，或放在全局 flow-control 配置里——**选改动面最小的那个，并写进报告**。

**不要**把 P/S/t1/t2/t3 做成配置项，除非目标仓库本来就有同类常量表；把这些做成配置会显著增加出错面。

---

## 7. 可观测项（必须加，用来判断对错）

在 AIC 侧或统计输出里加 5 个计数（名字保持 `srcfc_pcb_*` 前缀，便于检索）：

| 计数 | 含义 | 期望 |
| --- | --- | --- |
| `srcfc_pcb_first_busy_ns` | 第一次把 level ≥ gate 锁存的时间（仿真时间 ns） | 拥塞场景下几十 ns 量级；若为 0 说明等级没通 |
| `srcfc_pcb_pool_mismatch` | `pool_used` 与 `Σ max(0, inflight−P)` 不一致的次数 | **必须恒为 0** |
| `srcfc_pcb_owed_residual` | 结束时所有链路 `owed_beats` 之和 | **必须为 0**（所有读都回来了） |
| `srcfc_pcb_borrow_issues` | 借用（`inflight ≥ P`）发出的读笔数 | 少核/空闲场景 > 0，重载场景可接近 0 |
| `srcfc_pcb_level_hist[4]` | AIC 锁存到的等级直方图 | 单核几乎全 0；hotspot 应出现 1/2/3 |

这三个"必须"不成立的排查顺序见 §9。

---

## 8. 验收

### 8.1 关闭时逐位不变（第一道关）

同一配置、同一随机种子，开关关闭：
- 完成的事务数、总时延/平均时延、makespan（若有）与改动前**完全一致**；
- 不能出现新的断言、警告、日志。

不通过 → 说明新代码在关闭时仍有副作用（最常见：`on_issue`/`on_release` 被无条件调用，
或者 `flit_cbusy` 被无条件写入）。修到逐位一致再继续。

### 8.2 打开后的行为检查

跑三类场景（目标仓库里能找到的最接近的）：

| 场景 | 期望 |
| --- | --- |
| 单核均匀读 | 不劣化（≤ 2%）；`first_busy` 为 0 或很晚；等级直方图几乎全 0 |
| 单核读单个 HA（热点） | 不劣化（这是静态窗口会退化 +40% 的场景；本方案靠共享池应基本无损） |
| 多核热点读（incast） | 明显改善；`first_busy` 几十 ns；等级出现 2/3 |
| 写场景 | 与关闭时**逐位相同**（本方案不作用于写） |

### 8.3 结构不变式（每个场景都要看）

- `pool_mismatch == 0`
- `owed_residual == 0`
- 没有死锁（所有事务完成）
- 没有信用/缓冲区泄漏的断言

### 8.4 单元测试（建议）

把 §3 的头文件单独编译并跑断言测试，覆盖：

1. `level_of` 边界：`t1*8-1` 拍 → 0，`t1*8` 拍 → 1；`t3` 同理。
2. `DioMonitor`：饱和不回绕；`on_read_dat` 不借位；`residual` 在成对调用后为 0。
3. `PcbCore` 私有/借用：发满 P 笔后第 P+1 笔借用；池满拒绝；另一条链路的私有名额不受影响；
   归还借来的那笔时 `pool_used` 减一，归还私有的不减。
4. hold 相位：`hold=4, hold_div=48`，装载后门关闭到第 4 个 strobe 才打开；strobe 在发射之前。
5. 随机压力 2 万步：每步随机发/还/收拍，断言 `pool_used == Σ max(0, inflight−P)` 且 `≤ S`。

编译命令（按目标仓库的编译器调整）：

```bash
${CXX:-g++} -std=c++17 -O2 -Wall -Wextra -Werror -I include tests/test_srcfc_pcb.cpp -o /tmp/t && /tmp/t
```

---

## 9. 排查表

| 现象 | 最可能的原因 | 查什么 |
| --- | --- | --- |
| 开关打开完全没效果 | ① DAT 上行没写 CBusy；② 递减在"被拒"分支也执行了，cnt 恒 0；③ AIC 侧读的 `flit_cbusy` 被 NI 清零 | §4.4、§4.5、Q1 |
| `first_busy` 一直 0 | 等级恒 0：`beats` 单位错（加了 1 而不是 8）或阈值太大 | §4.6 标定 |
| `owed_residual != 0` | 递增/递减不成对：请求被丢弃仍加了；或重试时重复减 | §4.3/§4.4 的判据 |
| `pool_mismatch != 0` | `on_issue`/`on_release` 传的是加/减**之后**的值；或先减计数再 `on_release` | §5.2/§5.3 顺序 |
| 写场景变慢 | 写路径也被门控了 | §5.2 的 `can_issue` 只对读调用 |
| 死锁 | 门永远关：hold 从不递减（strobe 没接上） | §5.4 |
| 关闭时结果变了 | 新代码在关闭时仍执行 | §8.1 |
| 单核退化很多 | 没有前瞻，且 P+S 太小 | §5.5；可把 P+S 提到 24 |

---

## 10. 不要做的事（常见跑偏）

- 不要把等级做成"每笔读一个标记、逐笔判定"——它是**链路级**的共享信号。
- 不要用 Mux FIFO 占用率代替欠拍计数（那是另一种信号，本仓库实测收益很小）。
- 不要把 hold 做成"收到就永久关"——它会饿死链路。
- 不要在 3DIO 侧读取 AIC 侧状态（跨模块反压）；两边只通过 flit 上的 CBusy 耦合。
- 不要动 `srcfc` 的令牌桶/限速、也不要动写路径的拥塞控制。
- 不要为了让结果"看起来更好"去调参数；先让结构不变式成立。

---

## 11. 交付报告模板

```
## srcfc_pcb 移植报告
- 目标仓库/分支/构建入口：
- Q1..Q8 的答案（每个一行，带文件:行号）：
- 新增文件：
- 修改文件（每处：文件:行号，改了什么）：
- 链路编号来源（AIC 侧 / 3DIO 侧是否同一函数）：
- 配置开关名与默认值：
- 8.1 关闭逐位不变：通过 / 未通过（贴对比方式与数据）
- 8.2 场景结果表（场景 / 改动前 / 改动后 / first_busy / 等级直方图）：
- 8.3 不变式：pool_mismatch=… owed_residual=… 死锁=…
- 8.4 单测：命令与输出
- 未实现项（如前瞻）与原因：
- 停下来过的问题与结论：
```

---

## 12. 参考：本仓库的对应实现（只看结构，不要照搬路径）

- 头文件：`tests/soc_sim/platform/LinkBusyWindow.h`（`DioMonitor`、`PcbCore`、`Params`、`Prescaler`）
- 3DIO 侧两个调用点：`tests/soc_sim/platform/Mux3dio.h`
  - `pump_from(...)` 里 REQ 下行处 `on_read_req`
  - `pop_dat_up_lbw(...)` 里写 `flit_cbusy` 并在成功投递后 `on_read_dat`
- AIC 侧：`tests/soc_sim/platform/TrafficGen.h` 的 `alw_sig == 5` 路径
  - `link_ok()` → `can_issue`
  - `issue()` → `on_issue` + `++link_inflight`
  - `release_link()` → `on_release` + `--link_inflight`
  - `complete()` → 每拍 `on_read_beat`，末尾 `end_complete`
  - `tick()` → 先 `strobe` 再 `issue`
- CBusy 透传的证据链：`tests/soc_sim/platform/Endpoint.h`（`completed_dat_cbusy_`），
  `src/TCsHighWay.cpp`（只抬高 CBusy）、`src/TNetworkInterface.cpp`（bufCbusy）
- 验证数据与文档：`docs/srcfc_ca_model/srcfc_pcb_{design,uarch,esl_handoff}.md`、
  `out/rwc_tools/{area.md,full.json,regress.md}`

本仓库的实测结果（仅供参考量级，目标拓扑不同不要直接对比）：读 incast −24%～−44%、
单核读单 HA 不劣化、写场景逐位不变、首次检测约 50 ns（对比 psw 的 256 ns）。
