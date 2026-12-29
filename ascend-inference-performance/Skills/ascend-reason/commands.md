# 离线工具

Python 3.11+，需要时在隔离环境安装 scripts/requirements.txt 。以下以 R 为本包 scripts/run.py 的绝对路径，运行 python3 -IB "$R" 子命令，参数细节查 -h。输出路径必须尚不存在。输入和分析决策保存在用户工作目录，勿写回安装包。不要加载历史稿件、旧分析参数或构造中间适配程序。

## S3 专用
- scan DIR [--rank ID] [--find 子串] [--min-ms 数值]，读取单次采集下的设备 SQLite .db。需要 OVERLAP_ANALYSIS、枚举、TASK、COMPUTE_TASK_INFO 和 STRING_IDS。通信明细从同目录 communication.json 补充。
- measure DIR OUT [--expect 卡数] [--jobs 进程数]。--event 别名 事件后缀 可重复，--origin 别名 标记唯一原点。按实际后缀选择，不可猜测。--timeline 别名... 分割互斥事件及其间隔。或 --cycle 重复事件 终止事件或end，--cost-edge 内层事件可指定算子归属。--cut 事件/序号/start 事件/序号/end last_busy 等定义阶段切点，序号从零开始。可用 事件/gap/容差毫秒/start 或 end，检查选择依据。--earliest 别名 只用于已核实的多候选情况。
- --motif 起始通信类型 组名 终止通信类型 组名 验证重复通信序列。--barrier 阶段序号 通信类型 组名 工作算子 需 --aligned 表示时钟可比，并须提供 --clock-basis 说明。--probe 算子名... 提取可用比例计数。没有匹配就保留未知。主机事件不是设备完成标记。

## S5 专用
- inspect INPUT --pick '通配符'，observe INPUT OUT --pick '通配符' --view 类型，--skip 可排除文件。支持目录、单文件、tar 中明确选定的 JSON、JSONL、CSV、文本。rows 可 --by 字段...，存储最少列。不要导入个人数据、口令或用户内容。
- steps --index 请求 --rank 秩 --step 步 --by 分支字段... --value 时间 --leader 主秩 --expect 卡数。matrix --by 因子字段... --group 重复组 --rank 秩 --world 卡数列 --value 时长。events --start 起 --stop 止 --name 名 --label 标签 [--nested 事件数组] 输入纳秒，输出秒。tokens --index 请求 --start 起 --stop 止 --token-times 数组 保留输入单位。requests --entry 入口 --warm 预热编号，适用于同钟 start_ns/end_ns/i 和 name/ns/kind 点事件。tuples 用于签名元组、次数、均值文本。
- runs OUT --control 负载字段... --outcome 结果字段... --use requests 原始请求rows目录 --use paths 步记录目录 --use spans 事件目录 [--use extra 其他事件目录] --leader 主秩文件后缀 [--count 请求总步数字段] [--readout 名 事件 标签或*] [--switch 名 事件]，要求相同父目录和请求序号加点号的文件名前缀。有输出侧 extra 时校验同一请求只对应一条输出记录。output_end_s 是该输出记录原点相对主记录原点的偏移加最后事件结束时刻。时钟不同不得用它折算请求。多条候选须先选定唯一关联，不能由末条覆盖前条。任意其他记录直接 pool，避免强行关联。

