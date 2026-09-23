# DV200 Hardware Setup Documentation

## Overview

This document describes the complete hardware setup for the DV200 AI Accelerator architecture, covering:
- **AI Core**: Processing elements with L2 cache
- **HA (Home Agent)**: Memory controller and cache coherence management
- **HBM (High Bandwidth Memory)**: Off-chip memory subsystem

Configuration base path: `TOP/top_Davinci/export_dv200_12top_2bot/`

---

## 1. AI Core Configuration

### 1.1 Core Parameters

**Source: `parameter_AI_top/env_cfg.py`**

| Parameter | Value | Description |
|-----------|-------|-------------|
| `AIC_freq` | 1.6 GHz | AI Core frequency |
| `AIV_freq` | 1.6 GHz | AI Vector Core frequency |
| `Core_num` | 24 | Number of AI cores per die |
| `Cache_size` | 192 MB | L2 cache size per die |
| `Cache_rd_bw` | 6 GB/s | Cache read bandwidth |
| `Cache_wr_bw` | 6 GB/s | Cache write bandwidth |
| `Cache_rw_bw` | 9 GB/s | Cache read-write bandwidth |
| `Cache_bw_rate` | 1.0 | Cache bandwidth rate |
| `Mem_bw` | 1.6 GB/s | Memory bandwidth |
| `Mem_bw_rate` | 0.85 | Memory bandwidth rate |
| `Prefetch_en` | true | Prefetch enable |
| `Writeback_en` | true | Writeback enable |
| `Makeclean_en` | true | Make clean enable |

### 1.2 AI Core Device Configuration

**Source: `parameter_AI_top/Tg_Model.conf`**

| Parameter | Value | Description |
|-----------|-------|-------------|
| Architecture | 1981 | Chip architecture version |
| Work Period | 2000 MHz | Operating frequency |
| Cache Line Size | 512 bytes | L1 cache line size |
| NOC0 Bus Size | 128 bytes | NOC bus width |
| NOC1 Bus Size | 32 bytes | NOC bus width |
| MemTxnMgr Capacity | 1024 | Memory transaction manager capacity |
| MemTxnMgr ConcurrentNum | 512 | Concurrent memory transactions |
| AxiTxnMgr Capacity | 256 | AXI transaction manager capacity |
| AxiTxn ConcurrentNum | 256 | Concurrent AXI transactions |

### 1.3 AI Core Specific Parameters

| Parameter | Value | Description |
|-----------|-------|-------------|
| Freq | 1650 MHz | Core frequency |
| Req Size | 512 bytes | Request size |
| Rd Bandwidth | 600 GB/s per port | Read bandwidth |
| Wr Bandwidth | 600 GB/s per port | Write bandwidth |
| Rd Outstanding | 128 128 128 128 | Read outstanding transactions |
| Wr Outstanding | 64 64 64 64 | Write outstanding transactions |
| Qos | 8 (scope 0-15) | Quality of Service levels |
| Mpam Id | 1 | MPAM resource identifier |
| Wrr Weight | 6 | Weighted Round Robin weight |

### 1.4 Vector Core Specific Parameters

| Parameter | Value | Description |
|-----------|-------|-------------|
| Freq | 1650 MHz | Vector core frequency |
| Req Size | 128 bytes | Request size |
| Rd Bandwidth | 38 GB/s per port | Read bandwidth |
| Wr Bandwidth | 38 GB/s per port | Write bandwidth |
| Rd Outstanding | 128 | Read outstanding transactions |
| Wr Outstanding | 96 | Write outstanding transactions |
| Qos | 8 | Quality of Service levels |
| Mpam Id | 2 | MPAM resource identifier |

### 1.5 Clock Frequencies

**Source: `parameter_AI_top/TopologyAndIDMap.cfg`**

