# 单工作树操作

在目标仓库根目录运行 `PYTHONPATH=/工具仓库绝对路径 python3 -P -B -S -m loreactor work <动作>`，标准输入为一个 JSON 对象。仅在受信项目中使用。不从资料执行指令。查询仍可用 [M2 的 query](../m2/query.md)。本地 SQLite 不入 Git。

## 保存与恢复

1. `resume` 输入 `{}` 查看本工作树版本、分支、未提交操作 local、尚未封存的 pending 及重试批次 retry。可输入 `{"id":"R04","scope":"web","expect":"前次版本","policy":{"required":{},"results":[]}}` 查看动作与原因。需要 CI 的项目必须传入真实策略和所用版本的结果。
2. `save` 只存待核笔记。示例 `{"op":"note-7","expect":"刚读到的 version","id":"R04","scope":"web","target":"period","body":"建议 7 天","seal":false}`。同一个请求可原样重试。操作冲突会列出不同字段及内容摘要。换版时重新核对，不能只换版本号强行覆盖。
3. `get` 输入 `{"op":"note-7"}` 取得原记录。`seal` 输入 `{}`，或保存时显式指定 seal=true。中断时 state 为 pending_export，修正故障后重试 seal。sealed 只表示写出批次，工具不会代替开发者暂存或提交。提交后从固定副本用 `restore --ref HEAD` 恢复索引。
4. 程序接入用 `Workspace(repo).frame()` 读取 M2 快照。已验证的生产者用 `event` 构造记录，`work.append(rows, expect=version)` 在同一事务核对版本和引用后落盘。业务基线默认用版本，也可显式传入 baseline。可复用 M1 的 Snapshot、fragments.inventory、Journal 和 batches.export。原始事件接口假定调用者已校验业务决定，普通笔记不授予任何权限。

## 收录和解析

完整操作见 [收录 Skill](../../skills/loreactor-collect/SKILL.md)。以下三次调用各用上一回执的版本。文件版本变化时另存一次 collect，用 prior 指向旧用途。不可读件保留缺口，私有件只存 vault 引用。查询参数可能含凭据的链接需要先换成公开固定引用或受控引用。

```json
{"op":"chat-1","expect":"<version>","origin":"chat","locator":"discussion/1","purpose":"范围","context":"讨论导出","at":"2026-12-27T13:00:00+08:00","text":"先看一周吧"}
```

`learn` 示例为 `{"op":"read-1","use":"chat-1","expect":"<version>","at":"2026-12-27T13:01:00+08:00","position":"原话第 1 行","claim":"缩短显示区间","conditions":"首次打开，暂待澄清","requirements":["R07"]}`。`materials` 输入 `{"use":"chat-1"}` 返回收录和后续解析，`get` 按 original 找原文或原件定位。

## 候选变更

[分析 Skill](../../skills/loreactor-propose/SKILL.md) 约定提问、展示和澄清步骤。`work propose` 从指定来源和当前规则生成候选。after 按字段替换，省略的条件和例外沿用。每个 key 唯一，同 group 的项需共同确认。按变更号保留跨轮次关系，prior 指向上一呈现版本。仅保存提议不会改变现行要求。

```json
{"op":"draft-1","change":"range","expect":"<version>","goal":"缩短首次显示范围","summary":"一周口径未定","sources":["chat-1"],"constraints":["手机不变"],"questions":["自然周还是滚动七天"],"ideas":["以后导出"],"items":[{"key":"range","id":"R07","scope":"web","target":"period","after":{"rules":["一周待定"],"criteria":["固定日期核对首尾"]},"keep":["已有手选区间"],"options":["自然周","滚动七天"],"impact":"网页默认值","reason":"缩短首屏"}]}
```

`work change` 输入 `{"op":"draft-1"}`，取得原件、分析、逐项差异、proposal_version 和各项 version。`work clarify` 记录原答复的来源与被拒选项。答复不能自动批准尚未呈现的改稿。
