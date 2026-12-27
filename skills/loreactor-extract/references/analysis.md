# 单次片段分析 · analysis/1

先用 `python3 -B -m loreactor fragments --ref HEAD` 获取固定提交、文件版本、片段 ID 和上下文。逐个查看相应原文与上级条件。按原件中的不同含义拆出知识，避免仅因出现编号便建立关系。可在多个片段重复引用同一知识 ID，知识本体在本次输入内只声明一次。

将下例中的提交和片段 ID 换成实际值，用 `python3 -B -m loreactor analyze --ref <提交> < input.json` 核对。仅能描述输入版本当时已知的事实。

```json
{
  "commit": "<完整提交>",
  "actor": "analysis-session",
  "knowledge": [
    {"id":"review","target":"plan.approval","scope":"project","conditions":"实施前","exceptions":[],"claim":"人审阅计划和任务边界","role":"rule","requirements":["R03"]}
  ],
  "items": [
    {"fragment":"<职责原文>","disposition":"extract","reason":"明确实施条件","importance":"critical","points":["review"],"questions":["还有哪些权限边界需要补充？"]}
  ]
}
```

- 去向为 `extract`、`link`、`reference`、`none`、`pending` 或 `dispute`。记录理由。重要性为 `critical`、`reference` 或 `unknown`。未知、争议、未读或未解决问题保持可见。
- 知识的 `role` 可为 rule、reference、proposal、temporary、script、quote、observation、inference。限时决定写明条件。`value` 是可比较的明确取值。`depends` 指向当前依赖，`display` 只展示。缺需求归属时留空数组并填写 `ownership_gap`。
- 可附 `quote` 校验整段。对话另附 `message` 对象，含原消息 `id`、`topic` 和可逐字查到的 `quote`。来源由固定片段反查。私有材料只保留允许共享的引用。
- 整章免提取在 `chapters` 中给出标题 `heading`、包括标题的全体 `members` 和 `reason`。复查前 `review` 为空。复查后填独立主体 `actor`、`commit`、`heading`、核过的 `members` 和 `reason`。保留子项的具体分歧。
- 缺片段时清单保留待分析，错版、悬空链接或伪造批准字段会被拒绝。`recorded` 表示已有记录，`complete` 只表示结构上的处理完成，`approved` 始终为假。不得凭一次分析宣称语义已复查。