## 所有包
- pair OUT 文件... --key 样本列 --metric 指标列... --unit 指标列 单位 [--group 分组列...] [--filter 字段 值]，每个指标均声明单位。支持 CSV、XLSX。按 ID 和所有分组列严格配对。两个文件按提供次序计算后减前，降幅用前者作分母。
- pool BOOK --use 名 OUT 可多次。可选 --catalog 知识根 --item 名 精确条目名，须校验来源及适用范围。--period 设备名 组名 1,2,3 按一基步序号。--mix 设备名 请求集合名 案例UID '标签:hits:事件别名:yes,标签:count:算子名:no;...' 每轴须唯一命中，分号区分轴，与原始步骤的字段顺序完全一致。首步保留，其他按同类均值重加权。此结果固定采集规模。--contrast 名 请求集合名 前UID 后UID 读数名 校验字段 开关名。--match 名 回放数据名 按 op/shape/dtype/layout 字符串与设备或 tuples 关联，回放须有 device_ms,n。未匹配不得借用其他形状。
- show BOOK --keys 列出入口，show BOOK 路径... [--keys] [--limit 字符数]。issue 和 verify 参见 review.md。产物格式 observations/1，data.json 和 id 一起传递。脚本只读显式输入，报告需要中文字体，必要时设置 ASCEND_FONT 和 ASCEND_MATH。


## 发现与反证工具
- discover DIR [--rank 秩] [--find 关键词] [--limit 行数] [--minimum-ms 门槛]。加 --cycle 外层重复标记后缀 下一阶段后缀或end 显示窗口内主机、通信组、核调用向量。只发现候选，--cycle 在 measure 中改传 --event 声明的别名。measure 的 --cut 可用 iteration_start iteration_end body_start body_end last_busy。仅算子证据时直接 measure。可用不同阶段视图重复查询同一采集，不相加。--motif 与 --barrier 均使用 discover 输出的归一化通信类型。时钟不同步勿用 --aligned。
- design INPUT --pick '通配符' [--skip '排除模式'] [--peek 字段...] 汇总文件内和文件间基数。runs 的 --control 填请求原始行内必有的输入或输出规模字段，--outcome 只列测量和输出校验字段；其余所有字段自动参与比对，包括嵌套元数据。--switch 名 事件 检查标签变化，--presence 名 事件 检查出现与否。区分“缺失采集”和“已关闭”。--use paths 的 steps 仅应含正式轮，requests 可以包含预热。events --nested 指向事件列表。若文件夹含调试副本或失败组，用 --skip。先单独 pool 一次，再 brief 查看 cases 的 uid 和 screen，确认方向后在新 pool 中 --contrast 或 --mix，不可用数组下标替代 UID。--mix 可按互补的同一个计数 yes/no 组合做轴，缺失证据拒绝。步表可用数组下标显示，但先核实 uid 与字段。
- columns 文件... 看原始工作簿表名和字段，pair 可用 --trim 分隔符 去掉名称后缀，必须检查是否一对一。pool 可加 --delta 别名 设备名/groups/组名 设备名/groups/组名 或用 设备名/iterations/零基序号，输出后减前、通信和抵消比例、算子增量以及按基期均时拆分的次数和单次效应。调用以起点计，跨界残片不可外推。brief BOOK [源名...] [--limit N] 看各阶段负载、主项、路径、匹配回放和反例。设备的 spread、shapes/算子名、ranks/序号/host、timing、groups、barriers、iterations 用 show 下钻。steps.body_calls 指主体区间起始调用数，steps.count 用于跨步重加权，属于外层 cost-edge 分区。计算分段、步骤和核累计均为 ms，events 为秒，steps 沿用输入列单位。

