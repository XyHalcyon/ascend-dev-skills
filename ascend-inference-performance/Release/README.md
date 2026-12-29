# 昇腾推理性能分析 · S0 在线调度与离线分析版

这套工具从用户提供的原始观测和采集包出发，定位推理框架、多卡通信与计算算子的瓶颈，生成带数据依据的中文 Word 报告。可单装任一专业包，也可只让 Agent 使用 S0。原始输入、安装位置和任务目录各自独立。随包提供 [Agent 提示词](PromptExample.md)。

首次部署先执行 doctor。已有数据时使用下文的离线入口。需要在设备上采集新数据时，使用 [在线调度](OnlineGuide.md) 中的 online init、plan、review 等命令。未经用户确认，不能启动推理服务、预热或提交负载。每阶段的授权范围独立。

## 1　选包与安装

| 组件 | 独立入口的主要能力 | 在 S0 联合流程中的职责 |
|---|---|---|
| [S0](S0-ascend-performance-controller.zip) | 探测、计划、分项确认、调度与恢复 | 用同级独立程序完成各项计算，汇总交付 |
| [S1](S1-ascend-discovery.zip) | 识别模型、设备和框架，读取环境快照 | 核验本次已有环境身份和知识库版本 |
| [S2](S2-ascend-benchmark.zip) | 用例管理、性能表统计和独立报告 | 复核正式记录、剔除预热、比对多份导出 |
| [S3](S3-ascend-profile.zip) | Profiling 解析、逐卡阶段与热点诊断 | 核对参与卡与源数据库摘要，索引执行路径 |
| [S4](S4-ascend-reason.zip) | 证据分析、Roofline、请求模型与文档 | 汇总可核实事实，校验 Agent 解释与复评引用，出具报告 |
| [S5](S5-ascend-trials.zip) | 设计最小对照、分析实验结果 | 复核已有对照，登记仍需用户确认的方案 |
| [S9](S9-ascend-knowledge.zip) | 查询静态知识、精度、映射和来源 | 查验型号与版本，缺参时不补造理论值 |
| [知识库](KnowledgeBase.zip) | 1.3.0 版，48 条硬件和 5 条模型记录 | 独立部署，无测试结果或历史报告 |

在解压后的发布目录执行下列命令。适用于 Python 3.11+、macOS 或 Linux。安装程序需要准备好的依赖包，离线场地可给 pip 增加 --no-index 和 --find-links 指向本地目录。

```sh
shasum -a 256 -c SHA256SUMS.txt
INSTALL=$(mktemp -d "$HOME/AscendSkills.XXXXXXXX")
for file in S?-ascend-*.zip KnowledgeBase.zip
do
  unzip -q "$file" -d "$INSTALL" || exit 1
done
cd "$INSTALL"
python3 -m venv .venv
. .venv/bin/activate
for skill in ascend-*
do
  if [ -f "$skill/scripts/requirements.txt" ]; then
    python3 -m pip install -r "$skill/scripts/requirements.txt" || exit 1
  fi
done
S0="$INSTALL/ascend-performance-controller/scripts/run.py"
python3 -IB "$S0" -h
```

单装时只解压所选专业包并使用该包的 SKILL.md 和 scripts/run.py。S0 自身和 S9 仅需标准库。S0 单装支持任务与方案管理，执行专业任务要安装对应模块。联合使用时将各 ascend-* 子目录并列放置。知识库可移至单独位置。生成中文图片时若缺字，先指定 ASCEND_FONT 为可读的中文字体文件。每个任务固定输入和工具版本，建议把输入文件保存在只读位置。

## 2　准备任务

在输入目录下，每个一级子目录存一个来源。使用简短、唯一的字母数字名称，可含下划线和短横线。服务表可直接放在根目录。不要复制过去的报告、分析决策或任何授权文件。禁止在输入目录中建立任务。原始服务表与结构化观测同时存在时，一份表对应一份记录集，由 S2 核验。多个表无法唯一配对时先分任务处理。

- 环境支持 inventory 观测包或含 knowledge_match.json 的快照。只有摘要时无法重建完整框架源码。知识库版本与 S9 解析记录应一致。只有静态知识库而无硬件身份证据时不会自行指定设备峰值。
- 服务可用 csv、xlsx、jsonl 或 service 观测包。提供服务、版本、用例、场景、重复编号和耗时等字段。需要阶段拆解时保留同一请求的标识、计时起点、区间和单位。
- Profiling 优先使用 S3 输出的 timeline 和 device 两类数据包，各有 data.json 与 id。也可提供受支持的原始数据库目录。不要直接修改观测包。匹配依赖参与卡集合与源数据库摘要。仅靠目录名不能证明同源。
- 专项结果使用 trial 观测包。事件回放、配对服务、依赖跟踪各有边界。现场数据缺少必要字段时保留未决状态。没有专项实验的任务可提供已有事实并说明无法量化的收益。

