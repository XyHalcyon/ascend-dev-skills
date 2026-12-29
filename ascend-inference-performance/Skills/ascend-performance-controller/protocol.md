# 主控与 Agent 协作

所有命令前缀为 python3 -IB /安装目录/ascend-performance-controller/scripts/run.py。S0 以同级目录发现六个专业包，按绝对路径调用独立 CLI，依赖装入同一 Python 环境。每次只处理一个任务目录。请勿修改任务状态文件。命令 show JOB STEP 返回阶段 id、sources 和 values，可用 --list 列键、--keys 指定若干键。show JOB inputs 列输入摘要；show JOB input-别名 --keys query 读取本次 trial 的试验参数。命令输出可通过 jq 或 Python 单行只读查询筛选，不允许另写适配程序。

## 顺序与决策格式

- show JOB gaps --section candidates --list 列出 S5 能引用的目标，去掉 --list 或增加 --keys 键名 可查看每个目标的缺口。show JOB gaps 默认列事实，事实键并非全部都能作为试验目标。show JOB report 提供 Word 路径和摘要。可通过 --section review、facts、references 或 index 查正文依据。show JOB audit --section results 查看复核项。

- resume JOB [--pause-after STEP]。首次可在 lineage 后停，重新 resume 无需该参数。inspect 状态使用 status JOB。每步路径由 JOB/state.json 的 steps[STEP].location 记录。允许在独立新建的 JOB/agent/ 添加以下纯 JSON 文件。任何领域判断均从本次事实提出，不能用同名文件复用旧分析。
- 如果出现 candidates，show JOB candidates。依据核名、语义、布局、维度选择有依据的计算方法。形状可行不保证运算语义正确。gemm 是二维乘法，batched 为等批次矩阵乘，dense、grouped_query 仅作完整矩形 BHSD 主乘加参考。排除不支持的算子并解释原因。写 operations.json 为 {"candidates":"该阶段id","reason":"为何匹配以及限制","top":3,"select":[["轨迹别名","实际类型","候选方法"]]}。没有适用项给空数组。resume 后查看 show JOB dossier --list，注意 dossier 的 sources 与各自阶段 id 的区别。
- 读取 book 和 gaps。按需查看 dossier --keys 具体事实。每个窗口预算 budget 按相同角色分组，不能与服务请求直接换算。dispatch_ms 位置从 0 起算，核对 labels。ops.top 各列依次为算子、每卡每次核累计毫秒、非通信核占比、调用数。同载荷 .vs. 的方向是右减左，peer 覆盖率不足不归因给具体设备。service 中 model 行的 residual 只是差额，single_duration_conditional 只减去原记录中最长的一个组件，不能认作完整阶段分解。输入未对齐不推断用户提速比例。
- 如有专项实验，先复核已有结果。设计一份 design.json，按 [实验格式](inquiry.md) 原样填写。顶层 gaps 用 show JOB gaps 返回的 id。events 的 target 必须是实际测量点键（如 roof.point…），从本次 trial 的 query 核实变量、预热及配对次数，不能用 .trial 键作 target。按匹配形状分别复核，按证据判断是否需要补测。没有可复核的实验可写 skip.json，内容为 {"reason":"实际原因"}。不要同时用 design 和 skip。
- 补测用 mode=propose。每项需要独立范围和成本。适合查链路时 format=trace。resume 后 show JOB audit，按 inquiry.md 写 judgment.json，顶层 audit 为该次 audit 的 id，items 覆盖全部未决及已匹配项。未决项只能写未决。resume 后反馈进入 dossier。不得自行确认。若不需要补采，不刻意编造方案。
- 可选 model.json 为 {"book":"book 的 id","scenarios":{"唯一名称":{"request":"服务别名.model序号","phase":"实测 phase_ms 的键","reduction":0.0,"overhead_ms":0.0,"basis":"解释比例及成本输入依据"}}}。仅当实际可说明假设来源时填写。禁止以短窗平均步时替代全量请求。敏感性和局部实测分开。
- **最后** show JOB dossier --list，复制 sources 整个对象到 review.json 的 bindings（不要用 dossier id）。该文件格式见下。每条 refs 为准确事实键，kind 只能选实测、推断、条件测算、证据不足。条件测算同时写 assumption 和 formula。必须有 scope、summary；有时间线必须有 framework、communication、operator；可选 hardware、request 用于有对应数据的报告。新增可复算数字需明示基准和适用范围，避免无意义的数据堆叠。报告会自动生成路径表、图、硬件点、请求模型、实验复评，不要整段重复这些信息。每个维度明确解释关键证据和替代解释，避免以算力差额承诺收益。

```json
{"bindings":{"book":"…","feedback":"…"},"title":"…","findings":[{"axis":"scope","kind":"实测","title":"…","text":"…","refs":["…"]}],"options":[{"name":"优化点","scope":"适用条件","basis":"未量化","benefit":"收益范围或缺证原因","risk":"风险","refs":["…"]}],"limits":"重要限制"}
```

options 的 basis 选局部实测、条件测算（需 formula）、未量化、请求实测（需已核验同条件请求对照）。无充分依据可以不列。resume JOB 后 check JOB。每份交付需说明适用范围，若门待确认，交付离线报告并向用户列出问题，保持门状态。

## 离线确认、恢复与故障

现场执行另见 [在线操作](Online.md)。离线确认只能用于记录分析决定。

- show JOB proposals 列出各个方案的详情、摘要与确认状态。show JOB events 查询运行记录。仅有环境快照时，主控提示缺少性能数据。只想核验配置可使用 --only environment。未复核专项实验时允许查看中间事实，正式报告须等设计和复评完成或明确写出跳过理由。等待外部授权时仍须检查 todo，完成所有可离线处理的判断。
- 观察包名、设备记录与执行路径可能采用不同别名。通过 dossier 中的 lineage 映射交叉核对，报告内使用相应的采集名称。每个算力图中的点是输入形状对应的主运算参考，不以类型名或形状本身断定实际工作量。若已有数据只够建立敏感性模型，可以使用每净节省一秒影响多少百分点的方式，不假设未知的优化比例。

- propose JOB 标签 种类 文件。种类为 benchmark、profiling、supplement、experiment。文件为包含 scope、resources、cases、budget、risk、stop、environment 的对象。写清设备、版本、具体用例、预热、采集边界和成本。Agent 设计的未决试验由系统自动登记 trial- 前缀。不得在用户同意前改变状态。每种操作单独授权。decide JOB 标签 方案摘要 approve或decline --reference 用户明确答复的来源 仅记录决定，不执行。旧方案、过期摘要、跨任务授权都不可用。确认记录不是可移植的凭证。用户拒绝则保留限制且不再为同一计划请求批准。
- WAITING_APPROVAL 可继续离线报告，不能发起设备操作。不要为了让任务显示 COMPLETED 而伪造确认。拒绝后 resume 刷新交付。方案变更需新摘要。测试确认机制仅可在隔离副本检验错误摘要或无授权时的拒绝行为。
- 损坏的阶段产物会在 resume 重算，未变化的阶段复用。输入、工具或知识库变化后原任务标为 STALE，须以新任务重新核验。缺包或证据失败可见 BLOCKED、PARTIAL，继续利用其他证据。若只提供离线输入，禁止连接远端。
