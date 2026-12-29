- 可选 model.json 为 {"book":"book 的 id","scenarios":{"唯一名称":{"request":"服务别名.model序号","phase":"实测 phase_ms 的键","reduction":0.0,"overhead_ms":0.0,"basis":"解释比例及成本输入依据"}}}。仅当实际可说明假设来源时填写。禁止以短窗平均步时替代全量请求。敏感性和局部实测分开。
- **最后** 读取 DOSSIER 的 data.json，复制 sources 整个对象到 review.json 的 bindings（不要用 dossier id）。该文件格式见下。每条 refs 为准确事实键，kind 只能选实测、推断、条件测算、证据不足。条件测算同时写 assumption 和 formula。必须有 scope、summary；有时间线必须有 framework、communication、operator；可选 hardware、request 用于有对应数据的报告。新增可复算数字需明示基准和适用范围，避免无意义的数据堆叠。报告会自动生成路径表、图、硬件点、请求模型、实验复评，不要整段重复这些信息。每个维度明确解释关键证据和替代解释，避免以算力差额承诺收益。

```json
{"bindings":{"book":"…","feedback":"…"},"title":"…","findings":[{"axis":"scope","kind":"实测","title":"…","text":"…","refs":["…"]}],"options":[{"name":"优化点","scope":"适用条件","basis":"未量化","benefit":"收益范围或缺证原因","risk":"风险","refs":["…"]}],"limits":"重要限制"}
```

options 的 basis 选局部实测、条件测算（需 formula）、未量化、请求实测（需已核验同条件请求对照）。无充分依据可以不列。按 synthesis.md 发布和检查。每份交付需说明适用范围，若门待确认，交付离线报告并向用户列出问题，保持门状态。

