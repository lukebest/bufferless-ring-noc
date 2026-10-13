# Top-die 3DIO attachment candidates

The doc does not name one hang. Every complete 8-port reading was generated
and probed. None was picked silently. The old ASSUMPTIONS item that hung
`0x50–0x57` 1×2 DOWN on AIC CS is removed; `aic_down_1x2` remains a
**candidate**, not a default.

## What the docs say (file:line)

| Claim | File:line | Text |
|---|---|---|
| Top has **no** 3DIO ConnectDev | `docs/noc_setup.md:436` (7.2) | “Top die 的 AIC/COC 无 ConnectDev 直连 3DIO（其 NoC 只有 2 个 HRing）” |
| Top still has 8 DAW 3DIO ports | `docs/topology.md:80-94` | `3Dio_daw_entry (8, 0x50 … 0x57)` |
| Devices hang **UP** | `docs/noc_setup.md:137` | “所有设备均通过 **UP 端口** 挂载” |
| AIC CS (10 even ports) | `docs/noc_setup.md:123-126` | ring0/1 CS `0,2,4,6,8,11,13,15,17,19` |
| COC CS (16 ports) | `docs/noc_setup.md:133-135` | ring0/1 CS `1,3,5,7` and `12,14,16,18` |
| Reserved CS | `docs/noc_setup.md:90` | “CS9 for RBIST, CS10 for MN, CS20 for DISP” |
| Top rings / CS count | `docs/noc_setup.md:90,97,102` | 2 HRing, `CS_NUM 21`, Node_list 0..20 |
| Bottom 3DIO is 1×2 UP | `docs/noc_setup.md:426-428` | example `ConnectDev 3DIO 0x100 … UP` |
| “16 3DIO on Vring per top die” | `docs/noc_setup.md:442` | model comment; **top die has no VRing** (`:87-90`) |
| Missing port asserts | `src/TMultiRing.cpp:527-529` | “we dont have the Port” |
| Second NI on same local asserts | `src/TCrossStation.cpp:181` | `m_niList.at(direction-UP_PORT)==nullptr` |
| Dst 3DIO not in router | `src/TBridge.cpp:502` | `don't find the dstPort in Router` |
| Route exists but cannot arrive | `src/TBridge.cpp:504` | `pRouter->m_isCanArrived` |

AIC CS used for 8-port 3DIO (first 8 of the 10 AIC CS): **0,2,4,6,8,11,13,15**
(`noc_setup.md:123-124`). COC CS used: **1,3,5,7,12,14,16,18** (`:133-134`).

## Probe results (kv_decode / none / seed 20260903)

| `--top-3dio-place` | CS / side / rings | Result |
|---|---|---|
| `none` | no ConnectDev (`:436`) | **crash** `TBridge.cpp:502` dstPort missing (`out/p0198_dio_probe/none`) |
| `aic_up_1x1` | AIC CS 0,2,4,6 UP; 4 ports/ring (`:123-126` + `:137`) | **crash** `TCrossStation.cpp:181` (AIC already UP) |
| `aic_up_1x2` | AIC CS 0,2,4,6,8,11,13,15 UP both rings | **crash** `TCrossStation.cpp:181` |
| `coc_up_1x1` | COC CS 1,3,5,7 UP; 4 ports/ring (`:133-135` + `:137`) | **crash** `TCrossStation.cpp:181` (COC already UP) |
| `reserved_up_1x2` | CS 9,10,20 UP (`:90`); only 3 of 8 ports | **crash** `TBridge.cpp:502` |
| `aic_down_1x1` | AIC CS 0,2,4,6 DOWN; 4 ports/ring | **crash** `TBridge.cpp:504` `m_isCanArrived` |
| `coc_down_1x1` | COC CS 1,3,5,7 DOWN; 4 ports/ring | **crash** `TBridge.cpp:504` `m_isCanArrived` |
| `aic_down_1x2` | AIC CS 0,2,4,6,8,11,13,15 DOWN both rings | **boot** 1920/1920, makespan 1060.6 ns |
| `coc_down_1x2` | COC CS 1,3,5,7,12,14,16,18 DOWN both rings | **boot** 1920/1920, makespan 1059.2 ns |
| `rsv_up_plus_down` | **Not in the r2 audit table.** Captain 18:21 CST: reserved-CS 9/10/20 UP for 3 ports plus DOWN 1x2 for the rest. Closest complete 8-port mix: `0x50–0x52` UP 1x2 on reserved CS 9/10/20 (`noc_setup.md:90`; those CS have no AIC/COC NI so UP is free — `TCrossStation.cpp:181`) + `0x53–0x57` DOWN 1x2 on AIC CS 0,2,4,6,8 (`:123-124`; AIC already occupies UP). `reserved_up_1x2` alone crashes `TBridge.cpp:502` (only 3 of 8 ports). | **boot** 1920/1920, makespan 1010.6 ns (`out/p0198_rsv_probe`) |

No free CS can host 8 UP ports: AIC + COC + reserved cover all 21 CS
(`:90,123-135`). 1×1 (4 ports/ring) leaves destinations unreachable.
The only complete 8-port hangs that boot are **DOWN 1×2 on AIC CS** and
**DOWN 1×2 on COC CS**. Both are run for os=512.

Library CC/CW (`src/TNetwork.cpp:83-106`): CC neighbour = previous node
(lower CS), CW neighbour = next node (higher CS). Downstream for cc =
first (low CS); for cw = last (high CS).
