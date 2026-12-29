# 容器静态检查与跨机交接

在安装目录，统一用 python3 -IB ascend-performance-controller/scripts/run.py 作为下面命令的前缀。S0 在计算节点与文档主机需安装同一套版本。不要复制上一任务的批准记录。

## 1　环境与静态配置

- doctor 列出各包、Python 模块与中文字体候选。它只查存在性，成功导入及输出质量需要实际执行核实。
- survey DIR --model-dir MODEL --mapping MAP --start-script SCRIPT --kb KB --precision TYPE --framework NAME=PATH。可重复传框架目录，可指定 --platform-dir PATH。MAP 是本环境已有的管理视图文本。SCRIPT 只做静态读取。模型与硬件匹配结果及已核验的解析包放在 DIR/inputs。未知或混合硬件的身份需要单独核对。禁止将新生成的环境清单冒充历史请求绑定的原始清单。
- survey 与历史观测分开存放。保留每个服务自己的环境摘要并通过 S1 snapshot --baseline 独立比较。没有已校准的物理映射时不要用管理 ID 代替进程号。

## 2　原始数据与分步恢复

prepare STAGE --capture ALIAS DB_ROOT --sidecar ALIAS ORIGINAL --geometry ALIAS DEVICE_ALIAS --packet SERVICE SERVICE_DIR --table SHEET CSV --expect N --jobs N

每个采集使用独立别名。可以组合多组 capture、packet 和 table。packet 接收带 data.json 与 id 的观测包。每张服务表放一份，不要复制同一服务的多份相同记录。涉及对照时 geometry 指定原试验 query.trace 名称，仍要逐项核实来源、设备、形状、精度和工作量。省略时生成 device- 加采集别名。

- DB_ROOT 为一组完整的逐卡数据库及可选时间分段标记。ORIGINAL 用于同源通信补充，按参与卡及源数据库摘要逐项核对。没有附加通信记录可省略 sidecar。不要选择包含多次采集的顶层目录。--expect 为这组采集预计参与的进程数，不从机器卡数推断。参与数不同的采集请分组准备。
- --require ALIAS PATH 可重复使用，按逐卡标签精确检查关键路径。缺失时先核实采集与标签。若路径需重新采集，给出最小方案、原因、预算和限制，等用户确认。未要求特定路径时仅说明实际覆盖范围。
- 任务按只读输入生成独立的阶段目录。成功时看到 READY。遇到中断，在数据、参数、程序版本不变时重新运行同一行命令。已完成的模块复用，未完成的模块重跑。变更输入或参数后另开目录。原始数据库的内容校验需要 I/O 时间。无需重来时直接使用 STAGE/inputs。

## 3　同地分析与跨机器交付

- 计算节点执行 init JOB --inputs STAGE/inputs --kb KB --goal GOAL --markdown。使用 resume JOB，按 protocol.md 查看事实并写入本任务的 Agent 判断。无须在计算节点安装 Word 库。S0 在校验完成后可通过 show JOB report 返回现场 Markdown 位置。
- 需要迁移时执行 pack STAGE FILE.zip。只包含本次观测包、显式选择的服务表和校验索引。没有原始数据库、程序或审批。包中可能含环境信息，仅在获授权的机器间传递。通过独立渠道核对源和目标 SHA-256。目标机执行 unpack NEW_INPUT FILE.zip，校验后以新目录初始化本地任务。压缩包索引提供一致性检查，不验证发布人身份。
- 对同一次分析，在文档主机使用相同输入和版本重新计算。只有双方的候选、事实、复评与决策摘要一致才可使用本次已形成的判断生成 Word。审批记录不得迁移。不会因为有补测建议而自动执行测试。若两份任务代表同一建议，仅汇报一次。
- check JOB 核对交付物与状态。报告生成后还要核对事实来源、排版及单位。仅支持离线分析，服务启动、测试、采集与实验执行均不属于主控可执行命令。
