# 综合分析

在 scripts/run.py 后加 semantics LEDGER OUT 从 pool 的 device 记录生成候选。人工核实真实工作量、输入顺序、掩码与算子含义后，调用 roofline，按声明的操作类型用 --gemm、--dense、--batched、--grouped_query。缺少硬件分母时保留业务数据，不估计缺失值。用 space 汇总，按 inquiry.md 进行可选复评。

synthesis BOOK DOSSIER [--feedback ASSESSMENT] [--model MODEL_JSON] 创建事实包。可选复评结果必须与 BOOK 绑定。服务端记录若有 observed.intervals_ms，逐项包含 request_id（与原行一致）、clock=service、phase、start 和 end（距请求开始毫秒），按区间并集去重。只有相对阶段耗时时仅提供单项条件差额。设备窗按路径次数乘以均时闭合。修改决策后使用新目录。再次运行 synthesis BOOK OUT 并保留相同选项，增加 --review REVIEW_JSON，最后 synthesis-check OUT。参数文件格式见 [决策字段](fields.md)。这些步骤均可独立调用，无需安装 S0。
