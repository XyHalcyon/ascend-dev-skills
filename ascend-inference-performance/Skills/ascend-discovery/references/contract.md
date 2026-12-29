# 六包离线交接

运行 Python 3.11 或更高版本。独立安装时只解压所需包，在对应目录执行 python3 -IB scripts/run.py。第三方依赖见 scripts/requirements.txt。S9 仅用标准库。静态库单独解压，不自动搜索项目、历史库或其他安装目录。

## 共同入口

- inspect-input DIR [--kind TYPE] 校验并显示结果类型、摘要、来源和可用字段。
- knowledge verify ROOT 检查静态库。knowledge resolve ROOT --category hardware --name SKU --precision PRECISION --out NEW 查询芯片，模型改用 --category models。可重复 --observed path value。S9 也支持省略 knowledge。发现与现场冲突时保留观测，禁止沿用参考值。轻量记录可查询，S1 深度匹配需有完整来源、结构和快照的 schema 1 库。
- 产出命令前可重复 --context-id FIELD VALUE。字段为 project、model、hardware、environment、deployment、workload、run、request、measurement。只填写已知且适用于整包的标识。多请求数据不能指定单个请求号。标识由调用者声明，无法证明同源。

## 传递对象

data.json 为 observations/1，包含 kind、sources、data 和 meta。meta.contract 为 ascend/1，producer 表示生成包，ids 为声明的范围。id 存储 data.json 原始字节的 SHA-256。新目录写入，离线可只传 data.json 和 id。摘要检查文件完整性，不认证来源。

- S1 discover 输出 inventory。静态分支需由轨迹验证。S2 实机计划需要原始完整目录、checksums.json 和源文件，不能只带两文件。
- S2 analyze 输入可选 --inventory DIR 绑定 S1 摘要。基线表可配 --version BASE --compare NEXT FILE，支持重复 --compare、--sheet、--trim 和重复 --inspect COLUMN。显式指定基准顺序。服务输出 service，样本按用例、场景、负载、重复号配对，seconds 为秒，memory_mb 为 MB。查看 scope、identity.inspection 和 formal_rows。缺显存不补零。小于 20 条时不发布该组 P95。client_stream 保留客户端记录和摘要，缺逐 token 时间不能计算 token 间隔。
- S3 measure 输出 device。S5 observe 输出 trial。S9 resolve --out 输出 observation。查询命中不保证具备同精度单卡峰值和带宽，device_ceiling 为空时检查 ceiling_gaps。
- S1、S2 同时保留旧 result.json、manifest.json 及单项报告。旧版 ascend.evidence/1 的 inventory 和 benchmark 可由下游直接读取。若新旧文件同时存在，身份或数据不一致则拒绝。旧版 observations/1 缺少 meta 时按未知来源处理。

## S3、S4 或 S5 联合调用

```sh
python3 -IB scripts/run.py pool BOOK --use env INVENTORY --use svc SERVICE --use chip DEVICE_INFO --use trace TRACE --use trial TRIAL
python3 -IB scripts/run.py guide BOOK
python3 -IB scripts/run.py focus BOOK svc
python3 -IB scripts/run.py show BOOK svc/overall
```

仅列已有证据。BOOK 是新建 ledger，不能嵌套传给 pool。使用 inputs、relationships、context_check 核对来源。pool --require-same project 等参数要求所有输入均提供相同声明，缺失或冲突均停止。未启用时允许分组查看，不允许把项目相同视为同一次请求。实测卡数取轨迹。静态参考、服务计时、设备窗口和实验局部耗时分别解释。现有证据不足时列明缺口并征求补采意见。

硬件条目的可选 performance.schema=1 独立记录 metrics。每项含 metric、value、unit、operation、level、verified、sku、scope、source_id。算力为 dense_matrix，浮点使用 TFLOPS，整数使用 TOPS。HBM 为 memory，使用十进制 GB/s。单卡范围 per_device。rated 需 verified=true，engineering_reference 需 verified=false。guide 的 watermark 仅用于图形参考线。conflicts 保存其他范围及待核实信息。核定等级依赖资料审核，文件摘要不能证明数值真实性。