| Module | Frequency (GHz) |
|--------|-----------------|
| noc_clk | 2.5 |
| aic_clk | 1.5 |
| aiv_clk | 1.5 |
| l2b_clk | 2.2 |
| taskScheduler_clk | 1.0 |
| cpu_clk | 2.0 |

---

## 2. HA (Home Agent) Configuration

### 2.1 HA Overview

The Home Agent manages cache coherence, memory requests, and data routing between AI cores and HBM memory.

**Source: `parameter_AI_bottom/hha.conf`**

### 2.2 MPAM (Memory Bandwidth Allocation) Configuration

| Parameter | Value | Description |
|-----------|-------|-------------|
| `p_max_memory_bandwidth` | 134 GB/s | Maximum memory bandwidth |
| `p_num_of_windows` | 32 | MPAM sampling windows |
| `p_dmc_clk_per_window` | 256 | Clock cycles per window |
| MPAM_lower_limit (partitions 0-15) | 0 GB/s | Per-partition lower limit |
| MPAM_upper_limit (partitions 0-15) | 134 GB/s | Per-partition upper limit |

### 2.3 Partition Configuration

| Partition | PartID | Set Num | MPAM Lower | MPAM Upper |
|-----------|--------|---------|------------|------------|
| AI Core | 1 | 2 | 264 GB/s | 264 GB/s |
| AI Vector | 2 | 2 | 264 GB/s | 264 GB/s |
| DVPP | 3 | - | - | - |
| QIC | 4 | - | - | - |
| L3Tag | 5 | - | - | - |
| Media | 6 | - | - | - |
| GPU | 7 | - | - | - |
| IO | 8 | - | - | - |

### 2.4 Coherence Protocol

| Parameter | Value | Description |
|-----------|-------|-------------|
| `p_coherence_protocol` | MESI | Cache coherence protocol |
| `p_atomic_operation_strategy` | HOME | Atomic operation handling |
| `p_cross_domain_dat_fwd_enable` | true | Cross-domain data forwarding |

### 2.5 Directory Configuration

| Parameter | Value | Description |
|-----------|-------|-------------|
| `l2CacheReplaceStrategy` | LRU | Cache replacement policy |
| `l2CacheModeEn` | true | L2 cache mode enabled |
| `p_dirSetCntPerL2` | 512 | Directory sets per L2 cache |
| `p_l2CacheDirWayCnt` | 10 (24 for 1630) | Directory ways |
| `p_l2CacheTagWayCnt` | 10 | Tag ways |
| `p_sectorCacheEn` | true | Sector cache enabled |
| `p_sectorNumPerCacheLine` | 4 | Sectors per cache line |

### 2.6 Buffer Depths

| Buffer Type | Direction | Depth |
|-------------|-----------|-------|
| req_buffer | RX | 10 |
| rsp_buffer | RX | 13 |
| snp_buffer | RX | 10 |
| dat_buffer | RX | 13 |
| req_buffer | TX | 17 |
| rsp_buffer | TX | 16 |
| snp_buffer | TX | 16 |
| dat_buffer | TX | 20 |

### 2.7 Ingress Queue Configuration

| Parameter | Value | Description |
|-----------|-------|-------------|
| `p_ingress_queue_num` | 1 | Number of ingress queues |
| `p_req_mem_size` | 512 | Request buffer reservation per harden |
| `p_req_mem_bank_num` | 4 | Memory banks |
| `p_req_mem_group_num` | 128 | Memory groups |
| `p_sleep_buffer_depth` | 48 | Sleep buffer depth |

### 2.8 Latency Parameters

| Parameter | Value | Description |
|-----------|-------|-------------|
| `p_snp_lat_ring_to_rxSnpBuf` | 7 cycles | Snoop latency |
| `p_dat_lat_ring_to_rxDatBuf` | 2 cycles | Data latency |
| `p_req_lat_ring_to_rxReqBuf` | 9 cycles | Request latency |
| `p_rsp_lat_ring_to_rxRspBuf` | 2 cycles | Response latency |

### 2.9 QoS Configuration

