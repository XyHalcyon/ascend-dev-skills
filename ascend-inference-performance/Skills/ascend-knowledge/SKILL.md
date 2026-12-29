---
name: ascend-knowledge
description: 核实昇腾芯片与模型静态知识，识别别名、版本、精度、来源、观测冲突和缺项。供独立查询或作为推理分析证据。
---

# S9 静态知识核验

只接收用户授权的独立目录。芯片和模型各一款一文件，清单指定发布版本和文件摘要。程序与知识分开发行。框架、环境、性能样本、经验结论和观测均不写入静态目录。

先运行 python3 -IB scripts/run.py verify ROOT。使用 resolve ROOT --name 精确名或完整别名 --category hardware --precision 精度，或 --category models。可重复 --observed 字段路径 现场值，路径以 / 分层，字段本身含 ~ 或 / 时分别写作 ~0 或 ~1。列表下标从零起，仅允许非负整数。可用 --out 新目录 把结果交给 pool --use。不同修订或变体分别验证。没有现场值时只判断记录身份。核对 sources、revision、unknown 和适用范围，摘要验证只确认文件未偏离清单。

遇到 miss、ambiguous、partial、conflict 不引用参数，说明需要的现场原始证据。冲突要保留双方值，不能切换到近似型号。matched 仍需核对部署和数据类型。device_ceiling 为空代表没有同型号、精度、来源与卡级范围均满足要求的核定值。硬件记录命中后，ceiling_gaps 列出未通过的卡级范围、型号、精度、来源、核验状态、峰值或带宽检查项。核定算力和带宽分开检查，不得按产品名补齐。参考参数仅能按原标注做工程情景测算。模型条件分支仅作线索，实际调用须由轨迹验证。任何补采先征求用户意见。

联合分析和静态库查询先读 [交接契约](contract.md)。可直接读取 S1、S2 的结果目录，先用 inspect-input 核对输入类型。

## 性能参数

先读 analysis_capabilities，分别查看 compute_efficiency、memory_efficiency、roofline。rated 表示有相应核定数据，conditional 表示需注明参考条件，insufficient 表示缺失。只用完整匹配的同精度项。指定 --precision 后检查 selected_precision、metrics_by_type、engineering_reference、rated_performance、roofline_basis、performance_conflicts。device_ceiling 保留旧版核定双参数语义。缺少一项仍可单独分析另一项。核定记录优先，同等级同口径的不同值禁止自动选择。其他产品范围的差异单独呈现。跨精度、逻辑设备与整机禁止互借。

## 设备范围与核对

用 audit ROOT --precision BF16 检查逐型号参数和缺口。vendor_spec 是厂商公布的系列整芯片档位，aggregate_reference 是总算力工程参考，均禁止按核数、频率或显存自动套用。mapping.device_basis 限定单个完整目标。unknown 中 per_device 指未取得核定值，missing_reference 列出缺少的半精度和带宽参考项。

resolve 可附加 --mapping FILE，输入 npu-smi info -m 原始文本。混合型号用 --logical-id 精确指定管理逻辑 ID。确认设备未切分、单个执行单元与参考范围一致后才引用参数。管理视图不能代替容器可见序号或 Rank 绑定，partial 只代表看到了部分设备，不得推算其他设备。无现场表时仅能进行静态查询。不能从 Die 数推导逻辑设备数，不能对带宽和算力倍乘或平分。

带 --out 时先写入数据包，成功后标准输出仅包含一份 JSON，摘要见输出目录的 id。

## 复核已解析的知识

attest ROOT RESOLUTION OUT [--inventory S1] 从静态库按原查询、精度和观测字段重新计算匹配结果。核对实际参数、原始记录、库版本、管理视图与传入的全部环境清单。多个型号或不完整命中应分开核对。未核定的工程参数按原有条件使用。输出为当前问题的核验结果，不写回知识库。
