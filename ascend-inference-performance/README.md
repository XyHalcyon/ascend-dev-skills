# 昇腾推理性能分析

本目录收录 S0～S5、S9 七个独立 Skill、模型与芯片知识库，以及配套的操作指导和提示词。发布快照为 `AscendSkills_20261229_2104`。

## 使用入口

- 使用 Agent 统一调度时，从 [S0 入口](Skills/ascend-performance-controller/SKILL.md) 开始。可直接复制[在线任务与离线分析提示词](Release/PromptExample.md)，替换其中的路径和环境信息。
- 需要安装独立包时，进入 [Release](Release/) 目录，按[安装与使用指导](Release/README.md)校验并解压。多个 Skill 组合使用时，各包放在同一级目录。
- 在实机上运行前，阅读[在线调度说明](Release/OnlineGuide.md)和[容器操作指导](Release/ContainerGuide.md)。性能测试、Profiling 采集和专项实验分别确认后执行。

## 源码与知识库

| 组件 | 入口 | 用途 |
| --- | --- | --- |
| S0 | [ascend-performance-controller](Skills/ascend-performance-controller/SKILL.md) | 统一调度、分项确认、诊断和恢复 |
| S1 | [ascend-discovery](Skills/ascend-discovery/SKILL.md) | 识别模型、推理框架与硬件环境 |
| S2 | [ascend-benchmark](Skills/ascend-benchmark/SKILL.md) | 选择性能用例、执行测试和统计结果 |
| S3 | [ascend-profile](Skills/ascend-profile/SKILL.md) | 设计与采集 Profiling，分析执行阶段、通信和算子 |
| S4 | [ascend-reason](Skills/ascend-reason/SKILL.md) | 分析性能瓶颈、评估优化空间和生成报告 |
| S5 | [ascend-trials](Skills/ascend-trials/SKILL.md) | 设计专项实验，核对对照结果 |
| S9 | [ascend-knowledge](Skills/ascend-knowledge/SKILL.md) | 解析和校验模型、芯片知识 |
| 知识库 | [KnowledgeBase](Skills/KnowledgeBase/) | 独立维护[模型](Skills/KnowledgeBase/Models/)和[芯片](Skills/KnowledgeBase/Hardware/)记录 |