在同一终端设置 INPUT 为本次输入目录，JOB 为尚未建立的新目录，然后运行以下命令。知识库可选，省略 --kb 即不重新查库。仅接受厂商核定的理论参数时加 --rated-only。

```sh
python3 -IB "$S0" init "$JOB" --inputs "$INPUT" --kb "$INSTALL/KnowledgeBase" --goal "评估推理性能、瓶颈及剩余优化空间"
python3 -IB "$S0" resume "$JOB"
python3 -IB "$S0" status "$JOB"
```

主控默认联合运行。只处理一段时在 init 增加 --only environment、--only benchmark 或 --only profile。需要演练断点时，在首次 resume 增加 --pause-after lineage，适用于提供 Profiling 的任务。

## 3　Agent 如何接续

让 Agent 阅读 ascend-performance-controller 下的 SKILL.md、protocol.md 和 inquiry.md。运行 resume、读取 todo，逐步填写本任务的 agent 目录。决策文件属于任务材料，无须用户编写。Agent 选择可验证的算子工作量和反例，判断哪些对照适用，说明推断局限并撰写报告。Python 负责证据检索、数值计算、交叉校验和文档生成。只有命令行时，遇到 NEEDS_AGENT 需要引入 Agent 或分析人员。

```sh
python3 -IB "$S0" show "$JOB" inputs
python3 -IB "$S0" show "$JOB" candidates
python3 -IB "$S0" show "$JOB" gaps --section candidates --list
python3 -IB "$S0" show "$JOB" dossier --list
python3 -IB "$S0" show "$JOB" audit --section results
python3 -IB "$S0" show "$JOB" proposals
python3 -IB "$S0" resume "$JOB"
python3 -IB "$S0" check "$JOB"
python3 -IB "$S0" show "$JOB" report
python3 -IB "$S0" show "$JOB" events
```

只查询已生成的阶段。show report 返回 Word 绝对路径及摘要，另加 --section references 可查引用。check 通过表明当前清单、证据、阶段结果和方案状态可核验。交付前还需检查 issues、todo、报告是否存在及各项确认状态。报告中的推理判断、假设和版式仍需阅读核对。

## 4　离线任务的用户确认与恢复

性能测试、Profiling、补采和专项实验分开登记。先列清目的、依据、用例、配置、预热、资源、成本、风险与停止条件，允许用户缩小范围、改参数或拒绝。收到针对具体方案的明确答复后才能记录，无答复保持待确认。本节介绍离线登记。设备任务使用独立的 online 命令，详见 [在线调度](OnlineGuide.md)。记录中的用户答复来源由操作人负责核实。

- 手工方案用 propose JOB 标签 种类 JSON文件 登记。种类为 benchmark、profiling、supplement、experiment。S5 未决的新实验会自动登记，保留 trial- 前缀。
- 使用 show JOB proposals 获取任务内方案摘要。收到明确答复后使用 decide JOB 标签 方案摘要 approve或decline --reference 答复出处，再执行 resume。变更方案需重新确认，旧摘要和跨任务摘要失效。
- PAUSED 时直接 resume。NEEDS_AGENT 时按 todo 补充决策。WAITING_APPROVAL 时可继续已有证据的分析与发布，禁止代替用户同意。PARTIAL 时查看失败分支，避免把不完整报告作为完整验收。BLOCKED 时查缺包、输入或权限。STALE 表示任务输入或安装包变化，保留旧任务并新建任务。
- 中断、超时、单项产物损坏可在相同输入上 resume，保留原文件，用新目录重建受影响阶段。变更数据、安装新包或更新知识库都需要新任务。用 show JOB events 复核实际重跑与复用情况。不得手工改状态、复制授权或用附加脚本拼接证据。

## 5　解释结果

完整请求、截短的 Profiling 窗口和独立核回放分别计算。阶段交叉时按同请求区间并集统计。没有区间时，最长记录仅用于有条件的差额计算。不能把稀疏步骤比例不同的采样窗口按步数放大。工程参考算力单独标示，缺少的参数不自行推算。只有满足同负载、独立正式请求、可比计时和输出等价的服务对照，才可作为请求级收益证据。

## 在开发容器内运行

见 [计算节点与文档主机](ContainerGuide.md)。仅需离线分析时，可先运行 doctor，根据现场依赖选用 Markdown。观测包可以交给另一台已装好文档依赖的主机生成 Word 报告。迁移不会携带授权。
