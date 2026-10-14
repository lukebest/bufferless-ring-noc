# DV200 Topology and Die-to-Die Connection Documentation

## Overview

This document describes the complete topology architecture of the DV200 AI Accelerator, including:
- **12 Top Dies** - Compute-focused dies with AI cores
- **2 Bottom Dies** - Memory-focused dies with HA and HBM interfaces
- **3DIO Interconnect** - Die-to-die communication fabric
- **Ring Topology** - On-die network architecture

---

## 1. System Architecture Summary

### 1.1 Die Composition

| Die Type | Count | Die IDs | Purpose |
|----------|-------|---------|---------|
| **Top Die** | 12 | 1,2,3,4,5,6,8,9,10,11,12,13 | AI computation, L2 cache |
| **Bottom Die** | 2 | 0, 7 | Memory control, SLLC, HBM interface |
| **Total** | 14 | - | - |

### 1.2 Domain Organization

The 14 dies are organized into **2 domains** (from `daw.cfg`):

```
domain_num 2

domain_die_id_list (0, 0 1 2 3 4 5 6 14)
domain_die_id_list (1, 7 8 9 10 11 12 13 15)
```

| Domain | Die IDs | Die Count |
|--------|---------|-----------|
| Domain 0 | 0, 1, 2, 3, 4, 5, 6, 14 | 8 dies |
| Domain 1 | 7, 8, 9, 10, 11, 12, 13, 15 | 8 dies |

---

## 2. Top Die Architecture

### 2.1 Top Die Components

Each **Top Die** contains:

| Component | Description |
|-----------|-------------|
| **AIC (AI Core)** | 24 AI processing cores (unconfirmed: the real top `manyring.csv` attaches 20 AIC ports, 0x0-0x13) |
| **L2 Cache** | 192 MB L2 cache |
| **NOC Ring** | Network-on-Chip ring interconnect |
| **COC (Coalesce Buffer)** | Transaction coalescing |
| **STARS** | Acceleration module |
| **UBN** | User bridge NOC |
| **DVPP** | Data video preprocessor |
| **DMA** | Direct memory access |

### 2.2 Top Die Ring Configuration

**Source: `parameter_AI_top/ring_cfg/manyring.csv`**

```
sub_channel_cnt req 1 rsp 2 snp 1 dat 2
ring_cnt 2
Hring_cnt 2
```

(Checked against the real copy in `docs/top_ring_cfg/ring_cfg/manyring.csv`, which has no `Vring_cnt` line. Each ring has 21 CS; 20 AIC ports and 16 COC ports hang on UP slots. Full tables in `noc_setup.md` 3.)

Each top die has **2 rings** (both horizontal):

| Ring Type | Count | Description |
|-----------|-------|-------------|
| Horizontal Ring | 2 | East-West traffic |
| Vertical Ring | 0 | None on top die |

### 2.3 Top Die 3DIO Ports

**Source: `parameter_AI_top/daw.cfg`**

```
3Dio_daw_entry (8, 0x50 0x51 0x52 0x53 0x54 0x55 0x56 0x57)
```

Each top die provides **8 x 3DIO ports** for communication with bottom dies.

> Unconfirmed: the real top `ring_cfg/manyring.csv` (`docs/top_ring_cfg/ring_cfg/`) has no `ConnectDev` for 0x50-0x57 and no `port_3dio.toml`, and `devTypeByPort` puts 0x50-0x57 in the COC range. These are DAW entries, not ports attached to a top ring.



| Port Index | Port Address | Purpose |
|------------|--------------|---------|
| 0 | 0x50 | 3DIO channel 0 |
| 1 | 0x51 | 3DIO channel 1 |
| 2 | 0x52 | 3DIO channel 2 |
| 3 | 0x53 | 3DIO channel 3 |
| 4 | 0x54 | 3DIO channel 4 |
| 5 | 0x55 | 3DIO channel 5 |
| 6 | 0x56 | 3DIO channel 6 |
| 7 | 0x57 | 3DIO channel 7 |

---

## 3. Bottom Die Architecture

### 3.1 Bottom Die Components

Each **Bottom Die** contains:

