# S0 在线调度

所有命令从 S0 的 scripts/run.py 进入。建议 Python 3.11 或以上。每种执行阶段均有独立的确认、执行和验收记录。S1 和 S9 只做源码、脚本和设备管理信息检查，不执行模型代码。业务与采集任务复用 S2 和 S3 各自的采集器，专项使用 S5 内置执行器。始终保留用户给定的服务脚本及用例，禁止替换为临时程序。

## 准备输入

使用同级独立安装的专业包和独立知识库。先执行 doctor。向用户核实当前环境、服务脚本、性能测试用例及参数、采集用例及参数、设备范围和时间预算。已有明确参数时复用。以下为不可直接执行的结构示意。

```json
{
  "goal":"评估实际推理瓶颈及剩余空间",
  "framework":["vllm=/现场源码目录/vllm"],
  "precision":"BF16",
  "benchmark":"性能测试原生规格.json",
  "profiling":"采集原生规格.json"
}
```

benchmark 和 profiling 至少提供一项。相对路径以所在 JSON 文件为基准，各自遵守 S2、S3 原生规格。支持可选的 platform_dir、cases（指定正式样本 ID 列表）和 profile_budget（覆盖采集预算）。每条服务给出本地 model_dir、start_script、target 和用例路由。要求 exclusive 为 true、串行执行且有独立工作目录。部署键相同要求模型、脚本、端口和服务配置一致。S0 重新生成 S1、任务缓存与授权，旧任务的状态和审批不会生效。不要在配置中存放密码。

```sh
C="$PWD/ascend-performance-controller/scripts/run.py"
python3 -IB "$C" doctor
python3 -IB "$C" online diagnose
python3 -IB "$C" online init "$JOB" "$SPEC" --kb "$KB"
python3 -IB "$C" online plan "$JOB" benchmark
python3 -IB "$C" online review "$JOB" benchmark
python3 -IB "$C" online status "$JOB"
```

### 设备访问检查

在拟执行任务的容器内运行 `online diagnose`。该操作只查询管理接口，既不启动服务也不使用审批。返回 MAPPING_AVAILABLE 只说明容器可读取设备映射。正式执行前仍需核对健康状态、排他使用、部署和授权。返回 BLOCKED 时退出码为 2。

若返回 DEVICE_IN_USE（-8020），即使宿主机没有显示计算进程，也可能有其他容器持有设备。按[昇腾设备占用排查说明](https://www.hiascend.com/document/caselibrary/detail/topic_0000002238354198)，S0 在有权限时读取 /proc/uda/namespace_node。namespace_candidates 仅列出可能的持有方。用宿主机上的 root_tgid 对应进程、cgroup 和容器 ID 复核。same_numbered_nodes 仅表示驱动设备编号与设备文件编号相同，不推断逻辑卡与物理卡的映射。记录缺失时不能推断空闲。

等待所属任务正常释放，禁止停止其他容器、重置设备或放宽隔离。可用 `online diagnose --wait-seconds 180` 在限定时间内每 30 秒检查一次，仅对占用错误重查，最长 900 秒，单次查询超时 20 秒。设备恢复后只返回诊断结果。其他异常先检查管理工具、驱动挂载、设备权限和映射格式。

online init 使用管理接口查询实时映射和健康。出现映射访问错误时，使用 online status JOB 读取阻断时的快照，当前状态用 online diagnose 重查。需要预览时在另一新目录运行同一初始化命令并加 --preview-map 指定已有映射。预览不能授权或执行。初始化受阻后另建实时任务，重新核对正式方案。若已审批任务在执行前管理查询受阻，检查 online check JOB 和授权有效性，确认未发生执行尝试后才能继续。已消费的任务禁止重新提交。

## 用户确认和恢复

先把 review 内容与当前摘要给用户，说明实际执行顺序、设备、预热、用例、预算及风险。等待用户对该阶段明确同意、调整或拒绝。调整后使用新方案并复核全部变化。禁止用测试标识替代真实答复，不要向本地状态写入虚构确认。记录由 Agent 根据会话执行，软件不验证聊天身份。每条用户确认只覆盖所列阶段和对应方案。

```sh
python3 -IB "$C" online decide "$JOB" "$PHASE" "$DIGEST" approve --reference "$USER_REPLY_REF"
python3 -IB "$C" online execute "$JOB" "$PHASE" "$DIGEST"
python3 -IB "$C" online check "$JOB"
```

PHASE 每次只能是 benchmark、profiling 或 experiment。DIGEST 是 online review 的 S0 摘要。若拒绝，改用 decline，停止该阶段。确认有效期 24 小时。二次提交、文件变化、未确认、设备忙或占用不明都不能启动。相同容器内的 S0 任务共用执行锁。审批完成不会自动发起负载。断线时先查状态、进程和原生执行日志，不要重发 execute。online recover JOB PHASE 只核验已经结束且证据完备的结果。未完成的工作保留原始文件，经用户重新确认后在新任务执行。不要清理其他服务。

## 采集与分析

性能测试后重新运行 online plan JOB profiling，使用有效的性能交接记录。确认独立预热、关键分支预期、采集窗口、导出预算及停止规则。重新展示并独立等待用户确认。服务预热由各原生程序完成。性能测试关闭采集，Profiling 输出仅作为设备分析。采集入口当前支持具备逐卡标记和已知控制接口的异步视频服务，无法验证的流式采集保留阻断原因。禁止仅靠服务耗时猜测设备路径。

```sh
python3 -IB "$C" online analyze "$JOB" --jobs 2 --markdown
python3 -IB "$C" online check "$JOB"
```

有 Word 依赖时，第一次分析省略 --markdown。缺少文档依赖时用 Markdown。分析每次只读取已验收数据，原始库首次解析后按证据版本复用。只复核已有数据时，预览任务可加 --from-stage 指向已有 S0 prepare 的完整目录。返回 task 为实际的分析目录，按 [分析协议](../Skills/ascend-performance-controller/protocol.md) 通过 show 和 agent 目录提供本次判断，重复执行 online analyze，直至 report 和 verify 完成。补测待确认期间仍可交付初步报告。可对 status.json 中的 stage 使用 S0 pack 跨机器传递原始观测。审批不会随之转移。

## 专项实验和复评

根据 gaps 在 agent/design.json 描述可证伪问题及控制项，运行 online analyze 后检查 audit。仅对确有证据缺口且状态 pending 的 propose 问题提出补测。当前能执行的设备专项为 S5 的同形状二维投影布局对照。其余问题只生成方案，需完善专用采集接口，不能自动推测答案。

```sh
python3 -IB "$C" online plan "$JOB" experiment --tests "$QUESTION"
python3 -IB "$C" online review "$JOB" experiment
```

同一轨迹同一算子的多个形状可按累计核时排序一起列出，须逐形状匹配实际分析点。仅选择满足 S5 条件的前 1～8 个形状。格式 events、基线 transpose_view、候选 contiguous、额外成本 copy、预热 4 轮、正式 12 对。controls 给出实际 trace、operator 及 copy 值 weight_transpose_into_preallocated。实验使用合成张量，在逻辑卡 0 运行，需控制设备独占。方案确认后使用同一套 decide 和 execute 命令。再运行 online analyze，进入独立复评目录，原分析保留。审查 trial-audit，重写 judgment.json 和 review.json。拒绝把局部核时、未验证的复制开销或理论峰值差额折算为服务收益。
