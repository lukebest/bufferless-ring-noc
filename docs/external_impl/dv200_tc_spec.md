# DV200 MicroBench 用例规格说明（17 个用例）

**快速索引**

| ID | 位置 |
|----|------|
| `af01` | [§2.1 `af01`](#21-af01) |
| `af02` | [§2.2 `af02`](#22-af02) |
| `af03` | [§2.3 `af03`](#23-af03) |
| `g01` | [§2.4 `g01`](#24-g01) |
| `g02` | [§2.5 `g02`](#25-g02) |
| `bl00` | [§2.6 `bl00`](#26-bl00) |
| `bl01` | [§2.7 `bl01`](#27-bl01) |
| `bl04` | [§2.8 `bl04`](#28-bl04) |
| `b02` | [§2.9 `b02`](#29-b02) |
| `b03` | [§2.10 `b03`](#210-b03) |
| `o05` | [§2.11 `o05`](#211-o05) |
| `m11` | [§2.12 `m11`](#212-m11) |
| `ll17` | [§2.13 `ll17`](#213-ll17) |
| `d07` | [§2.14 `d07`](#214-d07) |
| `d08` | [§2.15 `d08`](#215-d08) |
| `e06` | [§2.16 `e06`](#216-e06) |
| `e07` | [§2.17 `e07`](#217-e07) |

逐用例细节在 §2（每条含“目录 / 内核 / SQ / 参数块 / 数据区 / 输入输出 / 定位 / 激励 / 参数槽表 / warmup / 内核行为”）。下面的 §0 是共性约定，§1 是同族横向分析，§3 是人工审视清单，附录是内核参数、SRAM 分区与 17 个用例的派生常量总表。

> 用例来源：`esl/TOP/top_Davinci/export_dv200_12top_2bot/microbench_all/`（根目录平铺；`L2C_microbench/` 下有同样 17 个目录的逐字节副本）
> 生成日期：2026-11-24；激励层（§0.10、各用例「激励」段、附录 C）核对日期：2026-11-28
> 覆盖：`af01 af02 af03 g01 g02 bl00 bl01 bl04 b02 b03 o05 m11 ll17 d07 d08 e06 e07`
>
> 证据等级：
> - **【仓库事实】**：直接读 `mb_test_self_task.toml` / `mb_test_warmup_task.toml` / `mb_test_sq.toml` / `sq_top.toml` / `*.cce` 得到。
> - **【已验证】**：跨文件交叉核对一致（如 `para_offset` 语义、目录名 ↔ 参数槽数值、bin 副本 md5）。
> - **【待确认】**：仓库无法证明（warmup 触发条件、各用例在脚本里的开关、部分槽位到内核入参的映射），列出但不臆造。

## 0. 共性约定

### 0.1 用例目录与文件构成【仓库事实】

每个用例目录固定包含 5–8 个文件：

| 文件 | 作用 |
|------|------|
| `sq_top.toml` | SQ/CQ 基址 `sq_base_addr=0x8008000000`、`cq_base_addr=0x8010000000`、`sq_ns_swap_buffer_addr=0x8020000000`，`[[sq]] name="mb_test" id=0` |
| `mb_test_sq.toml` | 任务挂载：`[[tasks]] name="mb_test_self"`（带 warmup 的用例另有 `mb_test_warmup`），`sqe_type="AIC"`，`id` 见各用例 |
| `mb_test_self_task.toml` | self 任务：`block_dim`/`group_dim`/`group_slice`/`title`/`hbm_para_addr`、`input_para_array`、`output_para_array`、`[BIN]` |
| `mb_test_warmup_task.toml` | warmup 任务（仅 11 个用例有）：结构同上，`hbm_para_addr=0x9088000000` |
| `test_*.cce` / `.S` | 内核源码 / 反汇编 |
| `test_*self.bin` / `test_*warmup.bin` | 内核二进制（g/bl/b/o/m 的 warmup bin 与对应的 self bin **md5 相同**，只有 e 族另载 `@0x9048000000`） |

### 0.2 参数数组语义【已验证】

- `para_offset` 是**参数槽序号**，参数块地址 = `hbm_para_addr + 8 × para_offset`（地址按 8 字节递增，af01 共 19 项 → 152 B，与 `DV200_WORKLOAD_MEMORY_CORE_QA_zh.md` 一致）。
- 全 17 个用例的 `input_para_array` 只有 **slot 0** 是绝对地址（`0x90c0000000` 输入基址），`para_type=0`；中间所有 slot 都是**小偏移/标量**（`addr` 字段即数值），`para_type=1`、`hbm_para_offset_en=1`；输出只有 `output_para_array` 里的一项（最后一个 slot），`para_type=0`，是绝对地址。
- 目录名里的 `req/stride/tsize/rd/wr/loop/atomic` 与该用例的 slot 数值**逐项相等**（如 af01：slot1=`0x100`=req256、slot2=`0x200`=stride512、slot5=`0xdc800`=rd903168、slot7=`0x1`=loop1、slot9=`0x0`=atomic0）；`aic_access` 内核例外：目录名 `loop` 对应 **slot8**（`repeats`），slot7 是 `instruction_offset`，目录名不包含它。
- slot 0 的 `size` = `block_dim × 每 block 声明跨度`，17 个用例全部是 `120 × X`。注意它是**声明值**，不一定等于内核真正走到的地址跨度：`aic_access` 族的声明值按 `num_loop × instruction_offset` 计，而块间实际步进是 `stride_forward_loop × instruction_offset`（b/bl 族差 6 倍，d08 差 16 倍）；`ll17` 的声明值 7 340 032 B/block 更只是实际 256 MB 跨度的 1/36。逐例对照见附录 C。
- `input_para_array` 与 `output_para_array` 的 `size` 必须相同（af01 `AF01_L2_REPORT.md` §2.2 已说明）。注意**每项的 `size` 都是同一个值**（该用例的声明数据区大小），不是该槽位自身的长度。
- `block_dim = 120` 由 HWTS（`Davinci_Software/common/hwts`）按 `block_dimen` 派发 120 个 block（`basic_qtask_slot.cc:696`），与内核的 `num_block`（nz/v2 的 slot12、v310 的 slot11，= 0x78）取值一致；warmup 与 self 各派发一次。

### 0.3 目录名字段含义【已验证 5 个字段，其余推断】

| 字段 | 含义 | 证据 |
|------|------|------|
| `<fmt>` = `nz` / `nd` | 数据排布：NZ 分形 / ND 连续 | 内核名 `*_nz_*` / `*_nd*_` |
| `req<B>` | 单次拷贝指令的 burst 长度（`burst_len` / `req_size`） | slot1 |
| `stride<B>` / `srcd<B>` | 相邻 burst 起始地址间隔；新内核写作 `srcd` | `stride`=slot2（nz/v310）；v2/v3 的 `src_d` 见下行 |
| `tsize<B>` | 单 tile（单次指令搬运）大小 | slot3（nz/v2 的 `rd_tile_size`）；v3 的 `tile_size`=slot1 |
| `rd<B>` / `wr<B>` | 每 block 读 / 写字节数；`=0` 表示该方向不发访存 | slot5/6 |
| `d<B>` / `srcd<B>` | 矩阵 `d_value`（最内维）与 `src_d`（行距） | v2：`d_value`=slot1、`src_d`=slot10；v3：`d_value`=slot3、`src_d`=slot4 |
| `cuttype<N>` / `kcut<N>` | 横向/纵向切分类型 | v2：`cut_type`=slot11；v3：`k_cut_size`=slot10、`cut_type`=slot11 |
| `loop<N>` | 整体重复次数 | slot7（v2/v3）、slot8（`aic_access`） |
| `atomic<N>` | `0` 普通读写；`1`/`2` atomic add f32/f16 | slot9 |

> 以下表为基础：`num_burst = tsize / req`、每 tile 地址跨度 `= num_burst × stride`（af01：64512/256 = **252** 个 256 B burst，跨度 252×512 = 129 024 B；每 block 14 tile）。目录名里的 `tsize` 是**有效载荷**，不是地址跨度；只有 `stride == req`（如 bl01）时二者才相等。

### 0.4 四个内核家族【仓库事实】

| 内核 | 入参数 | 所在用例 | 关键行为 |
|------|--------|----------|----------|
| `test_double_buffer_nz_self` | 19 | af01-03、g01-02 | NZ 输入，`L1_A_BUF0/BUF1` 双缓冲、`L0A/L0B/L0C` ping-pong；每 tile：读 GM→L1 → 8 次 `mad` → L0C→GM |
| `test_aic_access_v310_self` | 24 | bl00/01/04、b02/03、d07/08、e06/07 | 通用访问内核；支持 `loop1_stride`（指令级 multi-tile）、`stride_backward`、`block_per_group`/`group_offset`、`half_shift`（1：奇偶块远近交替，2：半核空跑）、`barrier_all` |
| `test_double_buffer_nz_v2_self` | 19 | m11、ll17 | NZ + `cut_type`（0 纵向 / 1 横向）跨 block 切矩阵，`src_d` 决定块内切列数 |
| `test_double_buffer_ndnz_v3_self` | 16 | o05 | ND↔NZ 往返（`copy_gm_to_cbuf_multi_nd2nz` + `nz2nd` 写回），按 `d_value/src_d/cut_type` 行列切分 |

### 0.5 二进制与版本【仓库事实】

| 内核 | bin 大小 | 说明 |
|------|----------|------|
| `test_double_buffer_nz_self.bin` | 1136 B | 本包 30 个目录（含 af00–af03、g00–g04 及 g 的 warmup bin）**md5 完全相同**（`e84558a5…`），即**同一份二进制用不同参数跑** |
| `test_aic_access_v310_self.bin` | 1424 B | 本包 364 个目录共用（`893e0318…`），含 bl/b/d/e 全部用例及 e 族的 `_warmup.bin` |
| `test_double_buffer_nz_v2_self.bin` | 1384 B | 本包 140 个目录共用（`88b252cf…`），含 m11/ll17 以及 m11 的 `_warmup.bin`；另有 6 个目录用 `14277e3a…`（不在本文 17 个用例内） |
| `test_double_buffer_ndnz_v3_self.bin` | 1368 B | o05（`3cc481ef…`，本包 254 个目录共用）；`test_aic_access_v310_warmup.bin` 在同一包里有 4 种内容（108 个目录是 ndnz 的 `3cc481ef…`、207 个是 `893e0318…`、其余两种各 64/50 个），**o05 目录属于“warmup 文件内容 = ndnz 内核”的那 108 个** |

> 与 `export_dv200_12top_2bot/case/mbtest_af01_*/` 对比：那边的 `.bin.orig` 与本包 af01 `.bin` **完全相同**（`e84558a5…`），而正式 `.bin` 是打过 8 处 4 字节补丁的版本（`2c1339bc…`，见 `AF01_L2_REPORT.md` §4.3–4.4）。因此 **ESL 侧**跑 af01/af02/af03/g01/g02（共用同一份 bin）需要这 8 处补丁；**外部 simulator 不执行 `.bin`**，只需按本文件的激励口径生成事务，不受该补丁影响。

### 0.6 任务级配置（17 个用例完全相同）【仓库事实】

```
sqe_type = "AIC"      latency = 1           block_dim = 120
schem = 1 (SM_BATCH)  group_dim = 2         group_slice = 60
simt_dcu_sm_size = "0x20000"                aic_icache_prefetch_cnt = 0
hbm_para_addr = "0x9080000000"   sub_hbm_para_addr = "0x9080000000"
```

`ticket_id = 0` 只出现在 `aic_access` 内核的用例里（bl00/bl01/bl04/b02/b03/d07/d08/e06/e07）。所有 warmup 任务都用 `hbm_para_addr = "0x9088000000"`（参数块后移 8 MB，避开 self 的参数块）。

warmup 与 self 的参数差异只有三类（逐例数值见 §2 与附录 C）：

| 族 | 差异 | 地址集是否相同 |
|----|------|----------------|
| g01/g02、o05、m11 | `repeats`（slot7）→ 1，其余全同 | **相同**（repeats 不改变地址） |
| bl00/bl01/bl04、b02/b03 | `repeats`（slot8 `0xa` → `0x1`），其余全同 | **相同** |
| e06/e07 | `wr_size_per_block`（slot4）×2、`block_offset_en`（slot13）0→1（`block_per_group=1` 时该位不生效）、输出 `0x90c0000000`→`0x91b0000000`、`[BIN]` 改载 `0x9048000000` | **不同**（写区间整体搬到 `0x91b0000000` 起） |

注：`stride_backward_en`（slot15）在 e 族 self/warmup 都是 0，**并非** 1→0。

### 0.7 平台配置【仓库事实，取 `export_dv200_12top_2bot/`】

| 项 | 值 | 文件（`file:line` 相对 `export_dv200_12top_2bot/`） |
|----|----|------|
| L2 缓存 | 开（`l2CacheModeEn = true`、`p_disable_L2 = false`） | `parameter_AI_bottom/hha.conf:278,353` |
| L1.5 / COC tag | 工程默认关（`p_tag_enable = false`、`p_tag_always_hit = false`）；`script_tools/bw_script/sim_start.sh` 按用例前缀改写（`bl`/`ol`/`sl`：开且 always hit；`b`/`d`/`e`/`g`/`m`/`o`：关；其余：开但不 always hit），见 §3 第 11 条 | `parameter_AI_top/coalesce_buffer.cfg:68-69` |
| HA 预取 | 关（`p_prefetch_l2_en = false`）；`sim_start.sh` 不涉及预取开关 | `hha.conf:281` |
| L2 预热 | `p_l2_warm_up_type = 0`（不启用模型内置预热），因此用例自带 warmup 任务 | `hha.conf:750` |
| L2 容量 | 1.28 MB/L2Buf（512 set × 10 way × 256 B），3 个 L2Buf/DHA → 3.84 MB/DHA | `docs/dv200_external_impl/06_hha_l2buf.md`（`hha.conf` 的 “20MB/L2Buf” 为旧注释） |
| `parameter_base/CubeSmmu.csv` | 12top 工程**存在**该文件，数据段 cacheable 属性按 `docs/dv200_external_impl/09_interleaving.md` 校验 | `parameter_base/CubeSmmu.csv` |

> 6top 工程（`export_dv200_6top_1bot`）在本仓库中不存在；`docs/dv200_external_impl/10_verification.md` §2 明确“6top_1bot 不可运行，不得作为基线”。本文件所有路径与数值均以 12top 为准。

### 0.8 运行与验收【仓库事实】

```csh
cd esl/TOP/top_Davinci/export_dv200_12top_2bot
cp -r microbench_all/mbtest_<id>_... case/          # 或整目录拷入
echo "chip0.die0 ./case/mbtest_<id>_.../ sq_top.toml" > case/top.toml
csh run.csh 0 run 16 [cycles]                       # 内部：./sim <cycles>
```

- `case/top.toml` 当前默认指向 `mbtest_d03_req128_stride4096_rd1835008_wr0_loop1_atomic0`，直接 `csh run.csh 0 run` 跑的不是本文用例；对比时临时改写该行，不要提交。
- `microBenchTest-v200.py` 会遍历 `./microbench` 下每个子目录依次改写 `case/top.toml` 并运行，日志落在 `./microbenchLog/<case>_log`。
- `run.csh 0 run 16` 会改写 `soc_mp.cfg` 的 `esl_top_thread_cnt` 并重建 `log/`；需要保留现场时直接 `./sim <cycles>`。

| 验收项 | 期望 |
|--------|------|
| 退出 | 日志 `whole system exit at cycles : <N>`，`EXIT=0` |
| 任务 | warmup（如存在）和 self 都出现 `TASK_DONE`；每个 block 有 `block_start`→`block_end` |
| L2 | `log/HALog/HA_*_state.txt` 的 `Pipeline sum` 段：`TAG hit`/`Dir hit`/`Miss` 求和（`L2cache_stats.log` 为空，属死代码） |
| HBM | `log/HBMCLog/HBMC_*_state.txt`：`Total 256B Read`/`Total 256B Write` 求和 |
| 带宽 | 只取 self 段（`parse_log.py` 两任务时取 test 段；`device.py` 自动检测 warmup 结束后的平稳段） |

### 0.9 用例总览表【仓库事实】

| ID | 目录名字段（`fmt/req/stride/tsize/rd/wr/loop/atomic`） | 内核 | warmup | 每 block 声明字节 | 备注 |
|----|------------------------------------------------------|------|:------:|---------------|----------|
| `af01` | `nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0` | `test_double_buffer_nz_self` | N | 1806336 | 唯一有实测基线的用例（43 120 cycle，12top） |
| `af02` | `nz_req128_stride512_tsize31744_rd888832_wr888832_loop1_atomic0` | `test_double_buffer_nz_self` | N | 3555328 |  |
| `af03` | `nz_req64_stride512_tsize31744_rd888832_wr888832_loop1_atomic0` | `test_double_buffer_nz_self` | N | 7110656 |  |
| `g01` | `nz_req256_stride512_tsize64512_rd516096_wr516096_loop4_atomic0` | `test_double_buffer_nz_self` | Y | 1032192 |  |
| `g02` | `nz_req128_stride512_tsize31744_rd507904_wr507904_loop4_atomic0` | `test_double_buffer_nz_self` | Y | 2031616 |  |
| `bl00` | `req512_stride4096_rd196608_wr0_loop10_atomic0` | `test_aic_access_v310_self` | Y | 1572864 |  |
| `bl01` | `req256_stride256_rd196608_wr0_loop10_atomic0` | `test_aic_access_v310_self` | Y | 196608 |  |
| `bl04` | `req64_stride4096_rd196608_wr0_loop10_atomic0` | `test_aic_access_v310_self` | Y | 12582912 |  |
| `b02` | `req256_stride4096_rd196608_wr0_loop10_atomic0` | `test_aic_access_v310_self` | Y | 3145728 |  |
| `b03` | `req128_stride4096_rd196608_wr0_loop10_atomic0` | `test_aic_access_v310_self` | Y | 6291456 |  |
| `o05` | `nd_tsize32768_rd786432_wr0_d256_srcd512_loop4_atomic0` | `test_double_buffer_ndnz_v3_self` | Y | 1572864 |  |
| `m11` | `nz_req128_srcd512_tsize131072_rd262144_wr0_cuttype1_loop8_atomic0` | `test_double_buffer_nz_v2_self` | Y | 262144 |  |
| `ll17` | `nz_req128_srcd262144_tsize131072_rd1835008_wr0_cuttype1_loop1_atomic0` | `test_double_buffer_nz_v2_self` | N | 7340032 | 声明 840 MB 数据区 |
| `d07` | `req256_stride256_rd0_wr1572864_loop1_atomic0` | `test_aic_access_v310_self` | N | 1572864 |  |
| `d08` | `req256_stride4096_rd0_wr1572864_loop1_atomic0` | `test_aic_access_v310_self` | N | 25165824 | 声明 2.75 GB 数据区（最大） |
| `e06` | `req256_stride4096_rd0_wr1048576_loop1_atomic0` | `test_aic_access_v310_self` | Y | 16777216 |  |
| `e07` | `req128_stride4096_rd0_wr524288_loop1_atomic0` | `test_aic_access_v310_self` | Y | 16777216 |  |

> 「每 block 声明字节」= `size / 120`，是 TOML 的地址预算，**不等于块间实际步进**：
> - af/g 族：声明 = 实际块跨度（1 806 336 / 3 555 328 / 7 110 656 / 1 032 192 / 2 031 616）。
> - bl00/bl04/b02/b03：声明是实际跨度的 6 倍（262 144 / 2 097 152 / 524 288 / 1 048 576）；bl01 恰好相等（196 608）。
> - d07 = 实际（1 572 864）；d08 声明是实际的 16 倍（实际 1 572 864）。
> - e06/e07：声明 = 实际（16 777 216）。
> - o05：声明是实际的 2 倍（实际 786 432）；m11：声明是**有效载荷**，实际跨度 524 288。
> - ll17：声明 7 340 032 只是实际跨度（≈256 MB）的 1/36。
> 逐例实际值与计算式见附录 C。

### 0.10 激励生成模型（外部 simulator 实现口径）【已验证】

前 9 小节描述“配置”。本节描述“激励”：如何从参数槽得到完整的 `(block, op, addr, len)` 序列。17 个用例只有 4 种生成器，逐例的派生常量见附录 C；实现者只需实现本节 4 段伪码 + 附录 C 的常数。

#### 0.10.1 术语与统一输出

| 术语 | 含义 |
|------|------|
| `block` | b ∈ [0, 120)，由 HWTS 按 `block_dimen` 派发；block 内保序，block 间无依赖 |
| 指令（instruction） | 一次 `copy_gm_to_cbuf_*` / `copy_matrix_cc_to_gm`；含 `n_burst` 个 burst |
| burst | 一次 CHI 事务，长度 `len` ∈ {64,128,256,512} B |
| `repeat` | 最外层循环。**4 个内核都只用它重复循环，不参与地址计算**，因此 repeats 只放大流量、不扩大 footprint |

统一输出四元组 `(block, op, addr, len)`；`order` 只需在 block 内单调递增（同 block 内按伪码的循环顺序发出）。

#### 0.10.2 通用规则

| 项 | 规则 |
|----|------|
| opcode | 读 → `ReadNoSnp`；写 → `WriteNoSnp`（整 burst 写，`WRITE_NO_SNP_FULL`）。17 例 `atomic_type=0`，**不产生原子事务** |
| 对齐 | 所有 burst 起始地址按 `len` 对齐；`addr` 均为字节地址 |
| 端口 | AIC 2 个 CA port 轮询，同一 burst 的所有 flit 走同一 port（`docs/dv200_external_impl/07_aicore.md` §2） |
| block→核 | `core = block_id % 120`，`die = core/10`（`07_aicore.md` §3.2） |
| group | `group_dim=2`、`group_slice=60`（0–59 → group0，60–119 → group1），仅调度域，不改地址 |
| 数据 | 写数据用固定 pattern 即可；读回数据丢弃，不做正确性比对 |
| 时序 | 只有 af01 有实测标定（`issue_interval=3` AIC cycle、`overhead_cycles=1932`，见 `07_aicore.md` §3.3）。其余 16 例无实测基线，验收只比流量与地址 |

#### 0.10.3 生成器 A：`test_double_buffer_nz_self`（af01–03、g01–02）

```c
// slots: a=<tensor_a>, 1=req, 2=stride, 3=rd_tile, 4=wr_tile, 5=rd, 6=wr,
//        7=repeats, 8=block_offset, ..., 18=<tensor_c>
n_burst_rd = rd_tile / req;                   // af01: 64512/256 = 252
n_burst_wr = wr_tile / req;
n_tile     = rd / rd_tile;                    // af01: 14（5 个用例都 rd == wr）
blk_off    = block_offset ? (rd / req) * stride : 0;   // af01: 3528*512 = 1806336
a_b = tensor_a + b * blk_off;
c_b = tensor_c + b * blk_off;
for (r = 0; r < repeats; r++)
  for (t = 0; t < n_tile; t++) {
    for (j = 0; j < n_burst_rd; j++)
      emit(b, RD, a_b + t * (n_burst_rd * stride) + j * stride, req);
    /* mad × (8 / compute_division)，不产生访存 */
    for (j = 0; j < n_burst_wr; j++)
      emit(b, WR, c_b + t * (n_burst_wr * stride) + j * stride, req);
  }
```

要点：`tsize` 是有效载荷，单 tile 地址跨度是 `n_burst × stride`（af01 为 129 024 B）；读写按 tile 1:1 交替；`repeats` 不改变地址。

#### 0.10.4 生成器 B：`test_aic_access_v310_self`（bl00/01/04、b02/03、d07/08、e06/07）

```c
// slots: a=<tensor_a>, 1=burst, 2=stride, 3=rd, 4=wr, 5=rd_i, 6=wr_i,
//        7=ioff, 8=repeats, 10=barrier_all, 11=block_dim, 12=bpg,
//        15=sb_en, 16=sb_unit, 17=shift, 18=loop1_stride, 23=<tensor_c>
b_eff = (b + shift_block) % block_dim;        // 17 例 shift_block = 0
n_burst = (rd > 0 ? rd_i : wr_i) / burst;
n_loop  = (rd > 0 && wr > 0) ? min(rd/rd_i, wr/wr_i) : max(rd/rd_i, wr/wr_i);
if (sb_en) {
    sb_loop = max(min(stride / sb_unit, n_loop), 1);
    fwd     = (n_loop + sb_loop - 1) / sb_loop;
} else {
    sb_loop = 1;  fwd = n_loop;
}
footprint = fwd * ioff;                       // 块间实际步进
base = (rd > 0 ? tensor_a : tensor_c) + b_eff * footprint;
for (r = 0; r < repeats; r++)
  for (lb = 0; lb < sb_loop; lb++)
    for (lf = 0; lf < fwd; lf++) {
      p = base + lb * sb_unit + lf * ioff;
      for (j = 0; j < n_burst; j++)
        emit(b, rd > 0 ? RD : WR, p + j * stride, burst);
      if (barrier_all) /* pipe_barrier(PIPE_ALL)，不产生访存 */;
    }
```

要点：
- `ioff`（`instruction_offset`）是**单条指令的跨度**，等于 `n_burst × stride`。
- `sb_loop` 决定块内指令怎么铺：`stride/burst ≥ n_loop` 时 `sb_loop = n_loop, fwd = 1`（6 条指令挤在同一 `ioff` 窗口内、只差 `burst_len`）；`stride == burst` 时 `sb_loop = 1, fwd = n_loop`（指令按 `ioff` 首尾相接）。
- 只读用例只发读、只写用例只发写；d07/d08/e06/e07 的 `tensor_c == tensor_a`，即 in-place 写。
- 17 例 `loop1_stride=0`、`block_offset_en` 在 `block_per_group=1` 时无效、`group_offset` 不用、`half_shift=0`，故伪码中略去。

#### 0.10.5 生成器 C：`test_double_buffer_nz_v2_self`（m11、ll17）

```c
// slots: a=<tensor_a>, 1=d_value, 3=rd_tile, 5=rd, 7=repeats,
//        10=src_d, 11=cut_type, 12=num_blocks, 13=bpg, ..., 18=<tensor_c>
n_value    = rd_tile / d_value;               // m11/ll17: 1024
n_tile     = rd / rd_tile;                    // m11: 2, ll17: 14
loop_col   = src_d / d_value;                 // m11: 4, ll17: 2048
loop_row   = ceil(n_tile / loop_col);         // 1
last_inner = n_tile % loop_col;               // m11: 2, ll17: 14
inner_off  = d_value;                         // 128
outer_off  = n_value * src_d;                 // m11: 524288, ll17: 268435456
prev_tiles = (b / bpg) * n_tile;
blk_off    = (prev_tiles / loop_col) * outer_off
           + (prev_tiles % loop_col) * inner_off;   // cut_type=1 分支
base = tensor_a + blk_off;
for (r = 0; r < repeats; r++)
  for (o = 0; o < loop_row; o++)
    for (i = 0; i < loop_col; i++) {
      for (j = 0; j < n_value; j++)
        emit(b, RD, base + o * outer_off + i * inner_off + j * src_d, d_value);
      if (o == loop_row - 1 && i == last_inner - 1) break;  // 见下
    }
```

要点：
- 内层在 `i == last_inner - 1` 处 break，所以每轮实际发 `n_tile` 条指令，不是 `loop_row × loop_col`。
- `last_inner == 0`（`n_tile` 是 `loop_col` 整数倍）时 break 永不触发，内层会跑满 `loop_col` 条（多发 `loop_col - last_inner` 条）。m11/ll17 的 `last_inner` 分别为 2/14，不受影响；实现时按原式保留该分支。
- `repeats` 不改变地址；m11 的 8 轮、ll17 的 1 轮都落在同一组地址上。
- m11 的 `blk_off` 序列：b=0,1 → 0, 256；b=2,3 → 524 288, 524 544；每 2 个 block 前进 524 288 B。
- ll17 的 `blk_off = b × 1792`，120 个 block 全部重叠在同一个 256 MB 窗口内。

#### 0.10.6 生成器 D：`test_double_buffer_ndnz_v3_self`（o05）

```c
// slots: a=<tensor_a>, 1=tile_size, 2=tile_offset, 3=d_value, 4=src_d,
//        5=rd, 6=wr, 7=repeats, 8=bpg, 10=k_cut, 11=cut_type, ..., 15=<tensor_c>
n_value   = tile_size / d_value;              // 32768/256 = 128
n_tile    = max(rd, wr) / tile_size;          // 24
col       = max(d_value, 64);                 // 256
loop_col  = src_d / k_cut / col;              // 512/1/256 = 2
loop_row  = ceil(n_tile / loop_col);          // 12
inner_off = col;                              // 256
outer_off = n_value * src_d;                  // 65536
blk_off   = ((b / bpg) % k_cut) * col
          + ((b / bpg) / k_cut) * loop_row * n_value * src_d;  // cut_type=1
base = tensor_a + blk_off;
for (r = 0; r < repeats; r++)
  for (t = 0; t < n_tile; t++) {
    o = t / loop_col;  i = t % loop_col;
    for (j = 0; j < n_value; j++)
      emit(b, RD, base + o * outer_off + i * inner_off + j * src_d, d_value);
  }
```

要点：o05 的 `blk_off = b × 786 432`，120 个 block 首尾相接；每 block 每轮把 786 432 B 区域**完整、无重叠**读一遍（两条内层指令各覆盖每 512 B 行的一半）；`repeats=4` 重复同一区域。

#### 0.10.7 四族字段映射

| 内核家族 | 指令数/块/轮 | burst 数/指令 | `addr(b, …)` | `len` | 方向 |
|----------|--------------|---------------|--------------|-------|------|
| nz | `rd/rd_tile`（=tile 数） | `rd_tile/req` | `a_b + t·n_burst·stride + j·stride` | `req` | 读 + 写（tile 级 1:1） |
| v310 | `sb_loop × fwd` | `(rd_i 或 wr_i)/burst` | `base + lb·sb_unit + lf·ioff + j·stride` | `burst` | 只读或只写 |
| v2 | `rd/rd_tile`（`last_inner≠0` 时） | `rd_tile/d_value` | `base + o·n_value·src_d + i·d_value + j·src_d`（m11/ll17 的 `o=0`） | `d_value` | 只读 |
| ndnz_v3 | `rd/tile_size` | `tile_size/d_value` | `base + o·n_value·src_d + i·d_value + j·src_d` | `d_value` | 只读 |

#### 0.10.8 实例化示例（af01，对应 `07_aicore.md` §3.1 的 block workload）

```toml
block_dim   = 120
group_dim   = 2
group_slice = 60
[[block]]                       # b = 0..119
id          = b
read_base   = 0x90c0000000 + b*1806336
read_bytes  = 903168            # 有效载荷
read_req    = 256
read_stride = 512
write_base  = 0x90d9d70000 + b*1806336
write_bytes = 903168
write_req   = 256
write_stride= 512
repeats     = 1
# 生成：for t in 0..13: for j in 0..251: Read(read_base + t*129024 + j*512, 256)
#                      for j in 0..251: Write(write_base + t*129024 + j*512, 256)
```

其余 16 个用例按 §0.10.3–0.10.6 对应生成器 + 附录 C 的常数实例化；混合形状（多指令步进、V2 的 break、ND2NZ 的双内层）不能简化成 `07_aicore.md` 的单一 `read_bytes/read_stride` 形式，需按伪码逐指令展开。

---

## 1. 用例族分析

### 1.1 af 族（`test_double_buffer_nz_self`，1:1 读写，无 warmup）

| ID | req | stride | tsize | rd / block | wr / block | loop | 每 block tile 数（rd/tsize） | 每 block 跨度 |
|----|-----|--------|-------|------------|------------|------|------------------------------|---------------|
| `af01` | 256 | 512 | 64512 | 903168 | 903168 | 1 | 14 | 1806336 |
| `af02` | 128 | 512 | 31744 | 888832 | 888832 | 1 | 28 | 3555328 |
| `af03` | 64 | 512 | 31744 | 888832 | 888832 | 1 | 28 | 7110656 |

- 三者 `stride=512`、`rd=wr`、`loop=1`、`atomic=0` 相同；变化的是 `req`（256/128/64）和 `tsize`（af01 为 64512，af02/af03 同为 31744），即 **NZ 排布下的请求粒度扫描**。`num_burst = tsize/req`：af01 每 tile **252** 个 256 B burst（跨度 129 024 B），af02/af03 每 tile **248/496** 个 burst（跨度 126 976/253 952 B）；每 block tile 数 14 / 28 / 28。目录名里的 `tsize` 是有效载荷，地址跨度是 `num_burst × stride`，两者相差 `stride/req` 倍。
- 同族 `af00` 为 `req512/tsize130048/rd=wr=910336/loop1`，bin 与三者同一 md5（同内核）。`copy_case.sh` 的 L2C 列表只点 af01–af03，af00 只存在于本包。
- 声明数据区（slot0 `size`）依次为 af01 216760320 B、af02 426639360 B、af03 853278720 B（每 block 1.73 / 3.39 / 6.78 MB，af03 最大）；输出地址 af01 `0x90d9d70000`，af02/af03 同为 `0x90d96e0000`。
- 实测基线只有 af01：`AF01_L2_REPORT.md` 记录 43 120 cycle、L2 TAG hit 37 + Dir hit 21 + Miss 321 489（命中率 0.018%）、HBM 读 423 360×256 B = 108 380 160 B（= 120 × 903168）、HBM 写 9 227×256 B = 2 362 112 B。af02/af03 的期望值未记录，可在 ESL 上以同命令各跑一次生成基线。
- 三个用例的 `[BIN]` md5 相同，运行的是同一份内核二进制，差异只在参数。`AF01_L2_REPORT.md` §4 的旧 ISA 补丁是否适用于本工程（12top）侧待确认，见 §3 第 1 条。

### 1.2 g 族（`test_double_buffer_nz_self`，1:1 读写，**带 warmup**）

| ID | req | stride | tsize | rd / block | wr / block | loop | 每 block tile 数 | 每 block 跨度 | 输出地址 |
|----|-----|--------|-------|------------|------------|------|-----------------|---------------|----------|
| `g01` | 256 | 512 | 64512 | 516096 | 516096 | 4 | 8 | 1032192 | `0x90cec40000` |
| `g02` | 128 | 512 | 31744 | 507904 | 507904 | 4 | 16 | 2031616 | `0x90ce880000` |

- 与 af 族的差别：**`loop=4`**（af 是 1），**warmup 任务先跑一遍同形状负载**。g01 的 req/tsize 与 af01 相同、g02 与 af02 相同；g01 `rd` 516096（af01 的 57%）、g02 `rd` 507904（af02 的 57%），即每 block 的 tile 数从 14→8、28→16。
- warmup 与 self 的数据形状完全相同（size/req/stride/tsize/rd/wr 一致），只有 `title`、`hbm_para_addr = 0x9088000000` 以及 slot7（`repeats`）由 `0x4` 改为 `0x1` 不同；warmup 与 self 的 bin md5 相同。作用是先把 L2 填热，使 self 段统计到的命中率是稳态值。
- self 的 slot7 = `0x4`、warmup 的 slot7 = `0x1`，而 slot7 是 **`repeats`**（不是 `block_offset`；`block_offset` 是 slot8，self/warmup 同为 `0x1`）。`repeats` 只重复循环、**不参与地址计算**，所以 warmup 与 self 访问**完全相同的地址集**，仅第 1 轮 vs 4 轮的区别——warmup 能覆盖 self 的全部行。
- 与 g00/g03 对比：g00 `req512/tsize130048/rd=wr=520192/loop4`，g03 `req64/tsize31744/rd=wr=507904/loop4`——g 族是 **NZ 请求粒度的 4 档扫描**（512/256/128/64）。

### 1.3 b 族与 bl 族（`test_aic_access_v310_self`，**只读**，`wr=0`，**带 warmup**）

| ID | req | stride | rd / block | loop | instr_offset | 每 block burst 数 | 每 block 实际跨度 | 声明/block | 备注 |
|----|-----|--------|------------|------|--------------|-------------------|-------------------|------------|------|
| `b02` | 256 | 4096 | 196608 | 10 | `0x80000` | 768 | 524288 | 3145728 | |
| `b03` | 128 | 4096 | 196608 | 10 | `0x100000` | 1536 | 1048576 | 6291456 | |
| `bl00` | 512 | 4096 | 196608 | 10 | `0x40000` | 384 | 262144 | 1572864 | |
| `bl01` | 256 | 256 | 196608 | 10 | `0x8000` | 768 | 196608 | 196608 | |
| `bl04` | 64 | 4096 | 196608 | 10 | `0x200000` | 3072 | 2097152 | 12582912 | |

- 这 5 个用例的 `rd_size_per_block` 都等于 196608，差异在 **`req` 大小**：512 / 256 / 256 / 256 / 64；`stride` 为 4096（b02/b03/bl00/bl04）或 256（bl01）；`loop=10` 相同。每 block 每轮读 `rd_size_per_block = 196608 B`，10 轮合计 1966080 B（`repeats` 不改变地址，10 轮读同一区间）。声明值 `size` 从 `0x1680000`（bl01，23.6 MB）到 `0x5a000000`（bl04，1.5 GB），是 baselib 按 `num_loop × instruction_offset` 给的地址预算，**不是实际块间步进**（见 §0.9 表下注）。
- 目录名里的 `bl` 前缀与 `b` 前缀**访问形状可以完全相同**：`bl01` 与 `b01` 参数一致（`req256/stride256/rd196608/loop10`），`bl00/bl04` 也与 `b00/b04` 一致；区别只在 `sim_start.sh` 的匹配分支：`bl*` 命中 `bl|ol|sl` → `ROC_en; ROC_alway_hit_en`（**开 L1.5 且 always hit**），`b*` 命中 `b|e|g|m|o|d` → `ROC_dis; ROC_alway_hit_dis`（**关 L1.5**）；`bl*` 的 bin 与 b* 同 md5，**`bl` 与 `b` 是同一访问形状、不同 L1.5 配置的对照**。用例目录本身不含该配置，需靠启动脚本注入（§3 第 11 条）。
- `instruction_offset`（slot7）：b02 `0x80000`、b03 `0x100000`、bl00 `0x40000`、bl01 `0x8000`、bl04 `0x200000`。内核 `num_burst = rd_size_per_instr / burst_len`，`num_loop = rd_size_per_block / rd_size_per_instr`；这 5 个用例 `rd_size_per_instr = 0x8000`、`rd_size_per_block = 0x30000`，所以 **`num_loop = 6`**：每个 block 发 **6 条**读指令，每条 `num_burst = 32768 / burst_len`（bl00 64、b02 128、b03 256、bl01 128、bl04 512），再由 `repeats = loop = 10` 重复 10 轮。例：b02 ⇒ 6 条指令 × 128 burst = 768 burst × 256 B = 196608 B/block/轮。
- 【已验证】`instruction_offset` 是**单条指令的地址跨度**，恰好等于 `num_burst × stride`（b02 128×4096 = `0x80000`、bl00 64×4096 = `0x40000`、bl04 512×4096 = `0x200000`、b03 256×4096 = `0x100000`、bl01 128×256 = `0x8000`）。块内指令落点由 `stride_backward_en`（slot15=1）决定：
  - `stride_backward_loop = min(stride / stride_backward_unit, num_loop)`（本组 `stride_backward_unit = burst_len`），`stride_forward_loop = ceil(num_loop / stride_backward_loop)`；
  - 地址 = `块基址 + lb × burst_len + lf × instruction_offset + j × stride`。
  - 因此 bl00/b02/b03/bl04（`stride/burst` = 8/16/32/64 ≥ 6）⇒ `sb_loop = 6, fwd = 1`：6 条指令落在**同一个** `instruction_offset` 窗口内，偏移仅 `burst_len`；bl01（`stride == burst`）⇒ `sb_loop = 1, fwd = 6`：6 条指令按 `instruction_offset` 首尾相接。
  - 块间步进 = `stride_forward_loop × instruction_offset`（见上表「每 block 实际跨度」）。10 轮 `repeats` **完全重复同一地址**，不叠加任何 `instruction_offset` 跳转。
- 与 b00/b04/b01 对比：b00 `req512/stride4096/rd196608/loop10`，b04/b01 同形状，说明 b 族按目录名分段：b00–b05 只读 `req` 32–512 扫描、b06–b11 只写、b12–b17 只写 + `atomic1`、b18–b33 是不同 `rd`/`wr` 量级（如 b18 `rd524288/loop1`）。

### 1.4 o 族（`test_double_buffer_ndnz_v3_self`，ND↔NZ，只读，**带 warmup**）

- `o05`：`tile_size`（slot1）= 32768、`tile_offset`（slot2）= 256、`d_value`（slot3）= 256、`src_d`（slot4）= 512、`read_size_per_block`（slot5）= 786432、`write_size_per_block`（slot6）= 0、`repeats`（slot7）= 4、`block_per_group`（slot8）= 1、`k_cut_size`（slot10）= 1、`cut_type`（slot11）= 1。
- 每 block 读 786432 B = 24 个 `tile_size=32768` tile；每 tile 是 `n_value = 32768/256 = 128` 个 256 B burst、间隔 `src_d = 512`（跨度 65 536 B），`num_tiles × repeats = 96` 次指令、`3 145 728 B`/block；`wr=0`，只读。块偏移 `= block_idx × loop_row × n_value × src_d = block_idx × 786 432`，即 120 个 block 首尾相接铺满 94 371 840 B。声明 `size` = `0xb400000` = 188 743 680 B，是实际跨度的 2 倍。
- o 族的组织方式（`ls mbtest_o*` 已核对）：o00–o19 是只读、`rd=786432`、`srcd512`、`loop4`，**`d_value × tsize` 二维扫描**（d512/d256/d128/d64 × tsize 32768/49152/65536/98304/131072，5 个一档）；o05 是 **d256 档第一格**（`tsize=32768`）。o20–o28 是只写（`rd0/wr786432`），o29 起换成其它 `srcd`。
- `test_double_buffer_ndnz_v3_self.bin` 在 o 族等 90 个目录中共用同一 md5。

### 1.5 m 族与 ll 族（`test_double_buffer_nz_v2_self`，只读，`cut_type` 切分）

| ID | d_value | req_stride(slot2) | tsize(rd_tile) | wr_tile | rd / block | wr / block | loop | src_d(slot10) | cut_type(slot11) | 每 block 实际跨度 | 声明/block | warmup |
|----|---------|-------------------|----------------|---------|------------|------------|------|---------------|------------------|-------------------|------------|--------|
| `m11` | 128 | 128 | 131072 | 8192 | 262144 | 0 | 8 | 512 | 1 | 524288 | 262144 | Y |
| `ll17` | 128 | 512 | 131072 | 131072 | 1835008 | 0 | 1 | 262144 | 1 | ≈256 MB | 7340032 | N |

- `ll17`：`src_d = 262144`、`cut_type = 1`（横向切）、`rd = 1835008`、每 tile 131072 B（128 KB）、`loop = 1`、无 warmup；`wr = 0` 只读。每条指令 = `n_value = 1024` 个 128 B burst、间隔 262 144 B，单条指令跨度 256 MB；14 条指令之间只差 128 B。块偏移 `= block_idx × 14 × 128 = block_idx × 1792`，**120 个 block 的访问区间高度重叠**（全部落在同一 256 MB 窗口内，互相错开 ≤213 248 B），是本包 L2 复用潜力最高、单 block 跨度最大的用例。声明 `size` 7 340 032 B/block 只是该跨度的 1/36。
- `m11`：`src_d = 512`、`cut_type = 1`、`rd = 262144`、`wr = 0`、`loop = 8`、带 warmup。`num_tiles = 262144/131072 = 2`，`loop_col = 512/128 = 4`，`last_inner_loop = 2`，实际每条 repeat 只发 2 条指令（128 B 间隔），每条 1024 个 128 B burst、间隔 512 B → 单 block 跨度 524 288 B；8 轮重复同一地址。同族 m10/m11/m12/m13/m14 的 `req/srcd/rd/loop/cuttype` 完全一致，只有 `tsize` 不同（`65536 / 131072 / 16384 / 32768 / 65536`），且 `req` 成对：m10/m11 为 128、m12/m13/m14 为 64——即 **m 族 = `tsize` 档位扫描**（m11 是 128 B 请求下、`rd/block = 262144` 的 256 KB 档）。
- 二者 bin 相同（`88b252cf…`），差别全在参数：`rd` 7 倍、`src_d` 512 倍、`loop` 8 倍、warmup 有/无；`m11`/`ll17` 的块偏移都由 `cut_type=1` 的 `(num_prev_rows, num_prev_cols)` 公式给出（§0.10.5）。
- 官方分类：`ll17` 在 `copy_case.sh` 的 HBM 列表、`m11` 在 L2C 列表；但两者在本包落在 `L2C_microbench/` 和根目录（`HBM_microbench/` 只有 a/f/l），**实际拷入工程的路径以 `microbench_all/mbtest_ll17_*` 为准**。

### 1.6 d 族与 e 族（`test_aic_access_v310_self`，**只写**，`rd=0`）

| ID | req | stride | wr / block | loop | instr_offset | 每 block burst 数 | 每 block 实际跨度 | 声明/block | 输出地址 | warmup |
|----|-----|--------|------------|------|--------------|-------------------|-------------------|------------|----------|:------:|
| `d07` | 256 | 256 | 1572864 | 1 | `0x2000` | 6144 | 1572864 | 1572864 | `0x90c0000000` | N |
| `d08` | 256 | 4096 | 1572864 | 1 | `0x20000` | 6144 | 1572864 | 25165824 | `0x90c0000000` | N |
| `e06` | 256 | 4096 | 1048576 | 1 | `0x20000` | 4096 | 16777216 | 16777216 | `0x90c0000000` | Y |
| `e07` | 128 | 4096 | 524288 | 1 | `0x40000` | 4096 | 16777216 | 16777216 | `0x90c0000000` | Y |

- `d07` 与 `d08` 只差 `stride`（256 vs 4096），用于对比 **写步长** 对 L2 写分配 / 合并的影响。两者的写载荷相同（1 572 864 B/block），但指令嵌套不同：d07 `stride/burst = 1` ⇒ `sb_loop = 1, fwd = 192`，192 条指令按 8 192 B 首尾相接；d08 `stride/burst = 16` ⇒ `sb_loop = 16, fwd = 12`，192 条指令在 1 572 864 B 窗口内按 `lb × 256 + lf × 131 072` 铺开。声明 `size` 分别为 `0xb400000`（180 MB，= 实际）与 `0xb4000000`（2.75 GB，实际跨度的 16 倍）。
- `e06`/`e07` 每 block 写 1 048 576 / 524 288 B；`sb_en = 0`（slot15 = 0）⇒ `fwd = num_loop`（128 / 64），指令按 `instruction_offset` 前进，块跨度 16 777 216 B，写入密度分别为 1/16、1/32。`size` 都是 `0x78000000`（120 × 16 777 216），与块跨度一致。
- e06、e07 的 warmup 与其他族不同：`wr_size_per_block` ×2（2 097 152 / 1 048 576）、`block_offset_en`（slot13）0→1（`block_per_group=1` 时该位**不生效**）、`stride_backward_en`（slot15）**保持 0**、输出改到 `0x91b0000000`、`size` 缩为 `0xf000000`/`0x7800000`，且 `[BIN]` 改用 `test_aic_access_v310_warmup.bin` @ `0x9048000000`（与 self 的 `test_aic_access_v310_self.bin` @ `0x9040000000` 不重叠）。【已验证】该 `_warmup.bin` 与 `_self.bin` 的 md5 相同（`893e0318…`），**代码相同、只是载入地址不同**。warmup 的 **写区间整体搬到 `0x91b0000000` 起**，与 self 的 `0x90c0000000` 起不重叠，因此它并不预热 self 的地址集；warmup 每 block 跨度 33 554 432 B（120 block 合计 4 GB），与其声明 `size` 相差 16 倍（e06）/ 32 倍（e07）（见 §3 第 12 条）。
- 注意：d07/d08/e06/e07 的 `output_para_array` 地址都等于 `0x90c0000000`（与 `input` 基址相同），即 **写回输入区本身（in-place 写）**；而 `input_para_array` 里其它 slot 只承载标量。外部实现要按“输出基址 = 输入基址”处理，不能假设输出是独立缓冲区。
- d07/d08 是本包里 d 族的**只写**用例（`wr>0, rd=0`）；同族 d00/d01/d02 等则是**只读**（`rd>0, wr=0`），例如 d00 `req512/stride4096/rd1835008/wr0/loop1`。因此 d 族不能笼统描述成“只读”或“只写”，需按用例号区分。


---

## 2. 逐用例描述

> 每个用例给出目录、内核、SQ、参数块、数据区、输入/输出地址、参数槽表、warmup 与内核行为。
> 各内核签名对应的完整参数列表见 [附录 A](#附录-a内核参数表)；SRAM 位置约定见 [附录 B](#附录-bsram-分区)。
> 参数槽的 `addr` 是标量时按 hex 直接读；与内核入参的对应关系由 `*.cce` 函数签名推得，凡不唯一/不可判定处写“待确认”，已汇总到 §3。

### 2.1 `af01`

- **目录**：`mbtest_af01_nz_req256_stride512_tsize64512_rd903168_wr903168_loop1_atomic0`
- **内核**：`test_double_buffer_nz_self.bin` @ `0x9040000000`，19 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_self`(id=0)
- **`title` / `hbm_para_addr`**：`af01_self` / `0x9080000000`
- **参数块**：19 项（`para_offset` 0–18），共 152 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0xceb8000` = 216760320 B = 120 block × 1806336 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90d9d70000`（`para_offset=18`, `para_type=0`）

**定位**：NZ 读-改-写（1:1）baseline：最常见的 L2 冷 miss / clean-evict 基线，`AF01_L2_REPORT.md` 有完整实测。

**激励**（生成器 A，§0.10.3）：

- 请求式：读 `0x90c0000000 + 1806336·b + 129024·t + 512·j`，写 `0x90d9d70000 + 1806336·b + 129024·t + 512·j`（`t`=0–13、`j`=0–251），`len=256`。
- 每 block 每轮：3528 读 + 3528 写（各 903 168 B），读/写按 tile 交替（读 252 burst → 1 次 mad → 写 252 burst）。
- repeats=1；3528 个读地址两两不同，块内无地址复用。
- 全任务：423 360 读 + 423 360 写；108 380 160 B 读 + 108 380 160 B 写（与 `AF01_L2_REPORT.md` 的 HBM 读 423 360×256 B 一致）。
- warmup：无。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x100` | req |
| 2 | `0x200` | stride |
| 3 | `0xfc00` | rd_tile_size |
| 4 | `0xfc00` | wr_tile_size |
| 5 | `0xdc800` | rd / block |
| 6 | `0xdc800` | wr / block |
| 7 | `0x1` | repeats（目录名 `loop`） |
| 8 | `0x1` | block_offset |
| 9 | `0x0` | atomic |
| 10 | `0x200` | `src_d`（已废弃，内核仅注释声明、不使用；值 = slot2 `stride`） |
| 11 | `0x1` | cur_type（已废弃，填 1） |
| 12 | `0x78` | `num_block`（= `block_dim` = 120） |
| 13 | `0x1` | `block_per_group` |
| 14 | `0x8` | `compute_division`（`mad` 次数 = 8/8 = 1） |
| 15 | `0x1` | pre_allocate |
| 16 | `0x0` | rd_l2_cache_hint |
| 17 | `0x0` | wr_l2_cache_hint |
| 18 | `0x90d9d70000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：无（仅 `mb_test_self`，id=0）。

**内核行为**：NZ 输入；`L1_A_BUF0/BUF1` 双缓冲、`L0A/L0B/L0C` ping-pong；每 tile 一次 `copy_gm_to_cbuf_align_v2` 读 + 8 次 `mad`（`8/compute_division`）+ 一次 `copy_matrix_cc_to_gm` 写。

### 2.2 `af02`

- **目录**：`mbtest_af02_nz_req128_stride512_tsize31744_rd888832_wr888832_loop1_atomic0`
- **内核**：`test_double_buffer_nz_self.bin` @ `0x9040000000`，19 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_self`(id=0)
- **`title` / `hbm_para_addr`**：`af02_self` / `0x9080000000`
- **参数块**：19 项（`para_offset` 0–18），共 152 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0x196e0000` = 426639360 B = 120 block × 3555328 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90d96e0000`（`para_offset=18`, `para_type=0`）

**定位**：af01 的 **req 减半**（256→128）变体，tsize 同步减半；数据区 ×2。

**激励**（生成器 A，§0.10.3）：

- 请求式：读 `0x90c0000000 + 3555328·b + 126976·t + 512·j`，写 `0x90d96e0000 + 3555328·b + 126976·t + 512·j`（`t`=0–27、`j`=0–247），`len=128`。
- 每 block 每轮：6944 读 + 6944 写（各 888 832 B），tile 级读写交替（每 tile 248 burst）。
- repeats=1；块内无地址复用（每 512 B 里只用到前 128 B）。
- 全任务：833 280 读 + 833 280 写；106 659 840 B 读 + 106 659 840 B 写。
- warmup：无。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x80` | req |
| 2 | `0x200` | stride |
| 3 | `0x7c00` | rd_tile_size |
| 4 | `0x7c00` | wr_tile_size |
| 5 | `0xd9000` | rd / block |
| 6 | `0xd9000` | wr / block |
| 7 | `0x1` | repeats（目录名 `loop`） |
| 8 | `0x1` | block_offset |
| 9 | `0x0` | atomic |
| 10 | `0x200` | `src_d`（已废弃，内核仅注释声明、不使用；值 = slot2 `stride`） |
| 11 | `0x1` | cur_type（已废弃，填 1） |
| 12 | `0x78` | `num_block`（= `block_dim` = 120） |
| 13 | `0x1` | `block_per_group` |
| 14 | `0x8` | `compute_division`（`mad` 次数 = 8/8 = 1） |
| 15 | `0x1` | pre_allocate |
| 16 | `0x0` | rd_l2_cache_hint |
| 17 | `0x0` | wr_l2_cache_hint |
| 18 | `0x90d96e0000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：无（仅 `mb_test_self`，id=0）。

**内核行为**：NZ 输入；`L1_A_BUF0/BUF1` 双缓冲、`L0A/L0B/L0C` ping-pong；每 tile 一次 `copy_gm_to_cbuf_align_v2` 读 + 8 次 `mad`（`8/compute_division`）+ 一次 `copy_matrix_cc_to_gm` 写。

### 2.3 `af03`

- **目录**：`mbtest_af03_nz_req64_stride512_tsize31744_rd888832_wr888832_loop1_atomic0`
- **内核**：`test_double_buffer_nz_self.bin` @ `0x9040000000`，19 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_self`(id=0)
- **`title` / `hbm_para_addr`**：`af03_self` / `0x9080000000`
- **参数块**：19 项（`para_offset` 0–18），共 152 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0x32dc0000` = 853278720 B = 120 block × 7110656 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90d96e0000`（`para_offset=18`, `para_type=0`）

**定位**：af01 的 **req 再减半**（→64）变体，tsize 与 af02 相同；数据区再 ×2。

**激励**（生成器 A，§0.10.3）：

- 请求式：读 `0x90c0000000 + 7110656·b + 253952·t + 512·j`，写 `0x90d96e0000 + 7110656·b + 253952·t + 512·j`（`t`=0–27、`j`=0–495），`len=64`。
- 每 block 每轮：13 888 读 + 13 888 写（各 888 832 B），tile 级读写交替（每 tile 496 burst）。
- repeats=1；块内无地址复用（每 512 B 里只用到前 64 B）。
- 全任务：1 666 560 读 + 1 666 560 写；106 659 840 B 读 + 106 659 840 B 写。
- warmup：无。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x40` | req |
| 2 | `0x200` | stride |
| 3 | `0x7c00` | rd_tile_size |
| 4 | `0x7c00` | wr_tile_size |
| 5 | `0xd9000` | rd / block |
| 6 | `0xd9000` | wr / block |
| 7 | `0x1` | repeats（目录名 `loop`） |
| 8 | `0x1` | block_offset |
| 9 | `0x0` | atomic |
| 10 | `0x200` | `src_d`（已废弃，内核仅注释声明、不使用；值 = slot2 `stride`） |
| 11 | `0x1` | cur_type（已废弃，填 1） |
| 12 | `0x78` | `num_block`（= `block_dim` = 120） |
| 13 | `0x1` | `block_per_group` |
| 14 | `0x8` | `compute_division`（`mad` 次数 = 8/8 = 1） |
| 15 | `0x1` | pre_allocate |
| 16 | `0x0` | rd_l2_cache_hint |
| 17 | `0x0` | wr_l2_cache_hint |
| 18 | `0x90d96e0000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：无（仅 `mb_test_self`，id=0）。

**内核行为**：NZ 输入；`L1_A_BUF0/BUF1` 双缓冲、`L0A/L0B/L0C` ping-pong；每 tile 一次 `copy_gm_to_cbuf_align_v2` 读 + 8 次 `mad`（`8/compute_division`）+ 一次 `copy_matrix_cc_to_gm` 写。

### 2.4 `g01`

- **目录**：`mbtest_g01_nz_req256_stride512_tsize64512_rd516096_wr516096_loop4_atomic0`
- **内核**：`test_double_buffer_nz_self.bin` @ `0x9040000000`，19 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_warmup`(id=0), `mb_test_self`(id=1)
- **`title` / `hbm_para_addr`**：`g01_self` / `0x9080000000`
- **参数块**：19 项（`para_offset` 0–18），共 152 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0x7620000` = 123863040 B = 120 block × 1032192 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90cec40000`（`para_offset=18`, `para_type=0`）

**定位**：af01 形状的 **loop=4 + warmup** 版本，`rd` 降为 516096（每 block 8 tile），用来测 **warmup 之后的稳态 L2 行为**。

**激励**（生成器 A，§0.10.3）：

- 请求式：读 `0x90c0000000 + 1032192·b + 129024·t + 512·j`，写 `0x90cec40000 + 1032192·b + 129024·t + 512·j`（`t`=0–7、`j`=0–251），`len=256`。
- 每 block 每轮：2016 读 + 2016 写（各 516 096 B）。
- repeats=4，**4 轮地址完全相同**（3/4 的读有命中可能，实际取决于 L2 容量与交织）。
- 每 block 合计 8064 读 + 8064 写（各 2 064 384 B）；全任务 967 680 读 + 967 680 写；247 726 080 B 读 + 247 726 080 B 写。
- warmup：`g01_warmup` 形状相同、`repeats=1` → 每 block 2016 读 + 2016 写，全任务 241 920 + 241 920、61 931 520 B/方向；**地址集与 self 完全相同**，正好预热 self 的全部行。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x100` | req |
| 2 | `0x200` | stride |
| 3 | `0xfc00` | rd_tile_size |
| 4 | `0xfc00` | wr_tile_size |
| 5 | `0x7e000` | rd / block |
| 6 | `0x7e000` | wr / block |
| 7 | `0x4` | repeats（目录名 `loop`） |
| 8 | `0x1` | block_offset |
| 9 | `0x0` | atomic |
| 10 | `0x200` | `src_d`（已废弃，内核仅注释声明、不使用；值 = slot2 `stride`） |
| 11 | `0x1` | cur_type（已废弃，填 1） |
| 12 | `0x78` | `num_block`（= `block_dim` = 120） |
| 13 | `0x1` | `block_per_group` |
| 14 | `0x8` | `compute_division`（`mad` 次数 = 8/8 = 1） |
| 15 | `0x1` | pre_allocate |
| 16 | `0x0` | rd_l2_cache_hint |
| 17 | `0x0` | wr_l2_cache_hint |
| 18 | `0x90cec40000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：`g01_warmup`（SQ id=0，先于 self）

- 参数块 `hbm_para_addr = 0x9088000000`；bin `test_double_buffer_nz_self.bin` @ `0x9040000000`
- 与 self 的差异：slot 7 `0x4` → `0x1`
- 作用：正式统计前预热 L2；带宽、命中率统计只取 self 段（`parse_log.py`、`device.py` 的 warmup 处理）。

**内核行为**：NZ 输入；`L1_A_BUF0/BUF1` 双缓冲、`L0A/L0B/L0C` ping-pong；每 tile 一次 `copy_gm_to_cbuf_align_v2` 读 + 8 次 `mad`（`8/compute_division`）+ 一次 `copy_matrix_cc_to_gm` 写。

### 2.5 `g02`

- **目录**：`mbtest_g02_nz_req128_stride512_tsize31744_rd507904_wr507904_loop4_atomic0`
- **内核**：`test_double_buffer_nz_self.bin` @ `0x9040000000`，19 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_warmup`(id=0), `mb_test_self`(id=1)
- **`title` / `hbm_para_addr`**：`g02_self` / `0x9080000000`
- **参数块**：19 项（`para_offset` 0–18），共 152 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0xe880000` = 243793920 B = 120 block × 2031616 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90ce880000`（`para_offset=18`, `para_type=0`）

**定位**：af02 形状的 loop=4 + warmup 版本，`rd` 降为 507904（16 tile）。

**激励**（生成器 A，§0.10.3）：

- 请求式：读 `0x90c0000000 + 2031616·b + 126976·t + 512·j`，写 `0x90ce880000 + 2031616·b + 126976·t + 512·j`（`t`=0–15、`j`=0–247），`len=128`。
- 每 block 每轮：3968 读 + 3968 写（各 507 904 B）。
- repeats=4，4 轮地址完全相同。
- 每 block 合计 15 872 读 + 15 872 写（各 2 031 616 B）；全任务 1 904 640 读 + 1 904 640 写；243 793 920 B 读 + 243 793 920 B 写。
- warmup：`g02_warmup` 形状相同、`repeats=1` → 每 block 3968 读 + 3968 写，全任务 476 160 + 476 160、60 948 480 B/方向；地址集与 self 相同。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x80` | req |
| 2 | `0x200` | stride |
| 3 | `0x7c00` | rd_tile_size |
| 4 | `0x7c00` | wr_tile_size |
| 5 | `0x7c000` | rd / block |
| 6 | `0x7c000` | wr / block |
| 7 | `0x4` | repeats（目录名 `loop`） |
| 8 | `0x1` | block_offset |
| 9 | `0x0` | atomic |
| 10 | `0x200` | `src_d`（已废弃，内核仅注释声明、不使用；值 = slot2 `stride`） |
| 11 | `0x1` | cur_type（已废弃，填 1） |
| 12 | `0x78` | `num_block`（= `block_dim` = 120） |
| 13 | `0x1` | `block_per_group` |
| 14 | `0x8` | `compute_division`（`mad` 次数 = 8/8 = 1） |
| 15 | `0x1` | pre_allocate |
| 16 | `0x0` | rd_l2_cache_hint |
| 17 | `0x0` | wr_l2_cache_hint |
| 18 | `0x90ce880000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：`g02_warmup`（SQ id=0，先于 self）

- 参数块 `hbm_para_addr = 0x9088000000`；bin `test_double_buffer_nz_self.bin` @ `0x9040000000`
- 与 self 的差异：slot 7 `0x4` → `0x1`
- 作用：正式统计前预热 L2；带宽、命中率统计只取 self 段（`parse_log.py`、`device.py` 的 warmup 处理）。

**内核行为**：NZ 输入；`L1_A_BUF0/BUF1` 双缓冲、`L0A/L0B/L0C` ping-pong；每 tile 一次 `copy_gm_to_cbuf_align_v2` 读 + 8 次 `mad`（`8/compute_division`）+ 一次 `copy_matrix_cc_to_gm` 写。

### 2.6 `bl00`

- **目录**：`mbtest_bl00_req512_stride4096_rd196608_wr0_loop10_atomic0`
- **内核**：`test_aic_access_v310_self.bin` @ `0x9040000000`，24 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_warmup`(id=0), `mb_test_self`(id=1)
- **`title` / `hbm_para_addr`**：`bl00_self` / `0x9080000000`
- **参数块**：24 项（`para_offset` 0–23），共 192 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0xb400000` = 188743680 B = 120 block × 1572864 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90c1e00000`（`para_offset=23`, `para_type=0`）

**定位**：只读、`req512` 的 bl 对照组（`sim_start.sh` 对 `bl*` 走“开 L1.5 且 always hit”分支，见 §3 第 11 条）。

**激励**（生成器 B，§0.10.4）：

- 请求式：`ReadNoSnp`，`addr = 0x90c0000000 + 262144·b + 512·lb + 4096·j`（`lb`=0–5、`j`=0–63），`len=512`。
- 每 block 每轮：6 条指令 × 64 burst = 384 请求（196 608 B）；块内跨度 262 144 B，实际触及 196 608 B（每 4096 B 窗口的头 3072 B，密度 75%）。
- repeats=10，10 轮地址完全相同（9/10 的读有命中可能）。
- 每 block 合计 3840 请求（1 966 080 B）；全任务 460 800 请求、235 929 600 B。
- warmup：`bl00_warmup` 仅 `repeats=1` → 每 block 384 请求，全任务 46 080 请求、23 592 960 B；地址集与 self 相同。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x200` | req |
| 2 | `0x1000` | stride |
| 3 | `0x30000` | rd / block |
| 4 | `0x0` | wr / block |
| 5 | `0x8000` | rd_size_per_instr |
| 6 | `0x2000` | wr_size_per_instr |
| 7 | `0x40000` | instr_offset |
| 8 | `0xa` | repeats（目录名 `loop`） |
| 9 | `0x0` | atomic |
| 10 | `0x0` | barrier_all |
| 11 | `0x78` | block_dim |
| 12 | `0x1` | block_per_group |
| 13 | `0x0` | block_offset_en |
| 14 | `0x0` | group_offset |
| 15 | `0x1` | stride_backward_en |
| 16 | `0x200` | stride_backward_unit（= `burst_len`） |
| 17 | `0x0` | shift_block |
| 18 | `0x0` | loop1_stride |
| 19 | `0x0` | pre_allocate |
| 20 | `0x0` | rd_l2_cache_hint |
| 21 | `0x0` | wr_l2_cache_hint |
| 22 | `0x0` | half_shift |
| 23 | `0x90c1e00000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：`bl00_warmup`（SQ id=0，先于 self）

- 参数块 `hbm_para_addr = 0x9088000000`；bin `test_aic_access_v310_self.bin` @ `0x9040000000`
- 与 self 的差异：slot 8 `0xa` → `0x1`
- 作用：正式统计前预热 L2；带宽、命中率统计只取 self 段（`parse_log.py`、`device.py` 的 warmup 处理）。

**内核行为**：通用 GM 访问内核：`copy_gm_to_cbuf_align_v2` 读入 L1，`copy_matrix_cc_to_gm` 从 L0C 写出；可选 `loop1_stride`（指令级 multi-tile）、`stride_backward`、`block_per_group`/`group_offset`、`half_shift`（1：奇偶块远近交替；2：半核空跑）、`barrier_all`。

### 2.7 `bl01`

- **目录**：`mbtest_bl01_req256_stride256_rd196608_wr0_loop10_atomic0`
- **内核**：`test_aic_access_v310_self.bin` @ `0x9040000000`，24 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_warmup`(id=0), `mb_test_self`(id=1)
- **`title` / `hbm_para_addr`**：`bl01_self` / `0x9080000000`
- **参数块**：24 项（`para_offset` 0–23），共 192 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0x1680000` = 23592960 B = 120 block × 196608 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90c1680000`（`para_offset=23`, `para_type=0`）

**定位**：只读、`req256/stride256`（同 b01 形状）的 bl 对照组。

**激励**（生成器 B，§0.10.4）：

- 请求式：`ReadNoSnp`，`addr = 0x90c0000000 + 196608·b + 32768·lf + 256·j`（`lf`=0–5、`j`=0–127），`len=256`。
- 每 block 每轮：6 条指令 × 128 burst = 768 请求（196 608 B）；`stride == burst` ⇒ `sb_loop=1, fwd=6`，6 条指令首尾相接、整块 100% 覆盖。
- repeats=10，10 轮地址完全相同。
- 每 block 合计 7680 请求（1 966 080 B）；全任务 921 600 请求、235 929 600 B。
- warmup：仅 `repeats=1` → 每 block 768 请求，全任务 92 160 请求、23 592 960 B；地址集与 self 相同。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x100` | req |
| 2 | `0x100` | stride |
| 3 | `0x30000` | rd / block |
| 4 | `0x0` | wr / block |
| 5 | `0x8000` | rd_size_per_instr |
| 6 | `0x2000` | wr_size_per_instr |
| 7 | `0x8000` | instr_offset |
| 8 | `0xa` | repeats（目录名 `loop`） |
| 9 | `0x0` | atomic |
| 10 | `0x0` | barrier_all |
| 11 | `0x78` | block_dim |
| 12 | `0x1` | block_per_group |
| 13 | `0x0` | block_offset_en |
| 14 | `0x0` | group_offset |
| 15 | `0x1` | stride_backward_en |
| 16 | `0x100` | stride_backward_unit（= `burst_len`） |
| 17 | `0x0` | shift_block |
| 18 | `0x0` | loop1_stride |
| 19 | `0x0` | pre_allocate |
| 20 | `0x0` | rd_l2_cache_hint |
| 21 | `0x0` | wr_l2_cache_hint |
| 22 | `0x0` | half_shift |
| 23 | `0x90c1680000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：`bl01_warmup`（SQ id=0，先于 self）

- 参数块 `hbm_para_addr = 0x9088000000`；bin `test_aic_access_v310_self.bin` @ `0x9040000000`
- 与 self 的差异：slot 8 `0xa` → `0x1`
- 作用：正式统计前预热 L2；带宽、命中率统计只取 self 段（`parse_log.py`、`device.py` 的 warmup 处理）。

**内核行为**：通用 GM 访问内核：`copy_gm_to_cbuf_align_v2` 读入 L1，`copy_matrix_cc_to_gm` 从 L0C 写出；可选 `loop1_stride`（指令级 multi-tile）、`stride_backward`、`block_per_group`/`group_offset`、`half_shift`（1：奇偶块远近交替；2：半核空跑）、`barrier_all`。

### 2.8 `bl04`

- **目录**：`mbtest_bl04_req64_stride4096_rd196608_wr0_loop10_atomic0`
- **内核**：`test_aic_access_v310_self.bin` @ `0x9040000000`，24 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_warmup`(id=0), `mb_test_self`(id=1)
- **`title` / `hbm_para_addr`**：`bl04_self` / `0x9080000000`
- **参数块**：24 项（`para_offset` 0–23），共 192 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0x5a000000` = 1509949440 B = 120 block × 12582912 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90cf000000`（`para_offset=23`, `para_type=0`）

**定位**：只读、`req64` 的 bl 对照组（开 L1.5 且 always hit），**声明数据区 1.5 GB**，是本组地址跨度最大的一个。

**激励**（生成器 B，§0.10.4）：

- 请求式：`ReadNoSnp`，`addr = 0x90c0000000 + 2097152·b + 64·lb + 4096·j`（`lb`=0–5、`j`=0–511），`len=64`。
- 每 block 每轮：6 条指令 × 512 burst = 3072 请求（196 608 B）；块内跨度 2 097 152 B，实际触及 196 608 B（每 4096 B 窗口头 384 B，密度 9.4%）。
- repeats=10，10 轮地址完全相同。
- 每 block 合计 30 720 请求（1 966 080 B）；全任务 3 686 400 请求、235 929 600 B。
- warmup：仅 `repeats=1` → 每 block 3072 请求，全任务 368 640 请求、23 592 960 B；地址集与 self 相同。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x40` | req |
| 2 | `0x1000` | stride |
| 3 | `0x30000` | rd / block |
| 4 | `0x0` | wr / block |
| 5 | `0x8000` | rd_size_per_instr |
| 6 | `0x2000` | wr_size_per_instr |
| 7 | `0x200000` | instr_offset |
| 8 | `0xa` | repeats（目录名 `loop`） |
| 9 | `0x0` | atomic |
| 10 | `0x0` | barrier_all |
| 11 | `0x78` | block_dim |
| 12 | `0x1` | block_per_group |
| 13 | `0x0` | block_offset_en |
| 14 | `0x0` | group_offset |
| 15 | `0x1` | stride_backward_en |
| 16 | `0x40` | stride_backward_unit（= `burst_len`） |
| 17 | `0x0` | shift_block |
| 18 | `0x0` | loop1_stride |
| 19 | `0x0` | pre_allocate |
| 20 | `0x0` | rd_l2_cache_hint |
| 21 | `0x0` | wr_l2_cache_hint |
| 22 | `0x0` | half_shift |
| 23 | `0x90cf000000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：`bl04_warmup`（SQ id=0，先于 self）

- 参数块 `hbm_para_addr = 0x9088000000`；bin `test_aic_access_v310_self.bin` @ `0x9040000000`
- 与 self 的差异：slot 8 `0xa` → `0x1`
- 作用：正式统计前预热 L2；带宽、命中率统计只取 self 段（`parse_log.py`、`device.py` 的 warmup 处理）。

**内核行为**：通用 GM 访问内核：`copy_gm_to_cbuf_align_v2` 读入 L1，`copy_matrix_cc_to_gm` 从 L0C 写出；可选 `loop1_stride`（指令级 multi-tile）、`stride_backward`、`block_per_group`/`group_offset`、`half_shift`（1：奇偶块远近交替；2：半核空跑）、`barrier_all`。

### 2.9 `b02`

- **目录**：`mbtest_b02_req256_stride4096_rd196608_wr0_loop10_atomic0`
- **内核**：`test_aic_access_v310_self.bin` @ `0x9040000000`，24 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_warmup`(id=0), `mb_test_self`(id=1)
- **`title` / `hbm_para_addr`**：`b02_self` / `0x9080000000`
- **参数块**：24 项（`para_offset` 0–23），共 192 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0x16800000` = 377487360 B = 120 block × 3145728 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90c3c00000`（`para_offset=23`, `para_type=0`）

**定位**：只读、`req256/stride4096`，属于 b 族“按 req 扫只读”的第 3 档。

**激励**（生成器 B，§0.10.4）：

- 请求式：`ReadNoSnp`，`addr = 0x90c0000000 + 524288·b + 256·lb + 4096·j`（`lb`=0–5、`j`=0–127），`len=256`。
- 每 block 每轮：6 条指令 × 128 burst = 768 请求（196 608 B）；块内跨度 524 288 B，实际触及 196 608 B（每 4096 B 窗口头 1536 B，密度 37.5%）。
- repeats=10，10 轮地址完全相同。
- 每 block 合计 7680 请求（1 966 080 B）；全任务 921 600 请求、235 929 600 B。
- warmup：`b02_warmup` 仅 `repeats=1` → 每 block 768 请求，全任务 92 160 请求、23 592 960 B；地址集与 self 相同。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x100` | req |
| 2 | `0x1000` | stride |
| 3 | `0x30000` | rd / block |
| 4 | `0x0` | wr / block |
| 5 | `0x8000` | rd_size_per_instr |
| 6 | `0x2000` | wr_size_per_instr |
| 7 | `0x80000` | instr_offset |
| 8 | `0xa` | repeats（目录名 `loop`） |
| 9 | `0x0` | atomic |
| 10 | `0x0` | barrier_all |
| 11 | `0x78` | block_dim |
| 12 | `0x1` | block_per_group |
| 13 | `0x0` | block_offset_en |
| 14 | `0x0` | group_offset |
| 15 | `0x1` | stride_backward_en |
| 16 | `0x100` | stride_backward_unit（= `burst_len`） |
| 17 | `0x0` | shift_block |
| 18 | `0x0` | loop1_stride |
| 19 | `0x0` | pre_allocate |
| 20 | `0x0` | rd_l2_cache_hint |
| 21 | `0x0` | wr_l2_cache_hint |
| 22 | `0x0` | half_shift |
| 23 | `0x90c3c00000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：`b02_warmup`（SQ id=0，先于 self）

- 参数块 `hbm_para_addr = 0x9088000000`；bin `test_aic_access_v310_self.bin` @ `0x9040000000`
- 与 self 的差异：slot 8 `0xa` → `0x1`
- 作用：正式统计前预热 L2；带宽、命中率统计只取 self 段（`parse_log.py`、`device.py` 的 warmup 处理）。

**内核行为**：通用 GM 访问内核：`copy_gm_to_cbuf_align_v2` 读入 L1，`copy_matrix_cc_to_gm` 从 L0C 写出；可选 `loop1_stride`（指令级 multi-tile）、`stride_backward`、`block_per_group`/`group_offset`、`half_shift`（1：奇偶块远近交替；2：半核空跑）、`barrier_all`。

### 2.10 `b03`

- **目录**：`mbtest_b03_req128_stride4096_rd196608_wr0_loop10_atomic0`
- **内核**：`test_aic_access_v310_self.bin` @ `0x9040000000`，24 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_warmup`(id=0), `mb_test_self`(id=1)
- **`title` / `hbm_para_addr`**：`b03_self` / `0x9080000000`
- **参数块**：24 项（`para_offset` 0–23），共 192 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0x2d000000` = 754974720 B = 120 block × 6291456 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90c7800000`（`para_offset=23`, `para_type=0`）

**定位**：只读、`req128/stride4096`，b 族只读扫描第 4 档。

**激励**（生成器 B，§0.10.4）：

- 请求式：`ReadNoSnp`，`addr = 0x90c0000000 + 1048576·b + 128·lb + 4096·j`（`lb`=0–5、`j`=0–255），`len=128`。
- 每 block 每轮：6 条指令 × 256 burst = 1536 请求（196 608 B）；块内跨度 1 048 576 B，实际触及 196 608 B（每 4096 B 窗口头 768 B，密度 18.75%）。
- repeats=10，10 轮地址完全相同。
- 每 block 合计 15 360 请求（1 966 080 B）；全任务 1 843 200 请求、235 929 600 B。
- warmup：`b03_warmup` 仅 `repeats=1` → 每 block 1536 请求，全任务 184 320 请求、23 592 960 B；地址集与 self 相同。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x80` | req |
| 2 | `0x1000` | stride |
| 3 | `0x30000` | rd / block |
| 4 | `0x0` | wr / block |
| 5 | `0x8000` | rd_size_per_instr |
| 6 | `0x2000` | wr_size_per_instr |
| 7 | `0x100000` | instr_offset |
| 8 | `0xa` | repeats（目录名 `loop`） |
| 9 | `0x0` | atomic |
| 10 | `0x0` | barrier_all |
| 11 | `0x78` | block_dim |
| 12 | `0x1` | block_per_group |
| 13 | `0x0` | block_offset_en |
| 14 | `0x0` | group_offset |
| 15 | `0x1` | stride_backward_en |
| 16 | `0x80` | stride_backward_unit（= `burst_len`） |
| 17 | `0x0` | shift_block |
| 18 | `0x0` | loop1_stride |
| 19 | `0x0` | pre_allocate |
| 20 | `0x0` | rd_l2_cache_hint |
| 21 | `0x0` | wr_l2_cache_hint |
| 22 | `0x0` | half_shift |
| 23 | `0x90c7800000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：`b03_warmup`（SQ id=0，先于 self）

- 参数块 `hbm_para_addr = 0x9088000000`；bin `test_aic_access_v310_self.bin` @ `0x9040000000`
- 与 self 的差异：slot 8 `0xa` → `0x1`
- 作用：正式统计前预热 L2；带宽、命中率统计只取 self 段（`parse_log.py`、`device.py` 的 warmup 处理）。

**内核行为**：通用 GM 访问内核：`copy_gm_to_cbuf_align_v2` 读入 L1，`copy_matrix_cc_to_gm` 从 L0C 写出；可选 `loop1_stride`（指令级 multi-tile）、`stride_backward`、`block_per_group`/`group_offset`、`half_shift`（1：奇偶块远近交替；2：半核空跑）、`barrier_all`。

### 2.11 `o05`

- **目录**：`mbtest_o05_nd_tsize32768_rd786432_wr0_d256_srcd512_loop4_atomic0`
- **内核**：`test_double_buffer_ndnz_v3_self.bin` @ `0x9040000000`，16 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_warmup`(id=0), `mb_test_self`(id=1)
- **`title` / `hbm_para_addr`**：`o05_self` / `0x9080000000`
- **参数块**：16 项（`para_offset` 0–15），共 128 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0xb400000` = 188743680 B = 120 block × 1572864 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90c5a00000`（`para_offset=15`, `para_type=0`）

**定位**：ND→NZ→ND 内核、只读，`tile_size=32768`、`d_value=256`、`src_d=512`，属于 o 族 `d_value × tsize` 二维扫描中 d256 档的第一格（`tsize=32768`）。

**激励**（生成器 D，§0.10.6）：

- 请求式：`ReadNoSnp`，`addr = 0x90c0000000 + 786432·b + 65536·o + 256·i + 512·j`（`o`=0–11、`i`=0–1、`j`=0–127），`len=256`。
- 每 block 每轮：24 条指令 × 128 burst = 3072 请求（786 432 B）；两条内层指令覆盖每 512 B 行的前后半，整块 100% 覆盖、无重叠。
- repeats=4，4 轮地址完全相同。
- 每 block 合计 12 288 请求（3 145 728 B）；全任务 1 474 560 请求、377 487 360 B。
- warmup：`o05_warmup` 仅 `repeats=1` → 每 block 3072 请求，全任务 368 640 请求、94 371 840 B；地址集与 self 相同（warmup bin 文件名虽为 `test_aic_access_v310_warmup.bin`，内容 md5 与 ndnz 内核相同）。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x8000` | tile_size |
| 2 | `0x100` | tile_offset |
| 3 | `0x100` | d_value |
| 4 | `0x200` | src_d |
| 5 | `0xc0000` | rd / block |
| 6 | `0x0` | wr / block (=0) |
| 7 | `0x4` | repeats（目录名 `loop`） |
| 8 | `0x1` | block_per_group |
| 9 | `0x0` | atomic |
| 10 | `0x1` | k_cut_size |
| 11 | `0x1` | cut_type |
| 12 | `0x1` | pre_allocate |
| 13 | `0x0` | rd_l2_cache_hint |
| 14 | `0x0` | wr_l2_cache_hint |
| 15 | `0x90c5a00000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：`o05_warmup`（SQ id=0，先于 self）

- 参数块 `hbm_para_addr = 0x9088000000`；`[BIN]` 指向 `test_double_buffer_ndnz_v3_self.bin` @ `0x9040000000`（文件名为 `test_aic_access_v310_warmup.bin`，与 self 同代码同地址，见 §0.5、§3 第 2 条）
- 与 self 的差异：slot 7 `0x4` → `0x1`
- 作用：正式统计前预热 L2；带宽、命中率统计只取 self 段（`parse_log.py`、`device.py` 的 warmup 处理）。

**内核行为**：ND→NZ→ND 往返：`copy_gm_to_cbuf_multi_nd2nz` 读入 / 重排，`copy_matrix_cc_to_gm` 以 `nz2nd` 写回；按 `d_value/src_d/cut_type` 做行/列切分。

### 2.12 `m11`

- **目录**：`mbtest_m11_nz_req128_srcd512_tsize131072_rd262144_wr0_cuttype1_loop8_atomic0`
- **内核**：`test_double_buffer_nz_v2_self.bin` @ `0x9040000000`，19 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_warmup`(id=0), `mb_test_self`(id=1)
- **`title` / `hbm_para_addr`**：`m11_self` / `0x9080000000`
- **参数块**：19 项（`para_offset` 0–18），共 152 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0x1e00000` = 31457280 B = 120 block × 262144 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90c7800000`（`para_offset=18`, `para_type=0`）

**定位**：v2 内核（横向 `cut_type=1` 跨 block 切矩阵）、只读，`tsize=131072`、`src_d=512`、`loop=8`、带 warmup。

**激励**（生成器 C，§0.10.5）：

- 块偏移：`blk_off = ⌊b/2⌋·524288 + (b mod 2)·256`（b=0,1 → 0, 256；b=2,3 → 524 288, 524 544）。
- 请求式：`ReadNoSnp`，`addr = 0x90c0000000 + blk_off + 128·i + 512·j`（`i`=0–1、`j`=0–1023），`len=128`。
- 每 block 每轮：2 条指令 × 1024 burst = 2048 请求（262 144 B）；块内窗口 524 288 B，实际触及 262 144 B（每 512 B 行读前 256 B，密度 50%）。
- repeats=8，8 轮地址完全相同（7/8 的读有命中可能）。
- 每 block 合计 16 384 请求（2 097 152 B）；全任务 1 966 080 请求、251 658 240 B。
- warmup：`m11_warmup` 仅 `repeats=1` → 每 block 2048 请求，全任务 245 760 请求、31 457 280 B；地址集与 self 相同。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x80` | d_value（=128） |
| 2 | `0x80` | req_stride（deprecated，内核不使用） |
| 3 | `0x20000` | rd_tile_size（目录名里的 `tsize`，=131072） |
| 4 | `0x2000` | wr_tile_size（=8192，`wr=0` 时未用） |
| 5 | `0x40000` | read_size_per_block（=262144） |
| 6 | `0x0` | write_size_per_block（=0，deprecated） |
| 7 | `0x8` | repeats（=8） |
| 8 | `0x1` | deprecated_block_offset（实测 `0x1`，内核不使用） |
| 9 | `0x0` | atomic_type（deprecated） |
| 10 | `0x200` | src_d（=512） |
| 11 | `0x1` | cut_type（=1 横向切分） |
| 12 | `0x78` | num_blocks（=120） |
| 13 | `0x1` | block_per_group |
| 14 | `0x8` | compute_division |
| 15 | `0x1` | pre_allocate |
| 16 | `0x0` | rd_l2_cache_hint |
| 17 | `0x0` | wr_l2_cache_hint |
| 18 | `0x90c7800000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：`m11_warmup`（SQ id=0，先于 self）

- 参数块 `hbm_para_addr = 0x9088000000`；bin `test_double_buffer_nz_v2_self.bin` @ `0x9040000000`
- 与 self 的差异：slot 7 `0x8` → `0x1`
- 作用：正式统计前预热 L2；带宽、命中率统计只取 self 段（`parse_log.py`、`device.py` 的 warmup 处理）。

**内核行为**：NZ + 跨 block 切分：`cut_type=0` 纵向、`cut_type=1` 横向，块间按 `outer/inner offset` 拼矩阵；`src_d` 决定块内切列数，`wr=0` 时只读、不改写输出区。

### 2.13 `ll17`

- **目录**：`mbtest_ll17_nz_req128_srcd262144_tsize131072_rd1835008_wr0_cuttype1_loop1_atomic0`
- **内核**：`test_double_buffer_nz_v2_self.bin` @ `0x9040000000`，19 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_self`(id=0)
- **`title` / `hbm_para_addr`**：`ll17_self` / `0x9080000000`
- **参数块**：19 项（`para_offset` 0–18），共 152 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0x34800000` = 880803840 B = 120 block × 7340032 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90f4800000`（`para_offset=18`, `para_type=0`）

**定位**：v2 内核、只读、**无 warmup**，`src_d=262144`（大行距）、`tsize=131072`、`loop=1`，属于 ll 族（本包 ll00–ll56 共 57 个，按 `tsize`/`srcd` 扫描）。

**激励**（生成器 C，§0.10.5）：

- 块偏移：`blk_off = 1792·b`（120 个 block 只错开 ≤213 248 B）。
- 请求式：`ReadNoSnp`，`addr = 0x90c0000000 + 1792·b + 128·i + 262144·j`（`i`=0–13、`j`=0–1023），`len=128`。
- 每 block：14 条指令 × 1024 burst = 14 336 请求（1 835 008 B），单 block 地址跨度 ≈256 MB；块间高度重叠，全任务去重后只有 ≈256 MB 区域。
- repeats=1；无轮内复用，但跨 block 复用潜力极大（同一 256 MB 窗口被 120 个 block 反复读）。
- 全任务：1 720 320 请求、220 200 960 B。
- warmup：无。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x80` | d_value（=128） |
| 2 | `0x200` | req_stride（deprecated，内核不使用） |
| 3 | `0x20000` | rd_tile_size（目录名里的 `tsize`，=131072） |
| 4 | `0x20000` | wr_tile_size（=131072，`wr=0` 时未用） |
| 5 | `0x1c0000` | read_size_per_block（=1835008） |
| 6 | `0x0` | write_size_per_block（=0，deprecated） |
| 7 | `0x1` | repeats（=1） |
| 8 | `0x1` | deprecated_block_offset（实测 `0x1`，内核不使用） |
| 9 | `0x0` | atomic_type（deprecated） |
| 10 | `0x40000` | src_d（=262144） |
| 11 | `0x1` | cut_type（=1 横向切分） |
| 12 | `0x78` | num_blocks（=120） |
| 13 | `0x1` | block_per_group |
| 14 | `0x8` | compute_division |
| 15 | `0x1` | pre_allocate |
| 16 | `0x0` | rd_l2_cache_hint |
| 17 | `0x0` | wr_l2_cache_hint |
| 18 | `0x90f4800000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：无（仅 `mb_test_self`，id=0）。

**内核行为**：NZ + 跨 block 切分：`cut_type=0` 纵向、`cut_type=1` 横向，块间按 `outer/inner offset` 拼矩阵；`src_d` 决定块内切列数，`wr=0` 时只读、不改写输出区。

### 2.14 `d07`

- **目录**：`mbtest_d07_req256_stride256_rd0_wr1572864_loop1_atomic0`
- **内核**：`test_aic_access_v310_self.bin` @ `0x9040000000`，24 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_self`(id=0)
- **`title` / `hbm_para_addr`**：`d07_self` / `0x9080000000`
- **参数块**：24 项（`para_offset` 0–23），共 192 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0xb400000` = 188743680 B = 120 block × 1572864 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90c0000000`（`para_offset=23`, `para_type=0`）

**定位**：**只写**、`stride=256`（小块、密集写），输出与输入同址（in-place），无 warmup。

**激励**（生成器 B，§0.10.4）：

- 请求式：`WriteNoSnp`，`addr = 0x90c0000000 + 1572864·b + 8192·lf + 256·j`（`lf`=0–191、`j`=0–31），`len=256`。
- 每 block：192 条指令 × 32 burst = 6144 写（1 572 864 B）；`stride == burst` ⇒ 整块 1 572 864 B 被连续写满。
- repeats=1；写区间 = 输入区间（in-place）。
- 全任务：737 280 写、188 743 680 B。
- warmup：无。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x100` | req |
| 2 | `0x100` | stride |
| 3 | `0x0` | rd / block |
| 4 | `0x180000` | wr / block |
| 5 | `0x8000` | rd_size_per_instr |
| 6 | `0x2000` | wr_size_per_instr |
| 7 | `0x2000` | instr_offset |
| 8 | `0x1` | repeats（目录名 `loop`） |
| 9 | `0x0` | atomic |
| 10 | `0x0` | barrier_all |
| 11 | `0x78` | block_dim |
| 12 | `0x1` | block_per_group |
| 13 | `0x0` | block_offset_en |
| 14 | `0x0` | group_offset |
| 15 | `0x1` | stride_backward_en |
| 16 | `0x100` | stride_backward_unit（= `burst_len`） |
| 17 | `0x0` | shift_block |
| 18 | `0x0` | loop1_stride |
| 19 | `0x0` | pre_allocate |
| 20 | `0x0` | rd_l2_cache_hint |
| 21 | `0x0` | wr_l2_cache_hint |
| 22 | `0x0` | half_shift |
| 23 | `0x90c0000000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：无（仅 `mb_test_self`，id=0）。

**内核行为**：通用 GM 访问内核：`copy_gm_to_cbuf_align_v2` 读入 L1，`copy_matrix_cc_to_gm` 从 L0C 写出；可选 `loop1_stride`（指令级 multi-tile）、`stride_backward`、`block_per_group`/`group_offset`、`half_shift`（1：奇偶块远近交替；2：半核空跑）、`barrier_all`。

### 2.15 `d08`

- **目录**：`mbtest_d08_req256_stride4096_rd0_wr1572864_loop1_atomic0`
- **内核**：`test_aic_access_v310_self.bin` @ `0x9040000000`，24 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_self`(id=0)
- **`title` / `hbm_para_addr`**：`d08_self` / `0x9080000000`
- **参数块**：24 项（`para_offset` 0–23），共 192 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0xb4000000` = 3019898880 B = 120 block × 25165824 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90c0000000`（`para_offset=23`, `para_type=0`）

**定位**：**只写**、`stride=4096`（跨行写），与 d07 对照；输出同址，无 warmup，声明数据区 2.75 GB。

**激励**（生成器 B，§0.10.4）：

- 请求式：`WriteNoSnp`，`addr = 0x90c0000000 + 1572864·b + 256·lb + 131072·lf + 4096·j`（`lb`=0–15、`lf`=0–11、`j`=0–31），`len=256`。
- 每 block：192 条指令 × 32 burst = 6144 写（1 572 864 B）；块内跨度 1 572 864 B（与 d07 相同），但按 `sb_loop=16, fwd=12` 铺开，16 个 `lb` 合起来把每个 4 KB 窗口写满。
- repeats=1；写区间 = 输入区间（in-place）。
- 全任务：737 280 写、188 743 680 B。
- warmup：无。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x100` | req |
| 2 | `0x1000` | stride |
| 3 | `0x0` | rd / block |
| 4 | `0x180000` | wr / block |
| 5 | `0x8000` | rd_size_per_instr |
| 6 | `0x2000` | wr_size_per_instr |
| 7 | `0x20000` | instr_offset |
| 8 | `0x1` | repeats（目录名 `loop`） |
| 9 | `0x0` | atomic |
| 10 | `0x0` | barrier_all |
| 11 | `0x78` | block_dim |
| 12 | `0x1` | block_per_group |
| 13 | `0x0` | block_offset_en |
| 14 | `0x0` | group_offset |
| 15 | `0x1` | stride_backward_en |
| 16 | `0x100` | stride_backward_unit（= `burst_len`） |
| 17 | `0x0` | shift_block |
| 18 | `0x0` | loop1_stride |
| 19 | `0x0` | pre_allocate |
| 20 | `0x0` | rd_l2_cache_hint |
| 21 | `0x0` | wr_l2_cache_hint |
| 22 | `0x0` | half_shift |
| 23 | `0x90c0000000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：无（仅 `mb_test_self`，id=0）。

**内核行为**：通用 GM 访问内核：`copy_gm_to_cbuf_align_v2` 读入 L1，`copy_matrix_cc_to_gm` 从 L0C 写出；可选 `loop1_stride`（指令级 multi-tile）、`stride_backward`、`block_per_group`/`group_offset`、`half_shift`（1：奇偶块远近交替；2：半核空跑）、`barrier_all`。

### 2.16 `e06`

- **目录**：`mbtest_e06_req256_stride4096_rd0_wr1048576_loop1_atomic0`
- **内核**：`test_aic_access_v310_self.bin` @ `0x9040000000`，24 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_warmup`(id=0), `mb_test_self`(id=1)
- **`title` / `hbm_para_addr`**：`e06_self` / `0x9080000000`
- **参数块**：24 项（`para_offset` 0–23），共 192 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0x78000000` = 2013265920 B = 120 block × 16777216 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90c0000000`（`para_offset=23`, `para_type=0`）

**定位**：**只写**、`req256`、每轮 1 MB/block，带 **缩小版 warmup**（同一内核载入到 `0x9048000000`，参数单独一套）。

**激励**（生成器 B，§0.10.4）：

- 请求式：`WriteNoSnp`，`addr = 0x90c0000000 + 16777216·b + 131072·lf + 4096·j`（`lf`=0–127、`j`=0–31），`len=256`。
- 每 block：128 条指令 × 32 burst = 4096 写（1 048 576 B）；块内跨度 16 777 216 B，写入密度 1/16。
- repeats=1；写区间 = 输入区间（in-place）。
- 全任务：491 520 写、125 829 120 B。
- warmup：`e06_warmup` 的 `wr` 加倍为 2 097 152 B/block → 8192 写/block、全任务 983 040 写 / 251 658 240 B；写基址改到 `0x91b0000000`，块跨度 33 554 432 B（120 block 合计 4 GB），与 self 的写区间**不重叠**，因此不预热 self 的地址集。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x100` | req |
| 2 | `0x1000` | stride |
| 3 | `0x0` | rd / block |
| 4 | `0x100000` | wr / block |
| 5 | `0x8000` | rd_size_per_instr |
| 6 | `0x2000` | wr_size_per_instr |
| 7 | `0x20000` | instr_offset |
| 8 | `0x1` | repeats（目录名 `loop`） |
| 9 | `0x0` | atomic |
| 10 | `0x0` | barrier_all |
| 11 | `0x78` | block_dim |
| 12 | `0x1` | block_per_group |
| 13 | `0x0` | block_offset_en |
| 14 | `0x0` | group_offset |
| 15 | `0x0` | stride_backward_en |
| 16 | `0x100` | stride_backward_unit（= `burst_len`） |
| 17 | `0x0` | shift_block |
| 18 | `0x0` | loop1_stride |
| 19 | `0x0` | pre_allocate |
| 20 | `0x0` | rd_l2_cache_hint |
| 21 | `0x0` | wr_l2_cache_hint |
| 22 | `0x0` | half_shift |
| 23 | `0x90c0000000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：`e06_warmup`（SQ id=0，先于 self）

- 参数块 `hbm_para_addr = 0x9088000000`；bin `test_aic_access_v310_warmup.bin` @ `0x9048000000`
- 与 self 的差异：slot 4 `0x100000` → `0x200000`；slot 13 `0x0` → `0x1`（`block_per_group=1` 时不生效）；slot 15 两者都为 `0x0`；slot 23（输出）`0x90c0000000` → `0x91b0000000`（同时 `size` `0x78000000` → `0xf000000`）
- 作用：正式统计前预热 L2；带宽、命中率统计只取 self 段（`parse_log.py`、`device.py` 的 warmup 处理）。

**内核行为**：通用 GM 访问内核：`copy_gm_to_cbuf_align_v2` 读入 L1，`copy_matrix_cc_to_gm` 从 L0C 写出；可选 `loop1_stride`（指令级 multi-tile）、`stride_backward`、`block_per_group`/`group_offset`、`half_shift`（1：奇偶块远近交替；2：半核空跑）、`barrier_all`。

### 2.17 `e07`

- **目录**：`mbtest_e07_req128_stride4096_rd0_wr524288_loop1_atomic0`
- **内核**：`test_aic_access_v310_self.bin` @ `0x9040000000`，24 个入参（目录内附同源 `.S` / `.cce`）
- **SQ**：`mb_test_warmup`(id=0), `mb_test_self`(id=1)
- **`title` / `hbm_para_addr`**：`e07_self` / `0x9080000000`
- **参数块**：24 项（`para_offset` 0–23），共 192 B；参数块地址 = `hbm_para_addr + 8 × para_offset`
- **数据区（声明）**：`0x78000000` = 2013265920 B = 120 block × 16777216 B/block
- **输入 / 输出**：输入基址 `0x90c0000000`（`para_type=0`）；输出 `0x90c0000000`（`para_offset=23`, `para_type=0`）

**定位**：**只写**、`req128`、每轮 0.5 MB/block，带缩小版 warmup。

**激励**（生成器 B，§0.10.4）：

- 请求式：`WriteNoSnp`，`addr = 0x90c0000000 + 16777216·b + 262144·lf + 4096·j`（`lf`=0–63、`j`=0–63），`len=128`。
- 每 block：64 条指令 × 64 burst = 4096 写（524 288 B）；块内跨度 16 777 216 B，写入密度 1/32。
- repeats=1；写区间 = 输入区间（in-place）。
- 全任务：491 520 写、62 914 560 B。
- warmup：`e07_warmup` 的 `wr` 加倍为 1 048 576 B/block → 8192 写/block、全任务 983 040 写 / 125 829 120 B；写基址改到 `0x91b0000000`，块跨度 33 554 432 B，与 self 的写区间不重叠。

<details><summary>参数槽表（`para_offset` → `addr` → 内核入参）</summary>

| para_offset | addr | 内核入参 |
|-------------|------|----------|
| 0 | `0x90c0000000` | `tensor_a`（输入基址） |
| 1 | `0x80` | req |
| 2 | `0x1000` | stride |
| 3 | `0x0` | rd / block |
| 4 | `0x80000` | wr / block |
| 5 | `0x8000` | rd_size_per_instr |
| 6 | `0x2000` | wr_size_per_instr |
| 7 | `0x40000` | instr_offset |
| 8 | `0x1` | repeats（目录名 `loop`） |
| 9 | `0x0` | atomic |
| 10 | `0x0` | barrier_all |
| 11 | `0x78` | block_dim |
| 12 | `0x1` | block_per_group |
| 13 | `0x0` | block_offset_en |
| 14 | `0x0` | group_offset |
| 15 | `0x0` | stride_backward_en |
| 16 | `0x80` | stride_backward_unit（= `burst_len`） |
| 17 | `0x0` | shift_block |
| 18 | `0x0` | loop1_stride |
| 19 | `0x0` | pre_allocate |
| 20 | `0x0` | rd_l2_cache_hint |
| 21 | `0x0` | wr_l2_cache_hint |
| 22 | `0x0` | half_shift |
| 23 | `0x90c0000000` | `tensor_c`（输出基址） |

</details>

**warmup 任务**：`e07_warmup`（SQ id=0，先于 self）

- 参数块 `hbm_para_addr = 0x9088000000`；bin `test_aic_access_v310_warmup.bin` @ `0x9048000000`
- 与 self 的差异：slot 4 `0x80000` → `0x100000`；slot 13 `0x0` → `0x1`（不生效）；slot 15 两者都为 `0x0`；slot 23（输出）`0x90c0000000` → `0x91b0000000`（同时 `size` `0x78000000` → `0x7800000`）
- 作用：正式统计前预热 L2；带宽、命中率统计只取 self 段（`parse_log.py`、`device.py` 的 warmup 处理）。

**内核行为**：通用 GM 访问内核：`copy_gm_to_cbuf_align_v2` 读入 L1，`copy_matrix_cc_to_gm` 从 L0C 写出；可选 `loop1_stride`（指令级 multi-tile）、`stride_backward`、`block_per_group`/`group_offset`、`half_shift`（1：奇偶块远近交替；2：半核空跑）、`barrier_all`。

---

## 3. 人工审视清单

以下每条都给出**依据**与**需要确认的问题**，按优先级排列；每条都标出影响的用例。

1. **af/g 族旧 ISA 兼容性**（影响 af01–af03、g01–g02 及其 warmup）
   - 依据：`export_dv200_12top_2bot/case/mbtest_af01_*/test_double_buffer_nz_self.bin.orig` 与本包 af01 `.bin` 的 md5 完全相同（`e84558a5…`）；12top `case/` 下的正式 `.bin` 是打过 8 处 4 字节补丁的版本（`2c1339bc…`，见 `AF01_L2_REPORT.md` §4.3–4.4）。
   - 问题：本工程（`export_dv200_12top_2bot`，`run.csh` 设 `USE_SUPER_CUBE=1`）的 AIC 模型是否需要同样补丁？这五个用例共用同一份 bin，g 的 warmup 也受影响。**对本文的外部 simulator 实现不受影响**（不执行 `.bin`，见 §0.5）。

2. **o05 的 warmup bin 命名**（影响 o05）【已核实】
   - 结论：`mbtest_o05_*/test_aic_access_v310_warmup.bin` 的内容就是 ndnz 内核（md5 与 `test_double_buffer_ndnz_v3_self.bin` 相同，`3cc481ef…`），文件名只是模板名，不是 `aic_access` 内核。
   - 实现口径：o05 warmup 按**同一个 ndnz 内核**生成激励，参数仅 `repeats` 4→1（地址集与 self 完全相同），见 §2.11。

3. **g 族 warmup 与 self 的 slot7 差异**（影响 g01–g02）【已核实】
   - 结论：slot7 是 `repeats`（不是 `block_offset`；块偏移是 slot8，两组都为 `0x1`）。g01/g02 self slot7=`0x4`、warmup slot7=`0x1`。
   - 实现口径：`repeats` 只重复、不改变地址，warmup 与 self 的地址集完全相同，warmup 只是把同一批地址再读/写一遍。

4. **e06/e07 的 warmup 形状**（影响 e06–e07）
   - 依据（实测）：warmup 相对 self 的差异是 `wr_size_per_block`（slot4）×2（1 MB→2 MB / 0.5 MB→1 MB）、`block_offset_en`（slot13）0→1（`block_per_group=1` 时该位不生效）、输出基址改到 `0x91b0000000`、`[BIN]` 载入 `0x9048000000`（内容与 self 相同，`893e0318…`）；`stride_backward_en`（slot15）**self 与 warmup 都为 0**，并非 1→0；`size` 字段随 `wr_size_per_block` 同步（e06 warmup `0xf000000`、e07 warmup `0x7800000`）。
   - 结果：warmup 每 block 写字节 ×2 → 每 block 写 2 097 152 B（e06）/ 1 048 576 B（e07），全任务 251 658 240 B / 125 829 120 B；块跨度 33 554 432 B，写入区 `[0x91b0000000, 0x92a0000000)`，**与 self 的写入区不重叠**，因此 warmup 不预热 self 的地址。
   - 问题：这套 warmup 参数是有意设计（换区写一遍）还是自动生成？外部实现按上述实测参数原样生成即可。

5. **b/bl 族 slot 7（`instruction_offset`）的语义**（影响 bl00/01/04、b02/03）【已核实】
   - 依据：5 个只读用例 `num_loop = rd_size_per_block / rd_size_per_instr = 196608 / 32768 = 6`；5 条 `instruction_offset` 都等于 `stride`（b02 512 KB、b03 1 MB、bl00 256 KB、bl01 32 KB、bl04 2 MB）。
   - 结论：`sb_en=1` 时 `sb_loop = clamp(stride/burst_len, 1, num_loop)`、`fwd = ceil(num_loop/sb_loop)`，地址 = `base + lb·burst_len + lf·instruction_offset + j·stride`；块内实际跨度 = `fwd × instruction_offset`，不等于声明 `size/120`（例如 bl04 实际 2 MB，声明 12 MB）。`repeats` **只重复、不改变地址**（相邻轮完全重叠，不存在“错开/重叠 5/6”）。

6. **`size` 字段与实际流量不一致**（影响全部 17 个用例）
   - 依据：b02 实际每 block 读 196608 B × 10 轮，但 `size = 0x16800000`；d08 声明 2.75 GB，实际只写 1.5 MB/block；af/g/b/bl/o/m/ll/d/e 全部是 `120 × X` 的保守声明。
   - 问题：`size` 是地址表的覆盖范围还是真实缓冲区？SMMU / 页表 / 地址交织若按 `size` 分配会过大，请确认以哪个为准。

7. **`output_para_array` 与输入同址（d/e 族）**（影响 d07–d08、e06–e07）
   - 依据：这 4 个用例的 `output_para_array.addr` 都等于输入基址 `0x90c0000000`。
   - 问题：是 in-place 写（读-改-写同一区域），还是 baselib 默认“输入=输出”的填充？in-place 与独立缓冲区的 L2 行为不同（同 line 读写）。

8. **同族其它用例作对照**（影响全部 17 个用例）
   - 依据：根目录里还有 af00–af03、g00–g04、o00–o60、m00–m28、ll00–ll56、b00–b33、bl00–bl33、d00–d47、e00–e33，且同族共用 bin。
   - 问题：人工审视时请一并确认本文 17 个用例在族内的位置，例如 g 族：g00 `req512`、g01 `req256`、g02 `req128`、g03 `req64`、g04 为另一档；bl 族：bl00 `req512`、bl01 `req256/stride256`、bl04 `req64`。

9. **跨工程一致性**（影响 af01 的基线数据）
   - 依据：本包 af01 `.cce` 与 `export_dv200_12top_2bot/case/` 的 `.cce` md5 不同（`59149ce7…` vs `2ab71feb…`），但 bin 与 `case/` 的 `.orig` 相同（`e84558a5…`）；`AF01_L2_REPORT.md` 的 43 120 cycle 基线测于 `export_dv200_12top_2bot`。
   - 问题：`case/` 用打过补丁的 `.bin`（`2c1339bc…`）、`microbench_all/` 用未打补丁的 bin；两种 bin 的 AIC 事务流是否一致（尤其 L2 cache hint 字段）？外部实现的流量/地址验收不受影响，但若要对齐 43 120 cycle 基线，需确认补丁语义。

10. **观测口径（统计源）**（影响全部用例的验收）
    - 依据：`log/L2cache_stats.log` 在本版本为空（`THhaL2CacheLog::update()` 无调用点），可用统计在 `log/HALog/HA_*_state.txt` 的 `Pipeline sum`。
    - 问题：外部实现的比对表请统一使用 HA `Pipeline sum` 的 `TAG hit / Dir hit / Miss` 与 `HBMCLog/*_state.txt` 的 `Total 256B Read/Write`，不要引用 `L2cache_stats.log`。

11. **b 与 bl 是否真的用不同配置跑**（影响 bl00/01/04 对照 b00/b01/b04）
    - 依据：`bl00/bl01/bl04` 与 `b00/b01/b04` 的参数与 bin 完全一致（只有 `title` 前缀不同）；`sim_start.sh` 对 `bl*` 执行 `ROC_en; ROC_alway_hit_en`（L1.5 开且 always hit），对 `b*` 执行 `ROC_dis; ROC_alway_hit_dis`（L1.5 关）。
    - 问题：默认 `export_dv200_12top_2bot` 配置是 L1.5 关（§0.7），单跑 `bl*` 会退化成与 `b*` 相同；是否必须经 `esl/TOP/top_Davinci/script_tools/bw_script/sim_start.sh` 注入配置？外部实现是否需要支持 `p_tag_enable` / `p_tag_always_hit` 切换？

12. **e06/e07 warmup 的 4 GB 写跨度**（影响 e06–e07）
    - 依据：e warmup 的 `wr_size_per_block` ×2、`sb_en=0` → `n_loop = fwd`，块跨度 = `n_loop × instruction_offset` = 33 554 432 B（e06 256×131072、e07 128×262144，两者相同）；120 block 共 `0xF0000000` = 4 026 531 840 B。
    - 问题：该跨度是其声明 `size` 的 16 倍（e06，251 658 240 B）和 32 倍（e07，125 829 120 B）；输出基址 `0x91b0000000` 起正好铺满 4 GB 窗口。若外部 simulator 按 `size` 做地址空间检查需放宽，或确认声明值只覆盖 1/16、1/32 的原因。

---

## 附录 A：内核参数表【仓库事实，取自用例目录内 `.cce` 的 `matmul` 签名】

`para_offset` ⇔ 内核形参下标一一对应（`tensor_a` = 0，`tensor_c` = 最后一个），参数块按 8 B 一项顺序写入。

**A.1 `test_double_buffer_nz_self`（19 项，af01–03、g01–02）**

| slot | 形参 | 说明 |
|------|------|------|
| 0 | `tensor_a` | 输入基址（绝对地址） |
| 1 | `req_size` | 单次拷贝 burst 长度（`burstLen`） |
| 2 | `req_stride` | 相邻 burst 起始地址间隔（`srcStride`） |
| 3 | `rd_tile_size` | 单 tile 读大小 |
| 4 | `wr_tile_size` | 单 tile 写大小 |
| 5 | `read_size_per_block` | 每 block 读字节 |
| 6 | `write_size_per_block` | 每 block 写字节 |
| 7 | `repeats` | 整段重复次数（目录名 `loop`） |
| 8 | `block_offset` | 非 0：`a/c += block_idx × (num_req × stride / 2)`；为 0：块间不偏移 |
| 9 | `atomic_type` | 0 普通 / 1 f32 / 2 f16 |
| 10 | `src_d` | **deprecated**，内核不使用（填值 = slot2） |
| 11 | `cur_type` | **deprecated**，内核不使用（填 1） |
| 12 | `num_block` | = `block_dim` = 120 |
| 13 | `block_per_group` | = 1 |
| 14 | `compute_division` | = `0x8`（8），`mad` 次数 = `8 / compute_division` = 1 |
| 15 | `pre_allocate` | = 1 |
| 16 | `rd_l2_cache_hint` | = 0 |
| 17 | `wr_l2_cache_hint` | = 0 |
| 18 | `tensor_c` | 输出基址（绝对地址） |

**A.2 `test_aic_access_v310_self`（24 项，bl/b/d/e）**

| slot | 形参 | 本组 9 个用例取值 |
|------|------|-------------------|
| 0 | `tensor_a` | `0x90c0000000` |
| 1 | `burst_len` | 64/128/256/512，同目录名 `req` |
| 2 | `stride` | 256/4096，同目录名 `stride` |
| 3 | `rd_size_per_block` | 只读用例 196608；只写用例 0 |
| 4 | `wr_size_per_block` | 只读用例 0；写用例 = 目录名 `wr` |
| 5 | `rd_size_per_instr` | 全 9 个用例 = `0x8000`（32768） |
| 6 | `wr_size_per_instr` | 全 9 个用例 = `0x2000`（8192；只读用例此值不产生写） |
| 7 | `instruction_offset` | 目录名未列出，见各用例表 |
| 8 | `repeats` | = 目录名 `loop`（10 或 1；warmup 为 1） |
| 9 | `atomic_type` | 全 0 |
| 10 | `barrier_all` | 全 0 |
| 11 | `block_dim` | 全 0x78（120） |
| 12 | `block_per_group` | 全 1 |
| 13 | `block_offset_en` | self 全 0；e 族 warmup 为 1 |
| 14 | `group_offset` | 全 0 |
| 15 | `stride_backward_en` | d 族 = 1；e 族 = 0（self 与 warmup 相同） |
| 16 | `stride_backward_unit` | = `burst_len`（与 slot1 相同；9 个用例均如此） |
| 17 | `shift_block` | 全 0 |
| 18 | `loop1_stride` | 全 0 |
| 19 | `pre_allocate` | 全 0 |
| 20 | `rd_l2_cache_hint` | 全 0 |
| 21 | `wr_l2_cache_hint` | 全 0 |
| 22 | `half_shift` | 全 0 |
| 23 | `tensor_c` | 绝对地址（d/e 族 = 输入基址） |

**A.3 `test_double_buffer_nz_v2_self`（19 项，m11、ll17）**

| slot | 形参 | 说明 |
|------|------|------|
| 0 | `tensor_a` | 输入基址 |
| 1 | `d_value` | 最内维（目录名 `req`） |
| 2 | `req_stride` | **deprecated**，内核不使用（m11 填 `0x80`、ll17 填 `0x200`） |
| 3 | `rd_tile_size` | 目录名 `tsize`（m11/ll17 均 131072） |
| 4 | `wr_tile_size` | m11 = 8192、ll17 = 131072；`wr=0` 时未用 |
| 5 | `read_size_per_block` | 目录名 `rd` |
| 6 | `write_size_per_block` | **deprecated**，全 0 |
| 7 | `repeats` | 目录名 `loop`（m11 = 8、ll17 = 1） |
| 8 | `deprecated_block_offset` | **deprecated**，实测全为 `0x1`（内核不使用） |
| 9 | `atomic_type` | **deprecated**，全 0 |
| 10 | `src_d` | 有效：行距 |
| 11 | `cut_type` | 0 纵向 / 1 横向（本组全 1） |
| 12 | `num_blocks` | 0x78 = 120 |
| 13 | `block_per_group` | 1 |
| 14 | `compute_division` | 0x8（与 `mad` 次数 `8/8=1` 对应） |
| 15 | `pre_allocate` | 1 |
| 16 | `rd_l2_cache_hint` | 0 |
| 17 | `wr_l2_cache_hint` | 0 |
| 18 | `tensor_c` | 输出基址 |

**A.4 `test_double_buffer_ndnz_v3_self`（16 项，o05）**

| slot | 形参 | o05 取值 |
|------|------|----------|
| 0 | `tensor_a` | `0x90c0000000` |
| 1 | `tile_size` | 32768 |
| 2 | `tile_offset` | 256 |
| 3 | `d_value` | 256 |
| 4 | `src_d` | 512 |
| 5 | `read_size_per_block` | 786432 |
| 6 | `write_size_per_block` | 0 |
| 7 | `repeats` | 4 |
| 8 | `block_per_group` | 1 |
| 9 | `atomic_type` | 0 |
| 10 | `k_cut_size` | 1 |
| 11 | `cut_type` | 1（横向） |
| 12 | `pre_allocate` | 1 |
| 13 | `rd_l2_cache_hint` | 0 |
| 14 | `wr_l2_cache_hint` | 0 |
| 15 | `tensor_c` | `0x90c5a00000` |

---

## 附录 B：SRAM 分区【仓库事实，取自 `#define`】

| 内核 | L1_A_BUF0 | L1_A_BUF1 | L1_B_BUF0 | L1_B_BUF1 | L0A | L0B | L0C |
|------|-----------|-----------|-----------|-----------|-----|-----|-----|
| `nz`（af/g） | `0x0` | `0x40000` | — | — | `0x0` / `0x8000` | `0x0` / `0x8000` | `0x0` / `0x20000` |
| `v310`（bl/b/d/e） | `0x0` | `0x20000` | `0x40000` | `0x60000` | `0x0` / `0x8000` | `0x0` / `0x8000` | `0x0` / `0x10000` |
| `v2`（m/ll） | `0x0` | `0x40000` | — | — | `0x0` / `0x8000` | `0x0` / `0x8000` | `0x0` / `0x20000` |
| `ndnz_v3`（o） | `0x0` | `0x20000` | `0x40000` | `0x60000` | `0x0` / `0x8000` | `0x0` / `0x8000` | `0x0` / `0x20000` |

- L1（`__cbuf__`）容量 512 KB，L0C（`__cc__`）容量 256 KB；L1_B_* 仅给 ND 源（`v310`、`ndnz_v3`）使用。
- 只写用例（d07/d08/e06/e07）不读 L1_A，只经由 L0C 写 GM；只读用例不写 L0C。

---

## 附录 C：17 用例激励派生常量总表【已验证 2026-11-28】

下列数字全部由 `/tmp/dv200_derive.py` 解析 17 个 `mb_test_self_task.toml` + 11 个 `mb_test_warmup_task.toml`，并按 §0.10 的四族生成器复算得到；用于外部 simulator 的逐例自检。

### C.1 self 任务（17 行）

| ID | 族 | burst B | 每 block 每轮请求 | repeats | 每 block 总请求 | 全任务请求 | 全任务字节（单方向） | 每 block 地址跨度 B |
|----|----|--------:|------------------:|:-------:|----------------:|-----------:|---------------------:|--------------------:|
| af01 | nz | 256 | 3 528 读 + 3 528 写 | 1 | 3 528 + 3 528 | 423 360 + 423 360 | 108 380 160 + 108 380 160 | 1 806 336 |
| af02 | nz | 128 | 6 944 + 6 944 | 1 | 6 944 + 6 944 | 833 280 + 833 280 | 106 659 840 + 106 659 840 | 3 555 328 |
| af03 | nz | 64 | 13 888 + 13 888 | 1 | 13 888 + 13 888 | 1 666 560 + 1 666 560 | 106 659 840 + 106 659 840 | 7 110 656 |
| g01 | nz | 256 | 2 016 + 2 016 | 4 | 8 064 + 8 064 | 967 680 + 967 680 | 247 726 080 + 247 726 080 | 1 032 192 |
| g02 | nz | 128 | 3 968 + 3 968 | 4 | 15 872 + 15 872 | 1 904 640 + 1 904 640 | 243 793 920 + 243 793 920 | 2 031 616 |
| bl00 | v310 | 512 | 384 读 | 10 | 3 840 | 460 800 | 235 929 600 | 262 144 |
| bl01 | v310 | 256 | 768 读 | 10 | 7 680 | 921 600 | 235 929 600 | 196 608 |
| bl04 | v310 | 64 | 3 072 读 | 10 | 30 720 | 3 686 400 | 235 929 600 | 2 097 152 |
| b02 | v310 | 256 | 768 读 | 10 | 7 680 | 921 600 | 235 929 600 | 524 288 |
| b03 | v310 | 128 | 1 536 读 | 10 | 15 360 | 1 843 200 | 235 929 600 | 1 048 576 |
| o05 | ndnz | 256 | 3 072 读 | 4 | 12 288 | 1 474 560 | 377 487 360 | 786 432 |
| m11 | v2 | 128 | 2 048 读 | 8 | 16 384 | 1 966 080 | 251 658 240 | 524 288 / 2 block |
| ll17 | v2 | 128 | 14 336 读 | 1 | 14 336 | 1 720 320 | 220 200 960 | 1 792（块间重叠，窗口 ≈256 MB） |
| d07 | v310 | 256 | 6 144 写 | 1 | 6 144 | 737 280 | 188 743 680 | 1 572 864 |
| d08 | v310 | 256 | 6 144 写 | 1 | 6 144 | 737 280 | 188 743 680 | 1 572 864 |
| e06 | v310 | 256 | 4 096 写 | 1 | 4 096 | 491 520 | 125 829 120 | 16 777 216 |
| e07 | v310 | 128 | 4 096 写 | 1 | 4 096 | 491 520 | 62 914 560 | 16 777 216 |

### C.2 warmup 任务（11 行）

| ID | 族 | burst B | 每 block 每轮请求 | repeats | 每 block 总请求 | 全任务请求 | 全任务字节（单方向） | 与 self 的地址关系 |
|----|----|--------:|------------------:|:-------:|----------------:|-----------:|---------------------:|---------------------|
| g01 | nz | 256 | 2 016 + 2 016 | 1 | 2 016 + 2 016 | 241 920 + 241 920 | 61 931 520 + 61 931 520 | 同一地址集 |
| g02 | nz | 128 | 3 968 + 3 968 | 1 | 3 968 + 3 968 | 476 160 + 476 160 | 60 948 480 + 60 948 480 | 同一地址集 |
| bl00 | v310 | 512 | 384 读 | 1 | 384 | 46 080 | 23 592 960 | 同一地址集 |
| bl01 | v310 | 256 | 768 读 | 1 | 768 | 92 160 | 23 592 960 | 同一地址集 |
| bl04 | v310 | 64 | 3 072 读 | 1 | 3 072 | 368 640 | 23 592 960 | 同一地址集 |
| b02 | v310 | 256 | 768 读 | 1 | 768 | 92 160 | 23 592 960 | 同一地址集 |
| b03 | v310 | 128 | 1 536 读 | 1 | 1 536 | 184 320 | 23 592 960 | 同一地址集 |
| o05 | ndnz | 256 | 3 072 读 | 1 | 3 072 | 368 640 | 94 371 840 | 同一地址集 |
| m11 | v2 | 128 | 2 048 读 | 1 | 2 048 | 245 760 | 31 457 280 | 同一地址集 |
| e06 | v310 | 256 | 8 192 写 | 1 | 8 192 | 983 040 | 251 658 240 | 输出改到 `0x91b0000000`，与 self 不重叠 |
| e07 | v310 | 128 | 8 192 写 | 1 | 8 192 | 983 040 | 125 829 120 | 输出改到 `0x91b0000000`，与 self 不重叠 |

### C.3 自检断言

对任意一行，外部生成器都应满足（`N` = `block_dim` = 120）：

1. `全任务字节(单方向) = N × 每 block 每轮请求 × burst_len × repeats`
2. `全任务请求(单方向) = N × 每 block 每轮请求 × repeats`
3. `每 block 总请求 = 每 block 每轮请求 × repeats`，且 `repeats` **不改变任何地址**
4. 只读用例（bl/b/o/m/ll）写方向请求数 = 0；只写用例（d/e）读方向请求数 = 0；af/g 读写请求数 1:1 相等
5. v310：块起点 = 基址 + `block_idx × fwd × instruction_offset`（`block_per_group=1`）；v2/ndnz 按 §0.10.5 / §0.10.6 的块偏移公式
6. 声明 `size/120` 与实际跨度不保证一致：多数用例声明 ≥ 实际（如 bl04 声明 12 MB、实际 2 MB），但 **m11 实际 524 288 B > 声明 262 144 B**，**ll17 地址窗口 ≈256 MB ≫ 声明 7 340 032 B**（见 §3 第 6 条）

---

## 4. 参考文件

| 内容 | 路径 |
|------|------|
| 全部用例实体 | `esl/TOP/top_Davinci/export_dv200_12top_2bot/microbench_all/`（根目录平铺 + `L2C_microbench/` 逐字节副本） |
| af01 完整实测报告 | `AF01_L2_REPORT.md` |
| 用例清单与分类脚本 | `esl/TOP/top_Davinci/script_tools/bw_script/copy_case.sh`、`sim_start.sh`、`bw_script/sim_start.sh` |
| 日志解析 / warmup 处理 | `esl/TOP/top_Davinci/export_dv200_12top_2bot/script/parse_log.py`、`esl/TOP/top_Davinci/script_tools/bw_script/bw_script/parser/device.py` |
| 平台配置 | `export_dv200_12top_2bot/parameter_AI_bottom/hha.conf`、`export_dv200_12top_2bot/parameter_AI_top/coalesce_buffer.cfg` |
| L2 / 交织外部实现口径 | `docs/dv200_external_impl/06_hha_l2buf.md`、`docs/dv200_external_impl/09_interleaving.md` |
| AIC 事务口径 | `docs/dv200_external_impl/07_aicore.md` |
| 用例 12top `case/` 侧对应实体（对照） | `esl/TOP/top_Davinci/export_dv200_12top_2bot/case/mbtest_af01_*/`、`mbtest_d03_*/` |