| Component | Description |
|-----------|-------------|
| **HHA (Home Agent Array)** | 16 partitions, memory controller |
| **SLLC (System Level L2 Cache)** | D2D and D2U interfaces |
| **L3 Tag/Data** | Last-level cache |
| **HBM Interface** | Memory controller for HBM |
| **3DIO Ports** | 48 ports for die-to-die |
| **28 Rings** | Complex ring network |

### 3.2 Bottom Die Ring Configuration

**Source: `parameter_AI_bottom/ring_cfg/manyring.csv`**

```
ring_cnt 28
Hring_cnt 12
Vring_cnt 16
```

| Ring Type | Count | Description |
|-----------|-------|-------------|
| Horizontal Ring | 12 | East-West traffic |
| Vertical Ring | 16 | North-South traffic |

### 3.3 Bottom Die 3DIO Ports

**Source: `parameter_AI_bottom/daw.cfg`**

```
3Dio_daw_entry (48, 0x100 0x101 0x102 ... 0x15f)
```

Each bottom die provides **48 x 3DIO ports** (indices 0-47):

| Port Range | Description |
|------------|-------------|
| 0x100-0x10f | 3DIO channels 0-15 |
| 0x110-0x11f | 3DIO channels 16-31 |
| 0x120-0x12f | 3DIO channels 32-47 |
| 0x130-0x13f | Extended range |
| 0x140-0x14f | Extended range |
| 0x150-0x15f | Extended range |

### 3.4 Sub-Channel Configuration

From `manyring.csv`:

```
sub_channel_cnt req 1 rsp 2 snp 1 dat 2
```

| Channel | Sub-Channels | Description |
|---------|--------------|-------------|
| REQ | 1 | Request channel |
| RSP | 2 | Response channels (double) |
| SNP | 1 | Snoop channel |
| DAT | 2 | Data channels (double) |

---

## 4. 3DIO Interconnect (Die-to-Die Connection)

### 4.1 Connection Overview

The 3DIO interconnect provides high-bandwidth communication between Top Dies and Bottom Dies.

**Bandwidth per 3DIO link**: Configurable (typically 32B width)

### 4.2 Bottom Die 0 to Top Die Connections

**Source: `parameter_AI_bottom/daw.cfg` lines 125-231**

Bottom Die 0's 48 ports connect to Top Dies 1-6 in groups of 8:

```
# Bottom Die 0 connections
3Dio_link_connect 0 0  1 0  0 0    # srcDie srcIo -> tgtDie tgtIo, coalesceBuf
3Dio_link_connect 0 1  1 1  1 0
3Dio_link_connect 0 2  1 2  2 0
3Dio_link_connect 0 3  1 3  3 0
3Dio_link_connect 0 4  1 4  4 0
3Dio_link_connect 0 5  1 5  5 0
3Dio_link_connect 0 6  1 6  6 0
3Dio_link_connect 0 7  1 7  7 0

3Dio_link_connect 0 8  2 0  0 0    # Connect to Top Die 2
3Dio_link_connect 0 9  2 1  1 0
...
3Dio_link_connect 0 15 2 7  7 0

3Dio_link_connect 0 16 3 0  0 0    # Connect to Top Die 3
...
3Dio_link_connect 0 23 3 7  7 0

3Dio_link_connect 0 24 4 0  0 0    # Connect to Top Die 4
...
3Dio_link_connect 0 31 4 7  7 0

3Dio_link_connect 0 32 5 0  0 0    # Connect to Top Die 5
...
3Dio_link_connect 0 39 5 7  7 0

3Dio_link_connect 0 40 6 0  0 0    # Connect to Top Die 6
...
3Dio_link_connect 0 47 6 7  7 0
```

**Port Mapping Summary (Bottom Die 0):**

| Bottom Die 0 Ports | Connected Top Die | Port Group |
|--------------------|-------------------|------------|
| 0-7 | Top Die 1 | 8 ports |
| 8-15 | Top Die 2 | 8 ports |
| 16-23 | Top Die 3 | 8 ports |
| 24-31 | Top Die 4 | 8 ports |
| 32-39 | Top Die 5 | 8 ports |
| 40-47 | Top Die 6 | 8 ports |

