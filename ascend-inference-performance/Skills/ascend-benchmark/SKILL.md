---
name: ascend-benchmark
description: 执行经确认的性能测试，统计请求时延、峰值显存和流式生成指标。适用于性能测试与统计分析、单项复核及结果交接。
---


# S2 性能测试与统计分析

区分服务端与客户端计时。仅用正式成功样本，单例不评价稳定性。按场景、用例、负载和重复编号配对。

在本 Skill 安装目录运行命令。先读 [操作说明](references/usage.md) 和 [数据契约](references/contract.md)。用户提供的脚本、输入和配置优先。使用新的结果目录，保留原始数据。默认不连接远端，不依赖其他 Skill。

遵循 [采集规则](references/collection.md)。性能测试与 Profiling 分开提交方案、分开等待用户确认。未确认前禁止启动服务、预热或发请求。补采重新确认。

可用命令为 discover, plan, inspect, run, status, summary, reconcile, devices, analyze, audit，以及 verify。
```sh
python3 scripts/run.py analyze service.json BENCHMARK_OUT --measurement RUN_ID
```

多服务采集按本次启动配置，为每个正式样本所属的服务传入一次 `--service-inventory SERVICE S1_DIR`，与单环境选项 `--inventory` 互斥。联合分析时将对应的每份 S1 快照加入证据池，核对 inventory_links。服务与目录的对应关系来自启动配置，摘要校验只能确认快照身份。

核对 report.md、result.json 及可用的 Word 报告。用 python3 scripts/run.py verify OUT 校验发布结果。输出说明数据范围、证据缺口和下一步选择。

环境发现 discover 可用 --mapping FILE 读取 npu-smi info -m 文本，与 --soc 或 --probe 三选一。管理视图只记录 NPU、Chip 与逻辑 ID 的关系。现场探测若映射不明，不使用设备级峰值。

knowledge_match 中 framework 表示所选框架的源码解析状态，framework_cache 表示本次任务的缓存命中。首次解析成功允许缓存未命中。overall 只反映静态信息，不能证明运行路径。


reconcile-offline SERVICE OUT [--compare OTHER] 按服务、版本、场景、用例和重复号核对正式记录。仅使用已有标准包。

## 离线结果核对

reconcile-offline SERVICE OUT [--compare SERVICE_TABLE] [--inventory S1] 可重复传入本次的 S1 清单。核对正式样本、重复请求、服务身份、计时口径、耗时及显存，按版本、用例、服务、输入摘要与步数分组。只执行一次不能判断稳定性。若没有提供完整 S1 包，inventory_verified 为 false。服务和设备窗口不互相替代。