## 深入检查
- focus BOOK [源别名...] 列出问题键、证据路径和观测摘要。用 show BOOK 路径 --limit 4000 查看原始精度。索引除 --period 从 1 开始外，用 show 观察实际键。--aligned 要求同一可靠时钟基础和参与者一致，discover 的 shared host metadata 是辅助检查。
- 在 spread/阶段序号/imbalances 按卡间极差列所有调用数不同的算子，含按次数分组的 ids、ms（核时）、per_call、compute、exposed。截断核会影响均时。sync_candidates 列出该阶段调用不超过 128 次且所有卡消息签名及次序一致的完整通信组，arrival_proxy_ms 为各次最晚到达减平均到达的和，start_span_ms 和 end_span_ms 为平均极差。候选组是否构成串行同步点须结合代码与时间线判断。用 measure 多次 --barrier 阶段序号 类型 组名 算子名，每段一个，确认同步前该操作的工作量。barriers/阶段序号/groups 内 wait 为选中通信的累计调用时长，ms_per_sync 为每次均值，均非纯等待时间。高频流另查每步 family。
- --delta 差额的 traffic/通信类型 含 matched、delta、wait_fraction 及 arrivals_complete。matched 检查未截断、次数、链路量和每样本消息序列类别，不能证明所有运行条件相同。wait_fraction 为等待增量除以累计调用时长增量，可负可大于一，只有等待明细充分且时间变化显著时才解读。arrival 只对共同参与的消息有效。
- 多次有客户端时间戳的独立请求复测，各次单独 observe 所在目录 --pick 请求文件模式 --pick 事件文件模式 --view requests --entry 实际入口名 --warm 排除的请求编号 --by 控制字段... （如步数和嵌套输出规格）。事件匹配同钟，排除并发歧义。pool 时 --use 别名 观测目录 逐个载入，另加 --repeat 聚合名 别名甲,别名乙,别名丙。聚合名/cohorts/原请求序号 有初始等待 initial、此前已有结束事件的次数 prior_end、入口后 after_entry、墙钟 wall、客户端 reported。一个目录只放一轮计时，跨轮次 --by 与序号必须匹配。选择代表请求时还须核对负载和进入状态，勿自动认定最后一次就是稳态。

联合运行顺序示例（每个命令都带 python3 -IB 和相应包的 scripts/run.py 前缀）
1. S3 discover，scan，measure。针对多阶段，关系明确时尽量选 --cycle 加 --motif，无法确认重复签名时说明限制。--cut 可以混合 iteration_start iteration_end、别名/0/start 和 last_busy。调查每段出现的同步组，再根据需要加入 --barrier 重测原始文件，不必上机。
2. S5 design，observe，runs。实际分支与计时表用 --view steps --by 字段... --value 主机每步耗时列。用另一份独立流上步耗时视图做交叉检验。events 视图与 requests 视图针对不同数据结构。前者读跨度，后者用于分析有客户端起止时间以及内部起止点的额外复测。不同记录不能按目录顺序关联。
3. S4 columns，pair，pool，brief，focus，show，lint，publish，verify。基础账本与正式账本分别写出，后者可同时传 --use、--period、--delta、--match、--mix、--contrast、--repeat 和 --catalog。重建账本变更摘要后重新核对判断。每个来源的真实字段用 show 获取，不能用示意字段名猜测。