### 4.3 Bottom Die 7 to Top Die Connections

**Source: `parameter_AI_bottom/daw.cfg` lines 207-231**

Bottom Die 7 connects to Top Dies 8-13:

```
# Bottom Die 7 connections
3Dio_link_connect 7 0  8 0  0 0    # Connect to Top Die 8
3Dio_link_connect 7 1  8 1  1 0
...
3Dio_link_connect 7 7  8 7  7 0

3Dio_link_connect 7 8  9 0  0 0    # Connect to Top Die 9
...
3Dio_link_connect 7 15 9 7  7 0

3Dio_link_connect 7 16 10 0  0 0   # Connect to Top Die 10
...
3Dio_link_connect 7 47 13 7  7 0   # Connect to Top Die 13
```

### 4.4 HA Partition to 3DIO Port Mapping

Each HA partition (0-15) maps to 12 3DIO connections for load balancing:

**Source: `parameter_AI_bottom/daw.cfg` lines 236-252**

```
3dio_port_by_HApartitionId  0  (1, 0,1) (2, 8,1) (3,16,1) (4,27,0) (5,35,0) (6,43,0) (8, 0,1) (9, 8,1) (10,16,1) (11,27,0) (12,35,0) (13,43,0)
3dio_port_by_HApartitionId  1  (1, 7,1) (2,15,1) (3,23,1) (4,28,0) (5,36,0) (6,44,0) (8, 7,1) (9,15,1) (10,23,1) (11,28,0) (12,36,0) (13,44,0)
```

Format: `(topDieId, 3DioIdx, 3DioPortIdx)`

This provides **redundancy and load distribution** - each partition can use any of 12 different 3DIO paths.

---

## 5. Ring Topology Details

### 5.1 Ring Structure

Each ring consists of **25 CS (Cross Stations)** connected in a **FullRing** topology:

**Source: `parameter_AI_bottom/ring_cfg/Network_parameter0.csv`**

```
CS_NUM 25
Node_list  0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24
Topology FullRing

Link (CS 0  1) (CS 1  0) 3 6
Link (CS 1  1) (CS 2  0) 4 7
Link (CS 2  1) (CS 3  0) 3 6
...
Link (CS 24 1) (CS 0  0) 3 50
```

### 5.2 Ring Types and Functions

| Ring Type | Count (Bottom) | Count (Top) | Function |
|-----------|----------------|-------------|----------|
| HRing | 12 | 2 | Horizontal traffic |
| VRing | 16 | 0 | Vertical traffic |
| **Total** | 28 | 2 | - |

### 5.3 Routing Strategy

**Source: `manyring.csv`**

```
routingStrategy1Hop 2 # 0: 1st part shortest; 1: 2nd part shortest; 2: total path shortest
routingStrategy2Hop 0 # 0: 1+3 part shortest; 1: total path shortest
```

---

## 6. Port-to-Partition Mapping

### 6.1 D2D SLLC Port Mapping

**Source: `parameter_AI_bottom/daw.cfg`**

```
portId_to_partition_map 0  0x00 0x02 0x70000 0x70002
portId_to_partition_map 1  0x01 0x03 0x70001 0x70003
...
portId_to_partition_map 15 0x1d 0x1f 0x7010d 0x7010f
```

### 6.2 3DIO Port Mapping

```
portId_to_partition_map 0  0x10e 0x101 0x11e 0x111 0x12e 0x121 0x7010e 0x70101 0x7011e 0x70111 0x7012e 0x70121
portId_to_partition_map 1  0x100 0x10f 0x110 0x11f 0x120 0x12f 0x70100 0x7010f 0x70110 0x7011f 0x70120 0x7012f
```

### 6.3 HA Port Mapping

```
portId_to_partition_map 0  0x200 0x201 0x202 0x203 0x204 0x205 0x70200 0x70201 0x70202 0x70203 0x70204 0x70205
portId_to_partition_map 1  0x206 0x207 0x208 0x209 0x20a 0x20b 0x70206 0x70207 0x70208 0x70209 0x7020a 0x7020b
```

