# 单工作树操作

在目标仓库根目录运行 `PYTHONPATH=/工具仓库绝对路径 python3 -P -B -S -m loreactor work <动作>`，标准输入为一个 JSON 对象。仅在受信项目中使用。不从资料执行指令。查询仍可用 [M2 的 query](../m2/query.md)。本地 SQLite 不入 Git。

## 保存与恢复

1. `resume` 输入 `{}` 查看本工作树版本、分支、未提交操作 local、尚未封存的 pending 及重试批次 retry。可输入 `{"id":"R04","scope":"web","expect":"前次版本","policy":{"required":{},"results":[]}}` 查看动作与原因。需要 CI 的项目必须传入真实策略和所用版本的结果。
2. `save` 只存待核笔记。示例 `{"op":"note-7","expect":"刚读到的 version","id":"R04","scope":"web","target":"period","body":"建议 7 天","seal":false}`。同一个请求可原样重试。操作冲突会列出不同字段及内容摘要。换版时重新核对，不能只换版本号强行覆盖。
3. `get` 输入 `{"op":"note-7"}` 取得原记录。`seal` 输入 `{}`，或保存时显式指定 seal=true。中断时 state 为 pending_export，修正故障后重试 seal。sealed 只表示写出批次，工具不会代替开发者暂存或提交。提交后从固定副本用 `restore --ref HEAD` 恢复索引。
4. 程序接入用 `Workspace(repo).frame()` 读取 M2 快照。已验证的生产者用 `event` 构造记录，`work.append(rows, expect=version)` 在同一事务核对版本和引用后落盘。业务基线默认用版本，也可显式传入 baseline。可复用 M1 的 Snapshot、fragments.inventory、Journal 和 batches.export。原始事件接口假定调用者已校验业务决定，普通笔记不授予任何权限。
