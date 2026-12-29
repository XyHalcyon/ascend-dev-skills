# Agent 审阅约定

只使用本次 show 查到的字段。先读 evidence ID 和原始事实，决定要发表的结论及反证。逐行向 issue BOOK OUT 的标准输入提供文本，首行 evidence 空格加本次 ID。严禁把其他数据集的审阅文件换 ID 重放。下面为语法示意，不是结论模板。

    let latency [x/overall/duration]
    check [latency/values/0/n]>0
    claim sample~measured~[latency/values/0/n]>0~记录有效样本量~过滤后总体可能变化~仅本组样本
    use sample
    title 请求测量
    h1 样本范围
    p 本组包含 {[latency/values/0/n]} 次请求。

路径以 / 分割，列表从零起，* 映射全部成员，键内斜杠写 ~1。支持 +-*/、比较、and/or、mean、median、len、sum、min、max、abs、ceil。let 必须引用事实。条件假设用 assume 别名 数值 理由，引用须绑定 scenario。数字用 {表达式:.2f} 或 {表达式:.1%}，表图复用同一变量。不可写执行代码。

跨组对照用 panel 变量名 N 组路径1 组路径2 ...。等价于 show BOOK 组路径1 组路径2 ... --leaders N。各组取实际核时前 N 名，合并为同一列集合，面板中 [变量名/0/selected/名称] 为第一组某项的实际耗时。observed 列出原有条目，仅在确认采集完整时可把缺项当作零。remainder 为计算区间减各项之和，concurrent 为真时严禁堆叠。没有超出也不证明核之间绝无重叠。

每个 claim 使用六段，依次为标识、measured/inference/scenario/open、可复算的布尔判断、公开证据说明、替代解释、适用范围。用 use 后接一个或多个标识切换作用域。每个设备记录至少 cover 记录名 weighted或ranked 0 处置依据，有加权视图优先。检查前列及反例。布尔条件应针对方向与边界，避免恒真。校验不替代语义复核。

排版用 title、h1、h2、h3、p、note、page（下一标题前分页）。table 或 plot 后跟一行 JSON。数值位置用 "=表达式" 或 "@路径"。示意如下。

    table {"head":["记录","次数"],"rows":[["有效","{[latency/values/0/n]}"]],"width":[2,1]}
    plot {"type":"versions","args":[[["均值",["=[latency/values/0/avg]"]],["范围上端",["=[latency/values/0/hi]"]]],["当前"],"秒"],"caption":"请求时间"}

表格可加 header_rows 与 merge（起行起列终行终列，含表头）。图形均按输入顺序，编号自动生成。选用适合当前数据的图，缺少依据时删图。

- versions 分组条形，pipeline 流程卡片，ranks 传设备对象和阶段名，partition 传分组序号二维数组，prefix 只用于可靠原点。色块宽度累计，不表示先后。
- paths 传场景、各类累计秒数、衔接秒数的三元组列表，再传标签、步数、总项名。breakdown 为场景、阶段、毫秒向量的三元组列表及标签，通信另加 true。ranking 传场景、口径、排名列表的三元组列表，单图一到两个面板。
- roof_groups 传对象列表、峰值、GB/s、算力单位。对象含 family、intensity、effective_T。replay 传对象列表、峰值、单位，对象含 group、name、business、replay。formula 传标题和公式的二元组列表，下标用下划线。request_mix 传场景与秒数数组的二元组列表、标签、突出项索引。
- 仅有合理依据才用 proposal 方向~措施~节省秒表达式~请求基准表达式~依据~限制~适用条件，再用 priorities 五个以 ~ 分隔的表头。条件测算与实测分开，不同分母分别输出，不强求排序。

执行 verify BOOK OUT 会复算事实、检查文件和插图。另审阅 report.md、report.docx 的措辞与图形。保留 decisions.txt 及 review.json 供审计，同一证据可复算。它们不属于知识库，也不是跨项目配置。

带原点的 ranks 图可选 highlight 数组，内容按顺序为通信类型键和图例文字。只将首段中该类型的首次通信暴露单列，其余通信同步扣除该区间。

当有足够依据评价实施复杂度时，在同一组所有 proposal 的限制段使用 难度|风险。此时换算量和适用前提并入第 3 列，第 4、5 列为难度、风险。难度必须说明判断依据。
