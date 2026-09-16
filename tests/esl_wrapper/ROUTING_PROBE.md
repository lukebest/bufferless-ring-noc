# 横纵 HalfRing 构路探针

[English](ROUTING_PROBE.en.md)

这个入口只运行原 `TMultiRing` 构造器并读取 REQ 路由表，**不发送业务包，不推进 work/xfer，不验证 RBRG 吞吐或时序**。

## 运行

在仓库根目录执行：

```sh
python3 tests/esl_wrapper/bootstrap.py
python3 tests/esl_wrapper/run_routes.py
```

也可从其他目录通过脚本绝对路径启动。默认结果全部保存在本仓库忽略的 `artifacts/esl_wrapper/route-runs/` 下；不会读取旧实验目录或复用其他机器的构建参数。入口调用当前 `run.py` 完成源码哈希检查、编译及独立端口/依赖契约，再用本次构建的原 NoC 对象链接 `route_probe.cpp`。保留 ASan、UBSan；退出时不验证原对象析构，泄漏检查关闭。

## 当前应观察到的结果

每环都是 4 CS HalfRing，每环 CS0/UP 配置一个 NORMAL 设备；横纵环交点以 DOWN 侧 RBRG 相连。四类通道各一个 subchannel，只读取 REQ 表。

| 用例 | 当前代码的预期观察 |
|---|---|
| 1H1V | 构造成功，两端点间的 REQ 路由存在。 |
| 2H1V | 构造成功，但两个 H 环端点间没有路由；其余端点对可达。 |
| 2H2V | 原构造器在 `TMultiRing.cpp:1125` 的固定纵环编号索引处触发 UBSan 越界，未进入业务仿真。 |

全套当前预期退出码为 **1**，汇总 `status` 为 `known_model_limitations`，`all_expectations_matched` 为 `true`。这表示重现了已知缺口，不能解释成 mesh 测试通过。只有所选用例均可达时退出 **0**；观察与上述结果不符、超时或工具失败时退出 **2**。

单独检查最小构路：

```sh
python3 tests/esl_wrapper/run_routes.py --cases 1H1V
```

打开最后显示的 `Evidence` 目录中的 `summary.json` 查看各用例的返回码、构造状态、完整 REQ 可达矩阵和 sanitizer 诊断。每个用例还保存实际生成的配置、输入哈希和 `console.log`。生成配置中的绝对路径只属于这次本地运行，换目录复跑会重新生成。

横纵构路探针没有使用主激励测试的 `--initialization explicit`，没有改原 `include/`、`src/`，也没有修复上述路由问题。
