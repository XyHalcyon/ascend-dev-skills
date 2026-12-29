# 实机采集规则

服务、设备、用例与授权均由使用者指定。未经确认仅生成方案。测试和 Profiling 的计划、确认记录和执行目录互相独立。新方案必须重新确认。所有命令由当前 Skill 安装目录运行，报告放在外部工作目录。

## 环境与用例

可复用 S1 的整套清单，或用本包内置命令独立生成。每种部署或脚本分别执行。runtime 指向任务目录，task.db 只用于框架缓存和性能测试进度，与 S9 定义库分开。实机用 --probe，离线声明用一个或多个 --soc 实际型号。仅确认真实设备与服务空闲后安排任务。

```sh
python3 scripts/run.py discover --mode empty --probe --model-dir "$MODEL" --framework "vllm=$SRC" --start-script "$START" --runtime-dir "$DB" --output "$INV"
```

优先使用用户提供的启动脚本、服务名、测试集和采集集。无用例时根据实际请求模板或框架接口构造候选，提交用户选择。未核实接口、时间、磁盘、显存及设备归属前不执行。配置文件中的路径相对于配置文件所在目录。下例为异步音视频接口示意，参数不能直接套用到其他部署。

```json
{
 "protocol":"async_video","version":"release-a","runtime":"runtime",
 "benchmark":"cases.json","profile":"capture.json","steps":20,
 "fields":{"fps":24,"width":640,"height":360},
 "services":{"main":{"s1":"inventory","target":"http://127.0.0.1:8000","start_script":"launch.sh","ranks":[0,1],"default":true}},
 "budgets":{"benchmark":{"startup":600,"seconds":1800,"disk_mb":256,"reserve_mb":512,"timeout":300},"profile":{"startup":600,"seconds":1800,"disk_mb":4096,"reserve_mb":1024,"timeout":300}},
 "warmup":{"benchmark":{"min_runs":2,"max_runs":3,"window":2,"relative_spread":0.15},"profile":{"min_runs":2,"max_runs":3,"window":2,"relative_spread":0.15}}
}
```

视频清单可用 {"samples":[{"id":"demo","scenario":"text","prompt":"湖面","output_seconds":5}]}。有参考素材时还需 assets 文件清单、素材摘要、样本中的 asset_id 与顺序。多服务时用各服务的 scenarios 显式分配。chat 或 completion 的测试输入按接口填写 id、scenario 和 payload。独立 Profiling 明确说明 authorization_basis 或指定 benchmark_handoff。两者均不替代执行确认。

## 生成方案和暂停点

```sh
python3 scripts/run.py plan "$SPEC" "$PLAN"
python3 scripts/run.py status "$PLAN"
python3 scripts/run.py inspect "$PLAN"
```

向用户展示 Review.md、计划标识、用例与实际输入规模、预热、关键路径、预计预算、采集窗口、设备占用、阻塞项。性能测试采用服务级预热。Profiling 每个采集任务单独预热。预热不稳定、条件漂移、设备冲突、预算不足或 blocker 未消除时停止。用户可以调整方案。

确认后才可单独运行下列命令。CONFIRMATION 应为该次用户授权的可追溯引用，PLAN_ID 为当前计划摘要。程序只核对绑定和引用，不验证确认人的身份。

```sh
python3 scripts/run.py run "$PLAN" --approve "$PLAN_ID" --user-confirmation "$CONFIRMATION"
```

只支持已实现的本机回环服务协议和串行请求。视频需要 requests、ffprobe 和服务端相应依赖。通用流式接口没有经过验证的逐卡 Profiling 控制时会阻止实机采集。可改为离线解析已获授权的导出文件。禁止用客户端计时证明设备算子路径。