---

## 7. SLLC (System Level Cache) Configuration

### 7.1 SLLC Interfaces

| Interface | Purpose |
|-----------|---------|
| **SLLC_D2D** | Die-to-Die cache traffic |
| **SLLC_D2U** | Die-to-Upper (top die) cache traffic |

### 7.2 D2D SLLC Port Configuration

**Source: `parameter_AI_bottom/ring_cfg/port_sllc_d2d.toml`**

```toml
[common]
l1SwapEn = true
l1SwapDirection = 2
l2SwapEn = true
l2SwapInOutTh = 64
l2SwapDuration = 42

[req]
shareBufferDepth = 12
outputBufferDepth = 9
sllc_special_routing = true

[snp]
shareBufferDepth = 12
outputBufferDepth = 9
sllc_special_routing = true

[dat]
shareBufferDepth = 18
outputBufferDepth = 11
sllc_special_routing = true
```

### 7.3 D2U SLLC Port Configuration

**Source: `parameter_AI_bottom/ring_cfg/port_sllc_d2u.toml`**

```toml
[common]
l1SwapEn = true
l2SwapEn = true
l2SwapDuration = 42

[req]
shareBufferDepth = 12
outputBufferDepth = 9

[rsp]
shareBufferDepth = 12
outputBufferDepth = 9

[snp]
shareBufferDepth = 12
outputBufferDepth = 9

[dat]
shareBufferDepth = 18
outputBufferDepth = 11
```

---

## 8. 3DIO Port Buffer Configuration

**Source: `parameter_AI_bottom/ring_cfg/port_3dio.toml`**

```toml
[common]
insertAfterRemoval = true
itagThreshold = 64
shareBufferEn = true
singleSplitEn = false
doubleSplitEn = false
splitBufferDepth = 0
inLatency = 2
outLatency = 2
dualRingRRFlag = true

[req]
shareBufferDepth = 18
maxSplitNum = 2
outputBufferDepth = 9

[rsp]
shareBufferDepth = 14
maxSplitNum = 2
outputBufferDepth = 9

[snp]
shareBufferDepth = 18
maxSplitNum = 2
outputBufferDepth = 9

[dat]
shareBufferDepth = 16
maxSplitNum = 1
outputBufferDepth = 14
```

---

## 9. Topology Block Diagram

