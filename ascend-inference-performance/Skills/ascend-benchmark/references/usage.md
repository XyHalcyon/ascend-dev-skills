# 性能测试与统计

已采集的数据直接离线分析。实机流程和配置样例见 [采集规则](collection.md)。

```sh
python3 scripts/run.py analyze "$INPUT" "$OUT" --measurement "$GROUP"
```

INPUT 可为完成的本包测试方案目录、已核验的合并摘要、execution/handoff.json、工作簿、服务 CSV、JSON 或流式 JSONL。多工作簿放在单独目录，project.json 或 --project 配置文件指定 service_versions 文件名到版本的映射及 versions 数组。单个工作簿可用 --version 指定版本。

最小配对输入如下。

```json
{"versions":["base","next"],"rows":[
 {"version":"base","scenario":"text","case":"q1","workload":"128in-32out","seconds":1.2},
 {"version":"next","scenario":"text","case":"q1","workload":"128in-32out","seconds":1.1}
]}
```

重复运行需给 replicate。标明 warmup、quality、memory_mb 和 scope。多版本须按基线在前的顺序给 versions。不混合服务端和客户端计时。流式记录每行有 run、id、ok、start_s、first_s、last_s、end_s、input_tokens、output_tokens，时间戳同源同单位。完成的流式测试优先用方案目录或 accepted/streams.jsonl 保留 token 时间。

只读复核用 audit PLAN 或 summary PLAN。部分结果用 audit PLAN --completed-only。只有明确要求更正本次任务状态时才运行 reconcile PLAN --runtime-dir DIR --plan-id ID。

跨版本工作簿可以直接指定，不需要配置文件。--inventory 只记录本次分析引用的环境。比较不同节点时显式检查来源字段。

```sh
python3 -IB scripts/run.py analyze BASE.xlsx NEW_OUT --version base --compare next NEXT.xlsx --inventory INVENTORY --sheet SHEET --inspect NODE
```
