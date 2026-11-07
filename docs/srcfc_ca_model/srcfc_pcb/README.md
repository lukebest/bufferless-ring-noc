# srcfc_pcb 文档索引

2026-10-30。`srcfc_pcb`：在 `srcfc_psw` 之上的读侧源端流控，收窗从 256 ns 缩到约 50 ns，
少核无损，写路径不变。

| 文档 | 内容 |
| --- | --- |
| [srcfc_pcb_design.md](../srcfc_pcb_design.md) | 问题、方案、试过并否掉的方案、结果表、面积、证据边界、复现、待硬件确认 |
| [srcfc_pcb_uarch.md](../srcfc_pcb_uarch.md) | 两个硬件块、逐拍时序、位宽、边界情况、参数敏感度、位表 |
| [srcfc_pcb_impl_guide.md](../srcfc_pcb_impl_guide.md) | **自包含实现指南**（给另一 SoC 的 CA 模型实现 agent）：原理、微架构、逐拍时序、参数换算、可复制的参考代码与单测、集成钩子、验收与排查 |
| [srcfc_pcb_esl_handoff.md](../srcfc_pcb_esl_handoff.md) | 交给 ESL：要集成的代码、与 `src/` 的对接点、配置、验证清单 |

数据与代码：

- 面积逐项：`out/rwc_tools/area.md`、`area.json`
- 完整验证结果：`out/rwc_tools/full.json`、`full_table.txt`；原始运行 `out/rwc_full_8s`、`out/rwc_full_few`
- 复现脚本：`out/rwc_tools/full.sh`（批量）、`ana.py`（汇总）、`regress_cmp.py`（逐位回归）
- 实现：`tests/soc_sim/platform/LinkBusyWindow.h`（不依赖仿真器）、`TrafficGen.h` 的 `alw_sig == 5` 路径、
  `Mux3dio.h` / `Endpoint.h` 的两处集成点；单测 `tests/soc_sim/platform/test_link_busy_window.cpp`
- 备选方案 srcfc_lbw 同一份代码（`alw_sig == 4`），F5 为 −14.2%，面积更小