```
+-------------------------------------------------------------------------------+
|                              DV200 SYSTEM                                     |
+-------------------------------------------------------------------------------+

    +-------------+     +-------------+     +-------------+     +-------------+
    |  Top Die 1  |     |  Top Die 2  |     |  Top Die 3  |     |  Top Die 4  |
    | +---------+ |     | +---------+ |     | +---------+ |     | +---------+ |
    | | AI Core | |     | | AI Core | |     | | AI Core | |     | | AI Core | |
    | |   (24)  | |     | |   (24)  | |     | |   (24)  | |     | |   (24)  | |
    | +---------+ |     | +---------+ |     | +---------+ |     | +---------+ |
    | |L2 192MB | |     | |L2 192MB | |     | |L2 192MB | |     | |L2 192MB | |
    | +---------+ |     | +---------+ |     | +---------+ |     | +---------+ |
    | | 2 Hrings | |     | | 2 Hrings | |     | | 2 Hrings | |     | | 2 Hrings | |
    | +---------+ |     | +---------+ |     | +---------+ |     | +---------+ |
    | | 8 3DIO   | |     | | 8 3DIO   | |     | | 8 3DIO   | |     | | 8 3DIO   | |
    | +---------+ |     | +---------+ |     | +---------+ |     | +---------+ |
    +-------------+     +-------------+     +-------------+     +-------------+
           |                   |                   |                   |
           | 3DIO (x8)         | 3DIO (x8)         | 3DIO (x8)         | 3DIO (x8)
           |                   |                   |                   |
    +------+-------------------+-------------------+-------------------+------+
    |                                                                     |
+---+================== BOTTOM DIE 0 ===================================+---+
|   |                 (Die ID 0)                                         |   |
|   |  +----------------------------------------------------------------+ |   |
|   |  | 28 Rings (12 Hrings + 16 Vrings)                              | |   |
|   |  +----------------------------------------------------------------+ |   |
|   |  | +--------+  +--------+  +--------+  +--------+  +--------+   | |   |
|   |  | |  HHA   |  |  HHA   |  |  HHA   |  |  HHA   |  |  HHA   |   | |   |
|   |  | | (16prt)|  | (16prt)|  | (16prt)|  | (16prt)|  | (16prt)|   | |   |
|   |  | +--------+  +--------+  +--------+  +--------+  +--------+   | |   |
|   |  |                                                            | |   |
|   |  | +--------------------------------------------------------+ | |   |
|   |  | |                     SLLC                                | | |   |
|   |  | |              (D2D + D2U interfaces)                     | | |   |
|   |  | +--------------------------------------------------------+ | |   |
|   |  |                                                            | |   |
|   |  | +--------+  +--------+  +--------+  +--------+            | |   |
|   |  | | L3Tag  |  | L3Data |  | L3Tag  |  | L3Data |            | |   |
|   |  | +--------+  +--------+  +--------+  +--------+            | |   |
|   |  +------------------------------------------------------------+ |   |
|   |                                                                     |
|   |                    +------------------+                              |
|   |                    |   HBM Interface  |                              |
|   |                    |   (256-bit bus)  |                              |
|   |                    +------------------+                              |
|   |                                                                     |
+---+=====================================================================+---+
    |                                                                     |
+---+================== BOTTOM DIE 7 ===================================+---+
|   |                 (Die ID 7)                                         |   |
|   |  [Same structure as Bottom Die 0]                                  |   |
|   |                                                                     |
+---+=====================================================================+---+
    |
    +------+-------------------+-------------------+-------------------+------+
           | 3DIO (x48)        | 3DIO (x48)        | 3DIO (x48)        |
           |                   |                   |                   |
    +-------------+     +-------------+     +-------------+     +-------------+
    |  Top Die 5  |     |  Top Die 6  |     |  Top Die 8  |     |  Top Die 9  |
    |   ...       |     |   ...       |     |   ...       |     |   ...       |
    +-------------+     +-------------+     +-------------+     +-------------+
           |                   |                   |                   |
           |                   |                   |                   |
    +------+-------------------+-------------------+-------------------+------+
    |                                                                     |
    |                    [Same pattern repeats]                           |
    |                                                                     |
    +-------------------------------------------------------------------------------+
```

---

## 10. Data Flow Examples

### 10.1 AI Core to Memory Read

```
1. AI Core (Top Die) generates read request
2. Request goes through NOC Ring (Top Die)
3. Request exits via 3DIO port to Bottom Die
4. Request enters Bottom Die via 3DIO port
5. Request processed by HHA (Home Agent)
6. HHA issues read to HBM memory
7. Data returns through HHA -> 3DIO -> Top Die
8. Data delivered to AI Core
```

### 10.2 Die-to-Die Cache Coherence

```
1. Top Die 1 needs cache line shared by Top Die 3
2. Snoop request sent via 3DIO -> Bottom Die 0
3. SLLC on Bottom Die processes snoop
4. If clean, response via 3DIO back to Top Die 1
5. If modified, data fetched from owning Top Die via 3DIO
```

---

## 11. File Reference

| File | Purpose |
|------|---------|
| `parameter_AI_top/daw.cfg` | Top die address windows, 3DIO ports |
| `parameter_AI_bottom/daw.cfg` | Bottom die 3DIO links, SLLC config |
| `parameter_AI_top/TopologyAndIDMap.cfg` | System topology, NOC type |
| `parameter_AI_bottom/ring_cfg/manyring.csv` | 28-ring configuration |
| `parameter_AI_top/ring_cfg/manyring.csv` | Top die ring config |
| `parameter_AI_bottom/ring_cfg/port_3dio.toml` | 3DIO buffer config |
| `parameter_AI_bottom/ring_cfg/port_sllc_d2d.toml` | D2D SLLC config |
| `parameter_AI_bottom/ring_cfg/port_sllc_d2u.toml` | D2U SLLC config |

---

*Document generated from DV200 configuration files*
