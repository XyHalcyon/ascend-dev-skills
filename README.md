# Ascend Dev Skills

本仓库收录面向昇腾（Ascend）开发与调测的 Agent Skills。各工具集按应用场景分目录维护，后续将持续补充更多 Skill。

## [昇腾推理性能分析](ascend-inference-performance/README.md)

用于分析模型在昇腾设备上的推理性能，定位推理框架、多卡通信和计算算子的瓶颈，评估优化空间并生成技术报告。支持在实机上采集数据，也可使用已有数据离线分析。

完整分析从 S0 开始。只需完成单项任务时，可直接使用对应的 Skill。

| 编号 | Skill | 主要功能 |
| --- | --- | --- |
| S0 | [ascend-performance-controller](ascend-inference-performance/Skills/ascend-performance-controller/SKILL.md) | 编排分析流程，管理分阶段确认和断点恢复 |
| S1 | [ascend-discovery](ascend-inference-performance/Skills/ascend-discovery/SKILL.md) | 识别硬件、模型和推理框架 |
| S2 | [ascend-benchmark](ascend-inference-performance/Skills/ascend-benchmark/SKILL.md) | 执行性能测试，统计请求时延和峰值显存 |
| S3 | [ascend-profile](ascend-inference-performance/Skills/ascend-profile/SKILL.md) | 采集和分析 Profiling，定位关键路径、卡间等待和热点算子 |
| S4 | [ascend-reason](ascend-inference-performance/Skills/ascend-reason/SKILL.md) | 综合分析瓶颈，测算优化收益并生成报告 |
| S5 | [ascend-trials](ascend-inference-performance/Skills/ascend-trials/SKILL.md) | 设计专项实验，分析对照结果 |
| S9 | [ascend-knowledge](ascend-inference-performance/Skills/ascend-knowledge/SKILL.md) | 查询和校验芯片参数与模型信息 |

[安装与使用指南](ascend-inference-performance/Release/README.md) · [提示词样例](ascend-inference-performance/Release/PromptExample.md) · [独立安装包](ascend-inference-performance/Release/)