## 时间点和测算单位
- 通信族的 covered 按同组所有卡和所有步的时间加权，等于 1 − 总暴露时长 / 总通信并集时长。covered_unweighted 是有效样本各自覆盖率的算术均值，仅描述典型卡步，不能用于总时间分解。covered_samples 排除通信并集时长为零的样本。区间并集全为零时无比例。使用 network 展示不同调用、等待、传输、覆盖率与暴露的差异，检查两项增量加总能否解释暴露变化。按先改时长、再改覆盖率的顺序分解，含两者的交互项归到覆盖率变化，不能据此确认因果。到达偏差需有匹配的时钟、事件和负载。
- discover DIR --prefix-ms 回看毫秒数 --rank 卡号 --limit 数量 查设备前已完成的主机阶段。跨度用 discover 得到的外层入口确定。measure 带 --origin 后每张卡还会自动记录 ranks/序号/timing/prefix_tasks 的最长 24 个完整主机事件。对照 symbol、start_ms、end_ms 和 ms。一次逻辑准备可能跨多个不重叠事件，跨版要从同一逻辑输入算到同一输出就绪，不能只比同名函数。--aligned 后 opening/通信类型 可核对同一消息最晚到达的卡和其余卡持续时间。
- --cut iteration_start edge_序号 iteration_end 下一事件/0/start last_busy 可按实际观察到的步序号将大阶段再分开。edge_序号 来自 --cycle，0 为第一个周期起点。阶段应相邻、无重叠。--motif 有多个匹配时查每个 groups/组名 或 iterations/下标 的 origin_sensitivity_ms/avg、hi，表示最早与最晚有效签名起点的跨度；shortest_span_ms 是按最晚可行起点重算的平均主体长度。累计量可能对边界敏感。
- 每个 --barrier 形成 barriers/阶段序号。group_proxy_ms 对每次同步按调用量组，取最晚组均值减全卡平均后累计；ideal_ms 取最晚单卡减全卡平均后累计，含组内波动。heavy_minus_light_ms 为每轮重组与轻组的平均到达差，sign_agreement 为重组确实晚到的次数，rounds 为总轮数。只有分组稳定且明确为前置负载时才用前者估算重分工。两种估算相互包含。
- --delta 别名 在不同来源之间 relation 为 between，同一来源内部为 within。traffic/类型/ 下的 matched 要配合负载身份判断。exposure_ms 是该族独立归集的暴露差，含并发，exposure_fraction 用后一个主体作分母。exclusive_ms 是互斥分摊后的对应差。coverage_only_ms 是固定后者墙钟、恢复前者覆盖率的理想差额。wait_over_body 是逐次等待增量除后者主体。恢复历史暴露、恢复重叠率、减少调用等待是不同假设，不能叠加。可用 show BOOK 同时查看若干别名/traffic，后接 --limit 5000。

## 边界、计时和同负载变体

1. S3 两套边界。--cycle 使用调用最外层定位分支；再用 --cost-edge 共同首段事件别名 --cost-stop 下游事件别名 切算子成本（每周期均出现一次的首个共享块，结束取首个实际下游工作入口）。--cut cost_0 cost_分支起点序号 下游别名/gap/容差毫秒/start 下游别名/gap/容差毫秒/end last_busy 可分别识别进入核心执行、算法切换、下游加载间隙、解码或后处理、末核后。时间线 --cut 的间隙选择要求主机下游入口附近存在主导空档，用 show 查各卡 bounds、host 和 timing，核实容差并说明。保留外层入口和核心执行两种切法的差额。ranks/序号/timing/tail_tasks 提供最后一个核之后的主机活动，嵌套的同一工作只能计一次。--motif 的 origin_sensitivity_ms 包含签名循环移位的所有可行起点，主统计取最早。
2. --mix 保留与真实分支顺序完全一致的最长可保留前缀；必须保证每种待外推路径在剩余采集仍有观测。设备名/weight_terms/fixed_steps、counts、terms/fixed/算子类型、terms/path:路径值/算子类型 分别是保留步数、外推次数、固定毫秒、每个代表步毫秒。组名带冒号的路径先用 let 命名再插入文字。groups/组名/by_shape/算子名 用 shape 匹配输入，counts/lo、hi、avg 为包含未调用的卡和步在内的次数。区分主体与整层归属。
3. S5 受控矩阵按 --view matrix --by 复合键列 --group 重复组列 --rank 秩列 --world 参与数列 --value 时长列。若键按分隔符连接负载和实现且最后一段为实现名，S4 的 pool 追加 --sweep 结果名 矩阵源名 参与数 分隔符 基准实现名。按参与数隔离，同负载同组取最慢卡后取组间中位数。使用 show BOOK 结果名/rows_by_work 和 --limit 核对全量变体。values 是原始单位，savings 是相对指定基准的正向节省，direction 给出了同组改善的次数。回放、事件用时和业务核时是不同实验。不要把跨测试绝对时间当成调用替换收益。
4. 每个 --delta 的 traffic/通信族 新增 increment_from_wall_ms 和 increment_from_overlap_ms。令 W 为通信区间并集时长、c 为覆盖率，前后量分别下标 a 和 b。暴露增量严格分解成 (Wb−Wa)×(1−ca) 和 Wb×(ca−cb)。这两项是同一个通信族的数学拆分，不能重复计入整步，也不能直接归因。要分析对齐只参考等待增量，传输和等待总差不能全算作对齐空间。

