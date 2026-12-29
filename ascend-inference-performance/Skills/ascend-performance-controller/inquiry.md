> S0 模式仅参考本页字段与分析方法，所有动作经主控 resume 代办。不要直接调用下游程序。

# 离线联合诊断

收到联合复评或证据不足任务时优先阅读此页。每个包只注册自己负责的命令，不需要对方安装在同一路径。以下命令只处理文件。没有用户对本次具体方案的明确授权，禁止运行 replay --approve、申请设备、预热、采集或发起请求。先查已有观测。计划和审核包不是授权凭据。

## S4 从判断出发

1. 先用 space.md 生成 BOOK。已有专项结果可以保留，另传原 trial 给 S5。执行 python scripts/run.py gaps BOOK GAPS。读取 inventory.md、data.json 的 data.candidates 和 data.facts。候选包含缺口线索，不表示都值得测。先按对应分母衡量影响，再衡量证据强度和补测成本。保留本次可用的主机时间线与通信信息，不猜测不存在的标签。dispatch 的 peak_position 从 0 起算，按 labels 映射到实际路径，不能机械当作步号。
2. 针对每个主要判断写出一个可推翻它的解释。优先复算、切片、复用已有对照。执行次数、窗口占比、权重与设备不同会改变结论。若多个问题可以共享一次采集，合并预算。放弃不会改变结论或无法验证身份的实验。仅交付 GAPS 即可交给独立 S5。
3. 框架先追踪最后完成的依赖与主机提交。核对负载不均、流同步、输入未就绪、编译与采集扰动，按相同路径复查，不能把全部空闲当作收益。通信分开比较同组同载荷的到达、传输及首个消费者，缺少共同时钟和调用身份时不定位具体设备。算子按本次核时与调用规模选取，分别处理计算、访存、动态工作量与混合操作。理论差距、独立回放差距、单核替代收益和实际请求节省分开。没有热点、硬件分母或对应请求时明确缺失项。

## S5 独立设计

读取 GAPS 后由 Agent 逐题撰写设计文件，禁止照搬历史项目参数。顶层为 {"gaps":"GAPS/id 的实际值","tests":[...]}。每项字段如下。

- id 唯一。target 为候选键，refs 为事实键数组且包含 target。prior 概述现有判断，missing 写出还缺什么，question、hypothesis、rival 提出问题和可区分的两种解释。
- mode 为 existing 或 propose。priority、method、variable、controls（非空字段对象）、metric、unit、boundary、warmup（独立预热次数）、pairs（配对数或重复数）、accept、reject、stop、risk、cost 必填。明确比较单位、样本代表性、触发路径、质量判定、异常样本处理、停止条件与预算依据。预热不能混入正式样本。重复不足仅作探索。时间用启动、预热、每组请求、采集落盘和离线处理分别估算，未知单列。
- format 按实际证据指定。events 适用于已声明的本地设备计时实验，target 取 Roofline 点，controls 的键需能在 trial.query 中核对，metric=device_ms，unit=ms，boundary=device_event。baseline、candidate 必须是 query.variants 中的两个组名。可选 cost_variant 仅作为独立成本代理，绝不可擅自把其他列当作收益。pairs 适合其他同条件耗时对照，明确 baseline、candidate 且数值越小越好。trace 用于依赖链和重复观测，不强制构造开关。缺少视图时可单独执行 S5 原 inspect、design、observe 进行探索，不虚构 S4 来源。
- python scripts/run.py trial-plan GAPS design.json PLAN 生成 plan.md。先用 python scripts/run.py trial-audit PLAN AUDIT --trial TRIAL 复核已有观测，多个包重复 --trial。对未决项给用户看最小方案、理由、是否足够、需要补充的字段、总耗时、资源和取舍，允许用户修改或取消，调整后重新生成计划并确认。无法执行的实验如实标注，不生成或运行临时适配器。

## 数据与复评

标准输入为 ascend/1 的 trial 包。events 读取原 S5 的 query、environment 和 rows.events，核对设备、形状、原业务时间、精度、声明对照与样本。匹配仅支持局部判断，不证明相同内核。pairs 和 trace 接口用于已形成契约的外部结果，未提供实际执行器。二者 data 须有 question（实验 id）、plan_id（PLAN/id）、warmup、boundary、metric、unit、variable。pairs 的 rows.pairs 各行含 pair、arm、input_id、valid、controls、value，必须两臂、相同输入和控制项。trace 另需顶层 controls，rows.trace 各行含 repeat、valid、path_match、observation_id（原始观测摘要）、locator、values（同口径数值字典）。摘要只作索引，Agent 必须回查来源和依赖。未取得完整观测时不填写校验通过。

S4 执行 python scripts/run.py reassess BOOK AUDIT DRAFT。读取 AUDIT 的 results，对照配对差、中位数之差和反向样本，核算新开销。复用门槛只适用于固定准备成本且差值稳定的假设。Agent 撰写 {"audit":"AUDIT/id 的实际值","items":{"每个实验 id":{"decision":"未决","reasoning":"…","contrary":"…","limit":"…"}}}。支持局部判断、削弱原判断、未决三选一。冲突和无匹配只能未决。needs_review 逐条核验后增加 verified_observations 摘要数组。执行 python scripts/run.py reassess BOOK AUDIT FINAL --judgment judgment.json。保留前后结论和证据。不同样本、不同计时范围不合并，不能直接写入请求收益。一次复评后停止，补测需重新确认。
