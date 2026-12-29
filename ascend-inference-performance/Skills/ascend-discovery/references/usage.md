# 环境与模型识别

用户提供模型目录、启动脚本、可访问的框架和芯片标识。限定在 vllm、vllm-ascend、vllm-omni。框架按现场源码或 --installed 识别，可重复指定 --framework。

```sh
python3 scripts/run.py discover --mode empty --soc "$SKU" --model-dir "$MODEL" --framework "vllm=$SRC" --runtime-dir "$DB" --output "$OUT"
python3 scripts/run.py understand "$SRC"
python3 scripts/run.py graph "$SRC"
```

默认无内置库。使用独立基础包时传 --knowledge-dir "$BUILTIN" --mode standard。empty 和 standard 使用新的任务目录。框架缓存保留在本地 task.db。增量验证时选择原任务目录和新输出目录，传 --mode reuse 并提供相同基础包，或用 --without-builtin 复用无基础包的任务缓存。要匹配脚本须加 --start-script "$START"。现场硬件探测用 --probe 替换 --soc，probe 子命令单独输出环境。

核对 discovery.json、model_architecture.json、hardware_profile.json、framework_changes.json、execution_paths.json、checksums.json。全部结果交给 S2/S3 时保留整个目录。名称相似不能当作版本命中。观察到的配置、代码路径候选与实际运行证据分开描述。
