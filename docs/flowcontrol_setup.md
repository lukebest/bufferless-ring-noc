# DV200 NoC 源端流控拥塞控制方案与硬件 Setup 分析文档

> 本文档基于 `ESL-CA-Model-Ring` 工程（SystemC ESL 模型）梳理 DV200 芯片 NoC **源端流控（Source-side Flow Control）拥塞控制**的详细方案细节与相关硬件 Setup。
>
> - 模型实现：`MODEL/src/TNetworkInterfaceBase.cpp`、`MODEL/src/TCsHighWay.cpp`、`MODEL/src/TNetwork.cpp`、`MODEL/src/TRingConfig.cpp`、`MODEL/src/TCrossStation.cpp`
> - 配置根目录：`TOP/top_Davinci/export_dv200_12top_2bot/`
>   - Top die 配置：`parameter_AI_top/`
>   - Bottom die 配置：`parameter_AI_bottom/`

---

## 目录

1. [方案概述](#1-方案概述)
2. [源端流控核心算法](#2-源端流控核心算法)
3. [FC 信息在环上的传播机制](#3-fc-信息在环上的传播机制)
4. [静态流控配置下发流程](#4-静态流控配置下发流程)
5. [关联拥塞控制机制](#5-关联拥塞控制机制)
6. [硬件 Setup：环级流控参数](#6-硬件-setup环级流控参数)
7. [硬件 Setup：端口级拥塞控制参数](#7-硬件-setup端口级拥塞控制参数)
8. [硬件 Setup：设备侧 cbusy 相关配置](#8-硬件-setup设备侧-cbusy-相关配置)
9. [参数-寄存器-代码映射表](#9-参数-寄存器-代码映射表)
10. [当前 DV200 配置使能状态汇总](#10-当前-dv200-配置使能状态汇总)
11. [附录：关键代码位置索引](#11-附录关键代码位置索引)

---

## 1. 方案概述

### 1.1 什么是"源端流控"

NoC 环网中，每个 CrossStation（CS）通过 **UP / DOWN 两个 NI 端口**向环内注入 flit。当某个 NI 的注入持续失败（即该 CS 下游/目标方向出现拥塞），该 NI 统计注入失败次数，生成一个 **FC（Flow Control）等级值**，并以 `NetworkFlowCtrl` 特殊 flit 的形式**沿环反向传播**，通告给所有可能向它发送流量（上游源）的 CS。

收到 FC 的源 CS 根据收到的 FC 等级调整本端注入速率（通过**令牌桶 Token Bucket** 限速），从而把拥塞"反压"到真正的源头，实现端到端的拥塞控制。

### 1.2 模型中的核心对象

| 对象 | 说明 |
|---|---|
| `NetworkFlowCtrl` | FC flit 结构：`m_csId`（产生 FC 的 CS）、`m_localPort`（0=UP/1=DOWN）、`m_fcValue`（FC 等级）、`m_fcSpreadCnt`（剩余传播跳数）、`ready_time`（到达时间） |
| `FlowCtrl` | 旧版/块级流控结构（`blockCtrl[128]`），当前模型代码中保留但主流程未使用 |
| `m_flowCtrlTable[2][2][nodeNum]` | 每个 NI 维护的 FC 接收表：`[highway方向][localPort][csId] -> fcValue` |
| `m_sendFlowCtrlList[2]` | 本 NI 生成、待注入环的 FC 列表 |
| `m_outputFcBufList[2]` | 从环上收到的 FC 缓冲（xfer 阶段写入 `m_flowCtrlTable`） |
| `m_highWayFcBuf[2]` | TCsHighWay 内环上传输中的 FC 队列 |
| `m_tokenBucketFc[2]` | 令牌桶（当前仅 `[0]` 生效） |
| `m_flowCtrlCreditRate[2]` | 令牌注入速率（1 = 全速；`m_flowCtrlRateBase` = 限速值） |

### 1.3 流控使能条件

- 源端流控（动态 FC + 令牌桶）仅在 **`m_flowCtrlEn`（端口级，来自 `upNiflowCtrlEn` / `downNiflowCtrlEn`）为 true** 时生效；
- `m_flowCtrlEn` 由环级 `flowCtrl_En` + `flowCtrl_Static_CS` 位图下发到各 CS 的 UP/DOWN NI（见第 4 节）；
- 在 **L1/L2 Swap 状态下不消耗令牌、不被流控阻塞**；**`m_flowCtrlSteady`（稳态）时不限速**。

---

## 2. 源端流控核心算法

### 2.1 每周期主流程（`workFc()`，TNetworkInterfaceBase.cpp:718）

当 `m_flowCtrlEn == true` 时，每个周期依次执行 5 步：

```
updateFlowCtrlCounter()  →  滑动窗口计数 / 超时计数
getRecvFlowCtrl()        →  从 m_flowCtrlTable 聚合本周期收到的 FC 等级
genSendFlowCtrl()        →  根据注入失败统计生成 FC 等级并发送
updateFlowCtrlResult()   →  计算 credit rate / 稳态判断
updateTokenBucket()      →  令牌桶 +rate
```

传输阶段 `xferFc()`（:729）执行：

```
updateFlowCtrlTable(direction)  →  将 m_outputFcBufList 中的 FC 写入 m_flowCtrlTable
复位 injectAttemptFlag / injectFailNoFlowCtrlFlag / injectFailAllFlag / injectFailByFc
```

### 2.2 注入失败统计（`updateInjectFailCnt()` 与 `isInjectFailed()`）

- `m_injectAttemptFlag[direction]`：本周期 NI 是否有注入尝试（有候选 flit）；
- `m_injectFailAllFlag[direction]`：本周期注入失败（`isInjectFailed()`，即 `isIntoWay()==false` 或 `isInputFull()`）；
- `m_injectFailNoFlowCtrlFlag[direction] = injectFailAllFlag && !m_injectFailByFc`：非流控导致的失败（流控阻塞单独标记 `m_injectFailByFc`，见 2.6）；
- 相应累加 `m_injectAttemptCnt` / `m_injectFailCntAll` / `m_injectFailCntNoFlowCtrl` / `m_injectSuccCnt`。

### 2.3 滑动窗口与超时（`updateFlowCtrlCounter()`，TNetworkInterfaceBase.cpp:936）

- **窗口采样**：`m_flowCtrlSlide` 每周期 +1；达到 `m_flowCtrlCntWindow`（配置 `flowCtrlWindow`）时清零，并计算各计数器在本窗口内的差值（当前值 − 上一窗口末值），推入各自的 slide 环形队列：
  - `m_injectFailCntAllSlide` / `m_injectFailCntNoFlowCtrlSlide` / `m_injectAttemptCntSlide` / `m_injectSuccCntSlide`
  - 队列容量 = `max(1, TimeOutLine / CntWindow)`，即最多保留 `TimeOutLine` 个周期内的窗口样本。
- **超时计数**：`m_flowCtrlTimeOutCnt[direction]` 每周期 +1，达到 `m_flowCtrlTimeOutLine`（配置 `flowCtrlTimeoutLine`）时置 `m_flowCtrlTimeout[direction]=true` 并清零。超时事件驱动 2.5 的稳态判定。

### 2.4 FC 等级生成（`genSendFlowCtrl()`，TNetworkInterfaceBase.cpp:836）

1. **计算窗口平均**（对每个 highway 方向）：
   - `m_injectFailCntAllAvg = mean(m_injectFailCntAllSlide)`（每窗口平均注入失败数）；
   - 同理得到 `m_injectFailCntNoFlowCtrlAvg` / `m_injectAttemptCntAvg` / `m_injectSuccCntAvg`。
2. **FC 等级映射**（核心公式）：将 `m_injectFailCntAllAvg` 与环级阈值数组 `flowCtrlLevel`（升序）从高到低比较：

   ```cpp
   for (i = flowCtrlLevel.size(); i > 0; i--) {
       if (m_injectFailCntAllAvg > flowCtrlLevel[i-1]) { new_fcValue = i; break; }
   }
   ```

   即 FC 等级 = 超过的阈值个数（阈值 8/16/24/32/40/48/56 → FC 等级 0~8；等级 0 = 无拥塞）。
3. `max_fcLevel = max(两个方向的 new_fcValue)`。
4. `m_ownFcValue[direction]` = 该方向的注入失败等级；`m_ownSuccValue[direction]` = 由成功数按同一阈值映射的等级（日志/诊断用）。
5. **发送 FC**：若 `max_fcLevel != m_sendFcValue[direction]`，则创建或更新 `m_sendFlowCtrlList[1-direction]`：

   ```cpp
   newFc->m_csId      = 本 CS 的 csId;
   newFc->m_localPort = m_direction - UP_PORT;      // 0=UP, 1=DOWN
   newFc->m_fcValue   = max_fcLevel;
   newFc->m_fcSpreadCnt = flowCtrlSpreadCnt;        // 配置 flowCtrlSpreadCnt
   ```

   **关键点：FC 沿 `1-direction`（反向）传播**——流量从源沿 direction 注入，FC 则逆着流量方向通告上游，这正是"源端流控"反压语义。

### 2.5 收到 FC 的聚合与限速计算

**`getRecvFlowCtrl()`**（TNetworkInterfaceBase.cpp:798）——从 `m_flowCtrlTable` 聚合：
- 对每个方向 `direction`，扫描表中所有 `[localPort][csId]` 项；
- `localPort==UP`（即来自 UP 端口方向的 FC）用 `m_flowCtrlTableUpMask` 过滤 csId；`localPort==DOWN` 用 `m_flowCtrlTableDownMask` 过滤；
- 取匹配项的最大值 → `m_rcvFcValue[1-direction]`（注意：接收方向同样取反向）。

**`updateFlowCtrlResult()`**（TNetworkInterfaceBase.cpp:1015）——credit rate 与稳态：
- **限速条件**：`(m_rcvFcValue[0] + m_rcvFcValue[1]) > 1` 时：

  ```cpp
  m_flowCtrlCreditRate[0] = m_flowCtrlRateBase;   // rateBase = upNiflowCtrlRate/128（或 down）
  ```

  否则 `m_flowCtrlCreditRate[0] = 1`（全速）。
  > 语义：无论哪个方向收到"较严重的拥塞通告"（FC 和 > 1），本 NI 就降速到 `rate/128`；FC 等级 1（和=1，轻微）不触发降速。
- **稳态判定**：超时周期内，若 `m_rcvFcValue[direction]==0 && m_ownFcValue[direction]==0`，则 `m_flowCtrlSteady=true`（双方都无拥塞 → 系统进入稳态 → 停止限速），否则 `false`。
- 累加统计 `m_flowCtrlTotal` / `m_flowCtrlCreditRateTotal`（性能日志用）。
- （文件中保留了一段被注释掉的旧算法：`m_flowCtrlStaticEn` 分支下的逐级 credit rate 调整，当前未生效。）

### 2.6 令牌桶限速（注入门控）

**`updateTokenBucket()`**（TNetworkInterfaceBase.cpp:1114）：

```cpp
m_tokenBucketFc[0] += m_flowCtrlCreditRate[0];
m_tokenBucketFc[0] = min(m_tokenBucketFc[0], (double)m_flowCtrlCredit);   // 桶上限 = flowCtrl_Credit
```

**注入门控**（`TCsHighWay.cpp:626` 与 `:933`）——NI 向环注入候选 flit 前判断：

```cpp
if ((ni->m_flowCtrlEn && ni->m_tokenBucketFc[0] < 1)
    && !(ni->m_l1SwapState || ni->m_l2SwapState)
    && !ni->m_flowCtrlSteady)
{
    ni->m_injectFailByFc = true;   // 标记为流控阻塞（不计入非流控失败）
    continue;                       // 本周期禁止注入
}
```

**令牌消耗**（`popCandidate()`，TNetworkInterfaceBase.cpp:490）：

```cpp
if (!m_l1SwapState && !m_l2SwapState && m_flowCtrlEn && !m_flowCtrlSteady) {
    assert(m_tokenBucketFc[0] >= 1);
    m_tokenBucketFc[0] -= 1;        // 每成功注入 1 个 flit 消耗 1 个令牌
}
```

> 即：**令牌桶以 `rateBase`（=配置速率/128）的速率补充、每次注入消耗 1 个**，桶耗尽时源端口被阻塞——注入速率被平滑限制在约 `rate/128` flit/cycle，实现源端拥塞控制。

### 2.7 L1/L2 Swap 状态机（`updateSwapState()`，TNetworkInterfaceBase.cpp:658）

Swap 是端口级的拥塞切换机制，与流控配合（swap 期间不消耗令牌、不被流控阻塞）：

- **L1 Swap（输入侧换向）**：
  - 进入条件（任一）：
    - `l1SwapEnterByIngress` 且 `hasNoInputInLast(l1SwapIngressTh*8)`（持续无输入）；
    - `l1SwapEnterByOutBuffer` 且 `getOutSlotWithCrd() < l1SwapOutBufferThLow`（输出 credit 低于低水位）。
  - 退出条件（任一）：
    - `getOutSlotWithCrd() > l1SwapOutBufferThHigh`（高于高水位）且 `m_l1SwapInputCurNum >= l1SwapIngressTh`（或按 `l1SwapExitByIngress` / `l1SwapExitByInBuffer` 配置）；
  - 换向方式：`m_l1SwapDirectionRR` 每注入 2 个 flit 在 CC/CW 间切换一次（`m_l1SwapInputAllNum % 2 == 0`）。
- **L2 Swap（输入+输出双侧重负载换向）**：
  - 进入条件：`l2SwapEnterByIngress`（输入 stall）或 `l2SwapEnterByEgress`（输出 stall）持续超过 `l2SwapInOutTh*8` 周期；
  - 持续时间：进入后 `m_l2SwapCycleRemain = l2SwapDuration` 周期倒计时，到 0 退出。

---

## 3. FC 信息在环上的传播机制

FC 与普通 flit 一样在环上按 `ready_time` + `m_outLatency` 逐跳传输，由 `TCsHighWay` 统一仲裁。

**每周期 `arbitrationFc()`**（TCsHighWay.cpp:1361）：

```cpp
m_sendFlowCtrl[direction] = getFlowCtrl(direction);   // 从环上到达的 FC（m_highWayFcBuf）
tryWayToLocalFc(direction);                            // 环 → 本地各 NI
tryLocalToWayFc(direction);                            // 本地各 NI → 环
```

- **`tryWayToLocalFc()`**（:1376）：到达本 CS 的 FC，先 `m_fcSpreadCnt--`，然后**复制一份推给所有本地 NI**（`pushFlowCtrlToOut(fc, direction)` 进 `m_outputFcBufList`，`ready_time = now + outLatency*2 - 1`）；若 `fc->m_csId == 本 CS` 或 `m_fcSpreadCnt <= 0` 则删除（到达目的地或传播距离耗尽）。
- **`tryLocalToWayFc()`**（:1416）：各 NI 通过 `getFlowCtrl(direction)` 取出自己生成的 FC，若环上对应方向空，则 `sendFlitToWayFc()` 将其送上环（`m_sendFlowCtrl[direction] = localFlit`，并 `popFlowCtrl` 清空 NI 侧）。
- **`updateFlowCtrlTable()`**（TNetworkInterfaceBase.cpp:780，xfer 阶段）：NI 将 `m_outputFcBufList` 中 `m_fcSpreadCnt > 0` 的 FC 写入：

  ```cpp
  m_flowCtrlTable[direction][localPort][csId] = fc->m_fcValue;
  ```

**传播时序**：源 NI 生成 FC → 本地 CS 送上环（反向方向）→ 逐跳经 `m_highWayFcBuf` 传输 → 每到达一个 CS 广播给其 UP/DOWN NI → 各 NI 的 `updateFlowCtrlTable` 更新接收表 → 下一个周期 `getRecvFlowCtrl` 聚合 → 触发令牌限速。

---

## 4. 静态流控配置下发流程

环级静态流控参数由 `TNetwork::initCsAndPorts()`（TNetwork.cpp:186）下发到各 CS：

```cpp
if (m_pRingConfig->m_flowCtrl_en) {
    for (i = 0; i < nodeNum; i++) {
        uint64_t mask    = (1 << nodeNum) - 1;          // 全节点掩码
        uint32_t rate    = m_pRingConfig->m_flowCtrlStaticRate;
        uint32_t window  = m_pRingConfig->m_flowCtrlWindow;
        uint32_t timeout = m_pRingConfig->m_flowCtrlTimeOutLine;
        for (csId = 0; csId < m_csList.size(); csId++) {
            if (BitValueInBool(flowCtrlStaticCs[0], csId)) cs->setUpNiFlowCtrl(mask, mask, rate, window, timeout);
            if (BitValueInBool(flowCtrlStaticCs[1], csId)) cs->setDownNiFlowCtrl(mask, mask, rate, window, timeout);
        }
    }
}
```

`TCrossStation::setUpNiFlowCtrl / setDownNiFlowCtrl`（TCrossStation.cpp:461/471）写入 CS 配置：

| 字段 | 含义 |
|---|---|
| `m_upNiflowCtrlEn` / `m_downNiflowCtrlEn` | UP/DOWN NI 流控使能 |
| `m_upNiflowCtrlTableUpMask` / `DownMask` | FC 表过滤掩码（决定接收哪些 CS 的 FC 通告） |
| `m_upNiflowCtrlRate` / `down` | 限速速率（`rateBase = rate/128`） |
| `m_upNiflowCtrlCntWindow` | 窗口周期（`flowCtrlWindow`） |
| `m_upNiflowCtrlTimeOutLine` | 超时行（`flowCtrlTimeoutLine`） |

NI 侧 `setFlowCtrlConfig()`（TNetworkInterfaceBase.cpp:742）按 `m_direction == UP_PORT` 选择读取 up/down 组配置到 `m_flowCtrlEn / CntWindow / TimeOutLine / TableUpMask / TableDownMask`，然后 `initBufListFc()` 初始化全部流控状态量（含 `m_flowCtrlRateBase = rate/128`、令牌桶初值 4.0、slide 队列容量 `max(1, TimeOutLine/CntWindow)`）。

---

## 5. 关联拥塞控制机制

### 5.1 Credit 机制（输入 buffer 信用）

- Share/split buffer 结构下，输入 flit 占用 credit；flit 出队时按 `crdReadyTime`（或 share buffer 下为 0）把归还时间压入 `m_crdRdyTimeQueue`，`updateInputCredit()` 每周期按 ready_time 归还 credit。
- `getCreditNum()`：share 模式返回 share credit；single-split 返回 CC 的 split credit；double-split 时 SLLC 取最大、其余取最小。
- 这是 NI 的**接收侧背压**（credit 耗尽则上游无法注入），与源端流控（发送侧限速）互补。

### 5.2 eject cbusy（注入反压标记）

- `ejectCbusyEn` 使能时，环上 flit 向 NI 注入失败（`eject_failed`）会触发 `m_ejectFailWindowCnt = ejectCbusyWindowSize`（默认 64）；窗口内每周期递减。
- `m_ejectFailWindowCnt > 0` 期间 `m_ejectCbusy = isTopDieRing() ? 2 : 3`（top die 环等级 2，bottom die 环等级 3），否则为 0（TCsHighWay.cpp:869）。
- 发送到该 NI 的 Dat/Rsp flit 会被打上更高的 `flit_cbusy`（`CBUSY_SRC_NOC_RB`），供设备侧（MPT/AIC）用于重试/反压决策（TCsHighWay.cpp:310-346）。

### 5.3 buf cbusy（输出 buffer 占用反压标记）

- `bufCbusyEn` 使能时，flit 出 NI 时按输出 buffer 占用率分级（TNetworkInterface.cpp:711 / TNetworkInterfaceRbrg.cpp:294）：

  | 占用率阈值 | 等级 |
  |---|---|
  | `> bufCbusyThd3`（默认 0.9） | cbusy = 3 |
  | `> bufCbusyThd2`（默认 0.8） | cbusy = 2 |
  | `> bufCbusyThd1`（默认 0.5） | cbusy = 1 |
  | 其余 | 0 |

- Rsp flit 还同时参考 Dat 通道对应 NI 的输出 buffer 占用率（取两者更高值），保证 Dat 通道拥塞能反压到 Rsp 路径。
- `flit_cbusy` 同样标记到 flit 并上报全局流控单元（`m_globalFlowCtlRingEnable` 使能时）。

### 5.4 WRR D2U 权重（D2U 方向加权轮询）

- `wrrD2uWeight`（ringIds + weights）为 3DIO/HA/SLLC 等设备端口 D2U（环→设备）方向的多环加权轮询权重，缓解多个环同时向同一设备注入时的竞争拥塞。
- DV200 配置：3DIO 覆盖偶数环 [0,2,...,26]，HA/HA-special 覆盖偶数环 [12,14,...,26]，SLLC-D2D 覆盖全部 28 环，权重均为 1。

### 5.5 dynTxDatThrottle（设备侧 Dat 发送节流）

- `dynTxDatThrottle.cfg`（top/bottom die 各一份，内容相同）：`dynTxDatThrottleEn false`（未使能），`windowCnt 32`、`windowSize 32`，`portArray`（0x0~0x47 每 12 端口一组，阈值 0.5/0.6/0.55）、`latencyArray`（每行 11 个值，5 或 6）。该配置属于设备侧节流表，模型代码未消费。

### 5.6 设备侧 cbusy（MPT / AIC）

- `parameter_AI_top/mpt_cfg.csv`：`cbusyLocalSelLevel 1`、`cbusyRemoteSelLevel 2`、`retryCbusyLevel 2 2`（UB/HHA）、`retryCbusy 3 3`、`retryStaticCbusy true`、`portSelectMode RR`（1k/2k/4k/normal flit 的端口选择模式）。
- `parameter_AI_top/aic_chi_wrap.csv`：`cbusyAicEn false`、`cbusyFree/Light/Middle/Serious 1024`、`cbusyThd 1`、`cbusyWindowSize 256`、`cbusyOtsdAdjust*` 系列（未使能）。
- 这些是设备侧根据 NoC 打上的 `flit_cbusy` 进行重试/节流的寄存器，与 NoC 源端流控配合构成完整的端到端反压链。

---

## 6. 硬件 Setup：环级流控参数

### 6.1 Top die（`parameter_AI_top/ring_cfg/`）

已与真实配置 `docs/top_ring_cfg/ring_cfg/` 核对。

**`Network_parameter0.csv_Req` / `Network_parameter1.csv_Req`**（两环相同）：

```csv
flowCtrl_En         false
flowCtrl_Static_Rate 72
flowCtrl_Credit      4
flowCtrl_Static_CS   0x55555 0
flowCtrlLevel        8 16 24 32 40 48 56
flowCtrlWindow       64
flowCtrlTimeoutLine  128
flowCtrlSpreadCnt    8
```

参数含义：

| 参数 | 值 | 说明 |
|---|---|---|
| `flowCtrl_En` | false | 环级流控总开关（**当前关闭**） |
| `flowCtrl_Static_Rate` | 72 | 静态限速速率，`rateBase = 72/128 = 0.5625` flit/cycle |
| `flowCtrl_Credit` | 4 | 令牌桶上限（`m_flowCtrlCredit`） |
| `flowCtrl_Static_CS` | `0x55555` / `0` | 位图（bit i = CS i，`TNetwork.cpp:195-196`）：UP NI 使能 CS {0,2,4,...,18}（bit 0~18 中的偶数位，共 10 个 CS；CS20 对应 bit 20，未置位）；DOWN NI 无 |
| `flowCtrlLevel` | 8 16 24 32 40 48 56 | FC 等级阈值（每窗口平均注入失败数） |
| `flowCtrlWindow` | 64 | 统计窗口周期（`CntWindow`） |
| `flowCtrlTimeoutLine` | 128 | 超时行数（`TimeOutLine`），slide 队列容量 = 128/64 = 2 |
| `flowCtrlSpreadCnt` | 8 | FC 最大传播跳数 |

> `Network_parameter0.csv_Dat` / `Network_parameter1.csv_Dat` 及 top die 其余文件未含 flowCtrl 配置 → 使用默认值（见 6.3）。

### 6.2 Bottom die（`parameter_AI_bottom/ring_cfg/`）

所有 `Network_parameter_common.csv` / `Network_parameter*.csv*` 均**无 flowCtrl 配置项** → 全部使用默认值（流控关闭）。

### 6.3 默认值

**`TRingConfig`**（TRingConfig.cpp:477）：

| 参数 | 默认值 |
|---|---|
| `flowCtrl_en` | false |
| `flowCtrlWindow` | 64 |
| `flowCtrlTimeOutLine` | 128 |
| `flowCtrlStaticRate` | 128（全速） |
| `flowCtrlStaticCs` | 空 |
| `flowCtrlCredit` | 0xFFFFFFFF（≈无限） |

**`TCsConfig`**（TCsConfig.cpp:42）：

| 参数 | 默认值 |
|---|---|
| `upNiflowCtrlEn` / `downNiflowCtrlEn` | false |
| `upNiflowCtrlTableUpMask` / `DownMask` | 0 |
| `upNiflowCtrlRate` / `down` | 50 |
| `upNiflowCtrlCntWindow` / `down` | 128 |
| `upNiflowCtrlTimeOutLine` / `down` | 32 |

---

## 7. 硬件 Setup：端口级拥塞控制参数

### 7.1 Bottom die 端口（`parameter_AI_bottom/ring_cfg/port_*.toml`）

**ChangeRing 环间桥端口（RBRG）** —— `port_ChangeRing_cc.toml` / `port_ChangeRing_cw.toml`：

| 参数 | CC | CW |
|---|---|---|
| `ejectCbusyEn` | true | true |
| `ejectCbusyWindowSize` | 64 | 64 |
| `bufCbusyEn` | false | false |
| `l1SwapEn` | true | true |
| `l1SwapOutBufferThHigh / ThLow` | 8 / 6 | 8 / 6 |
| `l2SwapEn` / `l2SwapInOutTh` / `l2SwapDuration` | true / 64 / 42 | true / 64 / 42 |
| Dat 通道 `l1SwapDirection` | 0 (CC) | 1 (CW) |
| `outputBufferDepth` / `outLatency` | 15 / 4 | 15 / 4 |
| `inLatency` / `crdReadyTime` | 0 / 0 | 0 / 0 |

> ChangeRing 是唯一使能 `ejectCbusyEn` 的端口类型——环间桥是拥塞敏感路径，注入失败时通过 cbusy 反压上游设备。

**SLLC 端口** —— `port_sllc_d2d.toml` / `port_sllc_d2u.toml`：

| 参数 | 值 |
|---|---|
| `l1SwapEn` / `l1SwapDirection` | true / 2 |
| `l1SwapEnterByIngress` / `ExitByIngress` | false / false |
| `l1SwapIngressTh` | 32 |
| `l1SwapEnterByOutBuffer` | true |
| `l1SwapOutBufferThLow` / `ThHigh` | 9 / 11 |
| `l2SwapEn` / `l2SwapInOutTh` / `l2SwapDuration` | true / 64 / 42 |
| `sllc_special_routing` | D2D: req/snp/dat=true, rsp=false；D2U: 无 |

**3DIO 端口** —— `port_3dio.toml`：`ejectCbusyEn false`、`bufCbusyEn false`（thd 0.5/0.8/0.9 已配置备用）、`dualRingRRFlag true`、`wrrD2uWeight ringIds=[0,2,...,26] weights=1×9`；各通道 `shareBufferDepth` 18/14/18/16、`outputBufferDepth` 9/9/9/14。

**HA 端口** —— `port_ha.toml` / `port_ha_special_routing.toml`：`dualRingRRFlag true`、`wrrD2uWeight ringIds=[12,14,...,26]`；`ha_special_routing`：rsp/dat=true、req/snp=false。

### 7.2 Top die 端口（`parameter_AI_top/ring_cfg/port_*.toml`）

- **AIC**（`port_aic.toml`）：`ejectCbusyEn false`、`ejectCbusyWindowSize 64`；req/snp `shareBufferDepth 13`、dat 11、rsp 9；`outputBufferDepth` 9/9/9/14。
- **COC**（`port_coc.toml`）：`broadcastSplitEn true`；`outputBufferDepth 8`、`outLatency 1`；dat `shareBufferDepth 22`。

### 7.3 端口配置默认值（TPortConfig.cpp:196）

| 参数 | 默认值 |
|---|---|
| `ejectCbusyEn` / `ejectCbusyWindowSize` | false / 64 |
| `bufCbusyEn` / `bufCbusyThd1/2/3` | false / 1 / 1 / 1 |
| `l1SwapEn` / `l1SwapDirection` | false / 2 |
| `l1SwapEnterByIngress` / `ExitByIngress` | false / false |
| `l1SwapEnterByOutBuffer` | true |
| `l2SwapEn` / `l2SwapDuration` | false / 42 |
| `l2SwapEnterByIngress` | true |
| `outBufDepth` / `outLatency` | 6 / 1 |

---

## 8. 硬件 Setup：设备侧 cbusy 相关配置

### 8.1 `parameter_AI_top/mpt_cfg.csv`

```csv
cbusyLocalSelLevel      1
cbusyRemoteSelLevel     2
retryCbusyLevel         2 2   # UB HHA
retryCbusy              3 3   # UB HHA
retryStaticCbusy        true
portSelectMode          RR RR RR RR   # 1k/2k/4k/normal flit
```

### 8.2 `parameter_AI_top/aic_chi_wrap.csv`

```csv
cbusyAicEn,false
cbusyFree/Light/Middle/Serious,1024
cbusyThd,1
cbusyWindowSize,256
cbusyOtsdAdjustRdEn/WrEn,false
```

### 8.3 `parameter_AI_top/dynTxDatThrottle.cfg` 与 `parameter_AI_bottom/dynTxDatThrottle.cfg`

两文件内容一致：`dynTxDatThrottleEn false`、`windowCnt 32`、`windowSize 32`、6 行 `portArray`（0x0~0x47 按 12 端口分组，阈值 0.5/0.6/0.55）、6 行 `latencyArray`（11 项，5/6）。

---

## 9. 参数-寄存器-代码映射表

| 配置参数（文件） | 模型字段 | 生效位置 |
|---|---|---|
| `flowCtrl_En`（Network_parameter*.csv） | `TRingConfig::m_flowCtrl_en` | TNetwork.cpp:186 → `setUp/DownNiFlowCtrl` |
| `flowCtrl_Static_Rate` | `m_flowCtrlStaticRate` | → `m_up/downNiflowCtrlRate` → `m_flowCtrlRateBase = rate/128`（TNetworkInterfaceBase.cpp:1125） |
| `flowCtrl_Static_CS`（2×uint64） | `m_flowCtrlStaticCs[0/1]` | UP/DOWN NI 使能位图（TNetwork.cpp:195） |
| `flowCtrl_Credit` | `TRingConfig::m_flowCtrlCredit` → `m_flowCtrlCredit` | 令牌桶上限（TNetworkInterfaceBase.cpp:1117） |
| `flowCtrlWindow` | `m_flowCtrlWindow` → `m_flowCtrlCntWindow` | 窗口采样（:943） |
| `flowCtrlTimeoutLine` | `m_flowCtrlTimeOutLine` | 超时判定（:1000）、slide 容量（:1239） |
| `flowCtrlSpreadCnt` | `m_flowCtrlSpreadCnt` | FC 传播跳数（TNetworkInterfaceBase.cpp:928） |
| `flowCtrlLevel` | `TRingConfig::m_flowCtrlLevel[]` | FC 等级映射（:886） |
| `up/downNiflowCtrlEn` 等（TCsConfig） | `m_flowCtrlEn` 等 | `setFlowCtrlConfig`（:742） |
| `l1SwapEn` 系列（port_*.toml） | `m_l1SwapEn` 等（TPortConfig） | `updateSwapState`（:658） |
| `l2SwapEn` 系列 | `m_l2SwapEn` 等 | `updateSwapState`（:690） |
| `ejectCbusyEn` / `ejectCbusyWindowSize` | `m_ejectCbusyEn` / `m_ejectCbusyWindowSize` | TCsHighWay.cpp:583 / :869 |
| `bufCbusyEn` / `bufCbusyThd1/2/3` | `m_bufCbusyEn` / `m_bufCbusyThd1/2/3` | TNetworkInterface.cpp:711 |
| `wrrD2uWeight` | `m_wrrD2uWeights` | D2U WRR 调度 |
| `dynTxDatThrottleEn`（dynTxDatThrottle.cfg） | （设备侧，模型未消费） | — |

---

## 10. 当前 DV200 配置使能状态汇总

| 机制 | 使能状态 | 说明 |
|---|---|---|
| 源端流控（动态 FC + 令牌桶） | **关闭** | top die `flowCtrl_En false`；bottom die 无配置（默认 false） |
| 静态流控配置 | 已配置未使能 | `flowCtrl_Static_Rate 72 / Credit 4 / Static_CS 0x55555` 已下发到 top die ring0/1（因 `flowCtrl_En false` 不生效） |
| L1 Swap | **使能**（SLLC / ChangeRing） | SLLC: 出缓冲低水位 9 进入、高水位 11 退出；ChangeRing: 8/6 |
| L2 Swap | **使能**（SLLC / ChangeRing） | 进入阈值 64，持续 42 周期 |
| eject cbusy | **使能**（仅 ChangeRing） | 窗口 64；top die 环等级 2、bottom die 环等级 3 |
| buf cbusy | 关闭（阈值已配置 0.5/0.8/0.9） | 全部端口 `bufCbusyEn false` |
| 全局流控单元（`FlowControlUnit`） | 关闭 | `m_globalFlowCtlRingEnable` 未配置（默认 false） |
| dynTxDatThrottle | 关闭 | `dynTxDatThrottleEn false` |
| 设备侧 cbusy（MPT/AIC） | 关闭 | `cbusyAicEn false`、`retryStaticCbusy true`（静态重试） |

---

## 11. 附录：关键代码位置索引

| 功能 | 文件:行号 |
|---|---|
| `workFc`（5 步主流程） | MODEL/src/TNetworkInterfaceBase.cpp:718 |
| `xferFc`（传输阶段） | MODEL/src/TNetworkInterfaceBase.cpp:729 |
| `setFlowCtrlConfig`（端口级使能读取） | MODEL/src/TNetworkInterfaceBase.cpp:742 |
| `getFlowCtrl` / `pushFlowCtrlToOut` / `popFlowCtrl` / `updateFlowCtrlTable` | MODEL/src/TNetworkInterfaceBase.cpp:764/769/774/780 |
| `getRecvFlowCtrl`（FC 聚合 + mask 过滤） | MODEL/src/TNetworkInterfaceBase.cpp:798 |
| `genSendFlowCtrl`（FC 等级生成/发送） | MODEL/src/TNetworkInterfaceBase.cpp:836 |
| `updateFlowCtrlCounter`（滑动窗口/超时） | MODEL/src/TNetworkInterfaceBase.cpp:936 |
| `updateFlowCtrlResult`（credit rate/稳态） | MODEL/src/TNetworkInterfaceBase.cpp:1015 |
| `updateTokenBucket`（令牌补充） | MODEL/src/TNetworkInterfaceBase.cpp:1114 |
| `initBufListFc`（流控状态初始化） | MODEL/src/TNetworkInterfaceBase.cpp:1122 |
| `popCandidate`（令牌消耗） | MODEL/src/TNetworkInterfaceBase.cpp:490 |
| `updateSwapState`（L1/L2 swap） | MODEL/src/TNetworkInterfaceBase.cpp:658 |
| `updateInputCredit*` / `getCredit*`（credit 机制） | MODEL/src/TNetworkInterfaceBase.cpp:506-561 |
| 流控注入门控（令牌 < 1 阻塞） | MODEL/src/TCsHighWay.cpp:626 / :933 |
| FC 环上仲裁/传播 | MODEL/src/TCsHighWay.cpp:1347-1465 |
| eject cbusy 窗口/等级计算 | MODEL/src/TCsHighWay.cpp:583 / :869 |
| buf cbusy 分级 | MODEL/src/TNetworkInterface.cpp:711；MODEL/src/TNetworkInterfaceRbrg.cpp:294 |
| 静态流控配置下发 | MODEL/src/TNetwork.cpp:186 |
| `setUp/DownNiFlowCtrl` | MODEL/src/TCrossStation.cpp:461/471 |
| flowCtrl 参数解析 | MODEL/src/TRingConfig.cpp:288-324 |
| 环级/端口级默认值 | MODEL/src/TRingConfig.cpp:477；MODEL/src/TCsConfig.cpp:42；MODEL/src/TPortConfig.cpp:196 |
| `NetworkFlowCtrl` / `FlowCtrl` 定义 | MODEL/include/chi_ring_common.h:618/649 |
| 流控成员变量 | MODEL/include/TNetworkInterfaceBase.h:218-362 |
| 端口级流控字段 | MODEL/include/TCsConfig.h:52-65 |