## 深入核对重复任务、模型模块和张量签名

- S3 新增 `nest 采集目录 输出目录 --parent 唯一父事件后缀 [--find 子事件包含词] [--limit 候选条数]`。对每一个出现分工差的重复阶段使用。先 scan --find 找每次同步前、代表整轮计算的上层分发函数（不是模型主入口，也不是单个算子），核对父事件次数是否等于同步次数。nest 会列出按平均含子调用时长排序的子调用，统计每一轮、每张卡的完整包含次数，默认每个父区间不允许嵌套重叠。查询仅匹配该父事件同一线程的记录，若原数据无全局线程信息，thread_bound 为假，需要降级解释。出现多个后缀命中改用更完整名称。如要查另一层，选择其子调用作为下一次 parent。
- S4 pool 用 --use 新别名 输出目录。show BOOK 新别名/candidates/序号 查 symbol、counts（卡×轮）、rank_totals、per_round（每轮所有卡合计）、stable（各卡跨轮次数固定）、asymmetric（卡间不等）。与分配代码、同步信号、设备核调用数核对，排除循环嵌套、合批和多次执行后再判断任务数。配合 focus 的 别名.units 做 address。不能用单个核的计数最大公约数推断真实任务数。多个子函数可能嵌套，含子调用时间不可相加。
- S3 的输出精度由原始表按执行类型、输入形状与精度、布局归集。用 S4 show BOOK 设备别名/shapes/算子名/序号 核对 dtype、layout、outputs 的 shape、dtype、layout、n。--match 的每项 signature 与 samples/别名/outputs 显示匹配输入和输出证据。原始输入没有输出时显示空列表或空字段，明确按几字节假设。相同输入形状不能证明相同权重、输出类型、掩码或同一个实现。
- S5 的 runs 与 S4 的 --contrast 对同一对照列出 levels、local_difference/指标/hi（最慢参与者）、median 和 response_difference/指标。差额均为基准减变体。核对量纲及方向后，再分开计算局部变化、整次请求实测变化、其余部分合计变化，后者在计时嵌套不明确时只能作关联差。若局部与请求方向相反，查同请求其他阶段是否也变化。未经重复与控制不得把相除结果称为已测传导效率。

## 从短采集换算形状调用数

- `pool --mix` 后用 show BOOK 设备名/shape_projection/实际算子类型。按核时归属的切点，先锁定固定项 retained，再用各路径同一输入形状、精度、布局的每步次数 per_path 乘剩余步数 counts 得到预计整次调用数 expected。observed 为原始短窗次数。对不上时检查前后额外调用、起点和动态形状。在 --match 的每个 samples/源名 下也有 projection 和 outputs。estimated 数值仅支持原张量规模，不能替代短、长视频或不同上下文的核耗时。每项都检查实际工作模块。
- 补充的原始形状表可用 S5 observe --view tuples，然后和其他观测一起 --use 及 --match。若只知道另一批输入的形状次数，检查相同卡数、步数、分支、块数和该形状在短窗的实际调用数，结合模型代码和完整请求真实分支次数推导同规格的预期调用数。缺逐步采集时必须表明相同调度假设。可给每次调用的单位敏感性，严禁拿长输入每步耗时套入短请求。没有证据支持同一假设的规模分别保留局部值。
- 每个采集 alias/host_keys 为 HOST_INFO 的匿名摘要集合，host_keys_complete 说明覆盖是否完整。只可说明记录中主机身份是否匹配，不能证明时钟或软件相同。先检查不同版本、不同场景的摘要交集。独立回放若无同源标识，必须逐类说清是否缺节点确认，不能默认为同机。