| Parameter | Value | Description |
|-----------|-------|-------------|
| `p_qos_level_num` | 8 | Number of QoS levels |
| back_pressure_src | DHA | Back pressure source |
| p_hard_limit_enable | all false | Hard limit disabled |
| p_static_qos_enable | all false | Static QoS disabled |
| p_static_qos_value | 3 | Understream static QoS |

### 2.10 DAW (Die Address Window) Configuration

**Source: `parameter_AI_bottom/daw.cfg`**

| Parameter | Value | Description |
|-----------|-------|-------------|
| `HApartitionNum` | 16 | Number of HA partitions |
| `hha_intlv_mode` | 4 (ipoly_2level) | Interleaving mode |
| `domain_num` | 2 | Number of domains |
| `chip_addr_offset` | 0x10000000000 (128GB) | Chip address offset |

**Domain Configuration:**
- Domain 0: dies 0,1,2,3,4,5,6,14
- Domain 1: dies 7,8,9,10,11,12,13,15

### 2.11 HA Clock Configuration

| Module | Frequency (GHz) |
|--------|-----------------|
| hha_clk | 2.2 |
| l3d_clk | 2.0 |

---

## 3. HBM (High Bandwidth Memory) Configuration

### 3.1 HBM Overview

HBM provides high-bandwidth off-chip memory with 256-bit data bus width.

**Source: `parameter_AI_top/TopologyAndIDMap.cfg`, `parameter_AI_bottom/hha.conf`**

### 3.2 Memory Type Configuration

| Parameter | Value | Description |
|-----------|-------|-------------|
| `mem_type` | HBM_HHA | Memory type |
| `hbm_dmc_clk_frequency` | 1.6 GHz | HBM DMC clock |
| `DDR version` | hbm_v121 (bottom) / bailu (top) | DDR revision |

### 3.3 DMC (Dynamic Memory Controller) Configuration

| Parameter | Value | Description |
|-----------|-------|-------------|
| `p_dmcDatBusWidthInBit` | 256 | Data bus width (32B) |
| `p_dmcBusrtSizeInByte` | 32 | Burst size (32B for HBM) |
| `p_clk_ratio` | 0x2 | Half of DMC frequency |
| `p_dmc_cnt_per_pipe` | 1.0 | DMC per pipe |
| `p_ddr_acc_len` | 8 | 128Byte cmd for DMC |

### 3.4 Compression Configuration

| Parameter | Value | Description |
|-----------|-------|-------------|
| `p_dmc_compress_enable` | false | Compression enable |
| `p_dmc_compress_trans_en` | true | Compressed transaction enable |
| `p_dmc_compress_trans_row_size` | 32 | Row size for compression |
| `p_dmc_compress_algorithm` | 0 (fpc_4_pattern) | Compression algorithm |
| `p_dmc_compress_page_log_size` | 18 | Page size log |
| `p_dmc_compress_page_num` | 32 | Number of pages |

### 3.5 HBM DMC Clock Frequencies

| Memory Type | Frequency (GHz) |
|-------------|-----------------|
| HBM DMC | 1.6 |
| LPDDR DMC | 2.75 |
| Bailu DMC | 0.8 |

---

## 4. FIFO and interconnect Configuration

### 4.1 AFIFO Configuration

**Source: `parameter_AI_top/Afifo.cfg`, `parameter_AI_bottom/Afifo.cfg`**

| Channel | Latency | Depth |
|---------|---------|-------|
| REQ | 6 | 15 |
| RSP | 6 | 15 |
| SNP | 6 | 15 |
| DAT | 6 | 15 |

### 4.2 L3 Interconnect Configuration

**Source: `parameter_AI_top/L3Inf.cfg`**

