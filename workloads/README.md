# Workload library

给 `tests/soc_sim` / ArchZero 评估层用的负载特征。每条数字有来源。没有来源的标 `假设` 并写一行理由；由已引数字算出的标 `推导` 并写出公式。

**默认 decode。Prefill 重的类是反例，不是主评测。**

约定：

- 不得把 GPU 集群（NVLink / IB / NCCL）上的 GB/s、注入率或消息直方图直接当成 DV200 片上环的输入。映射到 512 B CHI 事务和 12-top+2-bottom 端点时，映射本身也要标 `推导` 或 `假设`。
- 本树只提供负载与可切换基线，不评价、不排序机制。

当前条目：

| 目录 | 问题卡 | 说明 |
|---|---|---|
| [p0198-llm-noc](p0198-llm-noc/README.md) | P-0198 | 无缓冲环 NoC 上的 LLM 推理搬运 / 集合通信（round 2） |
