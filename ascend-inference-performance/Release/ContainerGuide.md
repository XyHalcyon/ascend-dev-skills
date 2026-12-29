# 计算节点与文档主机

本版在七个独立 Skill 中加入原始采集准备、静态部署核对、跨机器传递与无 Word 依赖的现场报告。解压方式见 [安装与独立调用](README.md)。所有示例都采用独立新工作目录，先用 doctor 核对依赖。计算节点在不启动服务的情况下可以完成本版的全部离线工作。

在安装根目录设置以下变量。INPUT 为本次数据目录，WORK 和 LOCAL 是分别在两台机器上建立的空工作目录。DB 是只含本次参与进程数据库的根目录，ORIGINAL 是对应的原始通信导出，服务表和观测包需要属于同批试验。MODEL、MAP、START、PRECISION 与 FRAMEWORK 请使用现场实际取值。FRAMEWORK 采用包名等号源码路径格式，多个框架可重复使用 --framework。

```sh
C="$PWD/ascend-performance-controller/scripts/run.py"
KB="$PWD/KnowledgeBase"
python3 -IB "$C" doctor
python3 -IB "$C" survey "$WORK/check" --model-dir "$MODEL" --mapping "$MAP" --start-script "$START" --precision "$PRECISION" --framework "$FRAMEWORK" --kb "$KB"
python3 -IB "$C" prepare "$WORK/stage" --capture sample "$DB" --sidecar sample "$ORIGINAL" --expect "$RANKS" --jobs 2 --packet env "$INVENTORY" --packet hardware "$DEVICE" --packet service "$SERVICE" --table sheet "$TABLE"
python3 -IB "$C" init "$WORK/job" --inputs "$WORK/stage/inputs" --kb "$KB" --goal '评估当前负载的主要瓶颈和优化空间' --markdown
python3 -IB "$C" resume "$WORK/job"
```

已有 service 包若声明绑定的环境，必须使用对应原始 inventory 包。新采集的部署摘要只用于对照，不能取代服务原始身份。按情况增加 --packet、--capture、--sidecar 或 --require。若已有整理好的数据，可从 init 开始。按主控 SKILL.md 的说明完成本次证据选择和复评，运行 check 并查看 show JOB report。将准备好的观测交给文档主机时执行以下命令。

```sh
python3 -IB "$C" pack "$WORK/stage" "$WORK/observations.zip"
```

核对传输包摘要后，在安装相同版本的文档主机运行以下命令。

```sh
C="$PWD/ascend-performance-controller/scripts/run.py"
python3 -IB "$C" unpack "$LOCAL/input" "$LOCAL/observations.zip"
python3 -IB "$C" init "$LOCAL/job" --inputs "$LOCAL/input" --kb "$PWD/KnowledgeBase" --goal '评估当前负载的主要瓶颈和优化空间'
python3 -IB "$C" resume "$LOCAL/job"
```

在两边逐项核对候选、事实及复评摘要。只对同一任务中完全一致的证据使用相同的分析判断。不复制任务状态和授权。事先不可假定主机依赖、CPU 架构或目录名称相同。完整的参数定义见 S0 包内 FieldGuide.md。本文只介绍静态检查和离线交接。设备调度请参阅 [在线调度](OnlineGuide.md)。

## 本版各包的独立入口

| 包 | 入口命令 | 适用问题 |
|---|---|---|
| S1 | snapshot INVENTORY OUT --baseline PREVIOUS | 当前与采集时的模型、启动脚本、版本、映射有无变化 |
| S2 | reconcile-offline SERVICE OUT --compare TABLE_PACKET --inventory INVENTORY | 正式请求的来源、重复数及计时范围能否对上 |
| S3 | coverage TRACE OUT --expect COUNT --require PATH | 关键路径和逐卡时长是否完整 |
| S4 | space、synthesis、synthesis-check | 窗口热点、首个与后续样本、模型及图表复核 |
| S5 | trial-plan、trial-audit | 配对结果是否对个别样本或额外复制成本敏感 |
| S9 | attest KB RECORD OUT --inventory INVENTORY | 与静态库同名的设备参数是否仍然可信 |

每条独立命令由相应模块的 python3 -IB scripts/run.py 调用。仅有命令行环境时仍需 Agent 或分析人员提供领域判断。