| Parameter | Value | Description |
|-----------|-------|-------------|
| `p_debugEn` | false | Debug enable |
| `p_perfEn` | true | Performance monitoring enable |
| `p_perfPeriodCycle` | 100000 | Performance period |
| `p_limitEn` | true | Rate limiting enable |
| `p_reqLimitSize` | 128 | Request limit |
| `p_rspLimitSize` | 128 | Response limit |
| `p_datLimitSize` | 128 | Data limit |
| `p_snpLimitSize` | 128 | Snoop limit |

### 4.3 L3 Cache Configuration

**Source: `parameter_AI_top/system_setup.cfg`**

| Parameter | Value | Description |
|-----------|-------|-------------|
| cluster_no | 8 | Number of clusters |
| L3_tag_num | 4 | L3 tag banks |
| L3_dat_num | 4 | L3 data banks |
| main_clk_period | 16 | Main clock period (ps) |
| hha_clk_period | 32 | HHA clock period (ps) |
| dmc_clk_period | 15 | DMC clock period (ps) |

### 4.4 SFC (Schedule Flow Control)

**Source: `parameter_AI_top/bridge.ini`**

| Parameter | Value | Description |
|-----------|-------|-------------|
| SFC_EN | true | SFC enable |
| TX_FIFO_DELAY | 8 | TX FIFO delay |
| RDRESP_DELAY | 32 | Read response delay |
| SCHEDULE_DELAY | 11 | Schedule delay |
| RDRESP_QUEUE_DEPTH | 32 | Read response queue |
| BUS_UTIL_LOW | 12 | Low bus utilization threshold |
| BUS_UTIL_MID | 24 | Mid bus utilization threshold |
| BUS_UTIL_HI | 48 | High bus utilization threshold |

---

## 5. SDMA Configuration

### 5.1 SDMA Master Configuration

**Source: `parameter_AI_top/sdmam.conf`**

| Parameter | Value | Description |
|-----------|-------|-------------|
| `p_sdma_sq_table_num` | 40 | Source queue tables |
| `p_sdma_sq_table_log_size` | 16 | 64K entries per table |
| `p_sdma_cq_table_num` | 40 | Completion queue tables |
| `p_sdma_cq_table_log_size` | 16 | 64K entries per table |
| `p_sdmam_channel_num` | 40 | DMA channels |
| `p_sdmam_downStream_ost_per_channel` | 2 | Outstanding per channel |
| `p_sdmam_downStream_ost_total` | 63 | Total outstanding |
| `p_sdmam_frequency` | 1 GHz | SDMA frequency |
| `p_task_sending_rate` | 100 GB/s | Task sending rate |

### 5.2 SDMA Accelerator Configuration

**Source: `parameter_AI_top/sdmaa.conf`**

| Parameter | Value | Description |
|-----------|-------|-------------|
| `p_sdmaa_ingress_queue_capacity` | 64 | Ingress queue depth |
| `p_sdmaa_level1_split_buffer_capacity` | 1 | L1 split buffer |
| `p_sdmaa_level2_split_buffer_capacity` | 6 | L2 split buffer |
| `p_sdmaa_wr_pend_buffer_capacity` | 192 | Write pending buffer |
| `p_sdmaa_rd_irs_buffer_capacity` | 13 | Read IRS buffer |
| `p_resource_pool_size` | 4096 | Resource pool size |

---

## 6. System Topology

### 6.1 Chip Topology

**Source: `parameter_AI_top/TopologyAndIDMap.cfg`**

| Parameter | Value | Description |
|-----------|-------|-------------|
| `chip_version` | 1982 | Chip version |
| `aicore_type` | V200 | AI Core type |
| `noc_type` | MULTI_RING | NOC topology type |
| `noc_route_type_num` | 2 | Number of routing types |
| `direct_link_hha_l2` | true | Direct link HA-L2 |
| `l2_bufferless_en` | true | Bufferless L2 enable |
| `l2_datbypass_en` | false | L2 data bypass |
| `direct_link_l2_cnt` | 1 | Direct L2 link count |

### 6.2 Port Configuration

