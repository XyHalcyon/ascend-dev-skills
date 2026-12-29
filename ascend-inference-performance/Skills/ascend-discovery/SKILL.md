---
name: ascend-discovery
description: 识别昇腾硬件、模型结构及推理框架，核对环境与增量变化。适用于环境与模型识别、单项复核及结果交接。
---


# S1 环境与模型识别

先核对设备标识、模型目录、框架源码及启动脚本。默认不加载历史库。未启动服务时，只说明静态路径候选。

在本 Skill 安装目录运行命令。先读 [操作说明](references/usage.md) 和 [数据契约](references/contract.md)。用户提供的脚本、输入和配置优先。使用新的结果目录，保留原始数据。默认不连接远端，不依赖其他 Skill。

可用命令为 discover, probe, graph, understand，以及 verify。
```sh
python3 scripts/run.py discover --mode empty --model-dir MODEL --framework vllm=SRC --soc SKU --runtime-dir FRESH_DB --output INVENTORY
```

核对 report.md、result.json 及可用的 Word 报告。用 python3 scripts/run.py verify OUT 校验发布结果。输出说明数据范围、证据缺口和下一步选择。

环境发现 discover 可用 --mapping FILE 读取 npu-smi info -m 文本，与 --soc 或 --probe 三选一。管理视图只记录 NPU、Chip 与逻辑 ID 的关系。现场探测若映射不明，不使用设备级峰值。

knowledge_match 中 framework 表示所选框架的源码解析状态，framework_cache 表示本次任务的缓存命中。首次解析成功允许缓存未命中。overall 只反映静态信息，不能证明运行路径。


snapshot SOURCE OUT 可只读复核已有 S1 清单或静态匹配摘要。摘要不表示当前部署已确认。

## 核对已采集环境

snapshot INVENTORY OUT [--baseline PREVIOUS] 优先读取完整清单。检查模型变体、各框架版本与提交、启动脚本摘要、声明开关及设备映射。只提供 knowledge_match.json 时仅凭命中摘要判断。缺失版本或提交保留 unknown，matched_fields 仅表示可比字段一致。静态配置不能证明运行时执行路径。
