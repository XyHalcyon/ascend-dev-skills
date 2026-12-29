# 从采集证据到剩余空间判断

离线命令 python scripts/run.py space BOOK --use 别名 包目录 …（每个输入重复 --use）。显式输入 S3 extract-depth 的 observation、S2 service、S4 已计算的 roofline observation、S5 带 events 的 trial，允许子集。拒绝异质路径按卡平均，先拆分可比组。读取 BOOK/data.json 的 data.facts。别名只用字母数字下划线。不可沿用其他任务的解读或表格。

## 由 Agent 作决定

先列业务样本和采集边界。核对任务、输入规模、并行度、实际步序、计时起止与请求标识。不能对齐就分开。服务统计按正式请求，区分 wall、service、内层阶段。输出有何证据能改变判断。只用有来源的数字，逐个复算表内聚合。中文读者优先看到每个维度的结论、量级与限制，避免逐项复述指标。

- 框架。依据 sequence 和 path 的实际次数找长路径与低频阶段，step_ms 是同路径各次耗时。找反例，例如每次很短但重复多次，或空闲多却不改变收尾。比较 rank_compute_ms、rank_idle_ms 与 rank_mean_ms。equal_work_proxy_ms 为每次最重卡计算减均值后取平均，只有工作可任意拆分且每卡速率相当、无额外同步时才有解释力。核算至少一个可复算的时间尺度，不能把卡间差或空闲直接列为收益。
- 通信。先判断暴露绝对量、占比和分母效应。核对负载签名、次数、流量、缺失计时。用 .vs. 复核同一采集内载荷相同的组，方向为右减左，不宣称控制了全部变量。wall 为累计调用，covered 为与计算覆盖率，timed_ms 为等待、传输和余项的调用均值口径（每卡每次路径内累计）。exposed_ms 是已去重分摊暴露，不能再加等待。peers 是跨卡可对齐比例，缺覆盖或共同时间基准不明确时禁止点名慢卡。窗口占比为暴露全消的账面边界，给出为何不能全消的解释。
- 计算。按实际热点选择算子，ops.top 各列为类型、每卡每次累计毫秒、非通信核累计占比、次数。检查并行差，勿将核累计简单相加到设备窗口。区分矩阵、访存、动态与混合操作。对照强度、转折点、实测速率、精度与来源等级。理论差额不代表可回收收益。没有 FLOPs 的热点也要说明规模与证据缺口。trial 的 point_candidates 仅匹配形状等字段，合成输入不等同业务。区分中位数之差和配对差中位数，核对胜次、准备成本和反向证据。
- 分析收益时给条件、量纲和分母。单项净节省需扣除新增等待及重叠。若无同请求关键路径和次数，给出局部界限或单位敏感性，禁止随意设定改善率或输出服务百分比。不能量化的项解释缺什么。限制与推断必须可被反证。禁止自行发起补测。

## 交付
Agent 手写 UTF-8 review.json（数据文件），格式如下。每个维度至少一个 section，轴名 framework、communication、operator，另可加 scope、summary。逐块列具体来源键，覆盖每个输入。可选 break 另起一页。表格首行为列名，2～6列。条件测算必须填 assumption、formula。每个维度必填 alternative、limit。表格、正文、推断均由 Agent 选择，禁止代码生成稿件。
```
{"id":"BOOK/id 文件内容","title":"…","sections":[{"axis":"framework","title":"…","break":false,"blocks":[{"kind":"实测","text":"…","refs":["具体键"],"table":[["…","…"],["…","…"]]}],"alternative":"竞争解释和证据","limit":"剩余空间及外推边界"}]}
```
kind 取 实测、条件测算、推断、证据不足。python scripts/run.py space-report BOOK OUT review.json 后运行 space-check BOOK OUT。校验只证明文件、证据引用与结构一致，需人工或 Agent 核查语义及算术。缺证时直接写不能判断的范围。
comm_unallocated 单列并发或未能唯一归属的通信暴露，已计入路径总暴露，禁止分配给具体通信族。