**AI Core Port List:**
```
ai_core_port_list: 0x0 0x1 0x2 0x3 0x4 0x5 0x6 0x7 0x8 0x9 0xa 0xb 0xc 0xd 0xe 0xf 0x10 0x11 0x12 0x13
ai_vector_port_list: 0x0 0x1 0x2 0x3 0x4 0x5 0x6 0x7 0x8 0x9 0xa 0xb 0xc 0xd 0xe 0xf 0x10 0x11 0x12 0x13 (x2)
port_cnt_per_aic: 2
```

### 6.3 NUMA Configuration

| Parameter | Value | Description |
|-----------|-------|-------------|
| `numa_hha_local_en` | false | NUMA HA locality |
| `numa_hha_cluster_id_start_bit` | 36 | Cluster ID start bit |
| `numa_l2cache_local_en` | false | NUMA L2 cache locality |
| `numa_l2buffer_local_en` | false | NUMA L2 buffer locality |

---

## 7. File Reference Summary

| File | Location | Purpose |
|------|----------|---------|
| `env_cfg.py` | parameter_AI_top/ | AI Core environment parameters |
| `Tg_Model.conf` | parameter_AI_top/ | Traffic generator model config |
| `TopologyAndIDMap.cfg` | Both | Topology and ID mapping |
| `hha.conf` | parameter_AI_bottom/ | Home Agent configuration |
| `daw.cfg` | Both | Die Address Window configuration |
| `bridge.ini` | parameter_AI_top/ | DDR/HBM bridge configuration |
| `sdmam.conf` | parameter_AI_top/ | SDMA Master configuration |
| `sdmaa.conf` | parameter_AI_top/ | SDMA Accelerator config |
| `L3Inf.cfg` | parameter_AI_top/ | L3 interconnect configuration |
| `Afifo.cfg` | Both | Async FIFO configuration |
| `system_setup.cfg` | parameter_AI_top/ | System-level setup |
| `crossbar.cfg` | parameter_AI_top/ | Crossbar configuration |

---

## 8. Architecture Block Diagram

```
+------------------+     +------------------+     +------------------+
|   AI Core (24)   |     |   AI Core (24)   |     |   AI Core (24)   |
|  +------------+  |     |  +------------+  |     |  +------------+  |
|  |  L2 Cache  |  |     |  |  L2 Cache  |  |     |  |  L2 Cache  |  |
|  |   192MB    |  |     |  |   192MB    |  |     |  |   192MB    |  |
|  +------------+  |     |  +------------+  |     |  +------------+  |
|  |  NOC Ring  |  |     |  |  NOC Ring  |  |     |  |  NOC Ring  |  |
|  +------+-----+  |     |  +------+-----+  |     |  +------+-----+  |
|         |        |     |         |        |     |         |        |
+---------+---------+-----+---------+---------+-----+---------+---------+
                          3DIO Interconnect
                          (48 ports/die)
+---------+---------+-----+---------+---------+-----+---------+---------+
|         |        |     |         |        |     |         |        |
|  +------+-----+  |     |  +------+-----+  |     |  +------+-----+  |
|  |  NOC Ring  |  |     |  |  NOC Ring  |  |     |  |  NOC Ring  |  |
|  +------------+  |     |  +------------+  |     |  +------------+  |
|  |  L2 Cache  |  |     |  |  L2 Cache  |  |     |  |  L2 Cache  |  |
|  +------------+  |     |  +------------+  |     |  +------------+  |
|  |     HA     |  |     |  |     HA     |  |     |  |     HA     |  |
|  |  (16 par)  |  |     |  |  (16 par)  |  |     |  |  (16 par)  |  |
+------------------+     +------------------+     +------------------+
         |                        |                        |
         +------------------------+------------------------+
                                  |
                    +-------------+-------------+
                    |     HBM Memory           |
                    |   (256-bit bus @ 1.6GHz) |
                    +-------------------------+
```

---

*Document generated from DV200 configuration files*
