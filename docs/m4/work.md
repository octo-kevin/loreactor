# 多分支操作

在目标 Git 仓库根目录运行 `PYTHONPATH=/固定工具根目录 python3 -P -B -S -m loreactor`，下文省略此前缀。JSON 输入走标准输入。工作树本地操作和已提交历史分开。见 [M3 单树操作](../m3/work.md)。

## 空项目和分支接续

1. 在空 Git 仓库调用 `project init`。工具仅建 `.loreactor/project.json`、批次入口和忽略的本地索引。已有文档时返回 `intake_required`，按 [M1 接管](../m1/README.md) 处理，不推断内容已获准。
2. 首次提交之前就能 `work collect` 收录对话和外部件，按 [单树流程](../m3/work.md) 取版本并封存。仓库文件还没有 Git 版本时会明确保留未读状态，提交后用 prior 补录。自行审阅和提交项目标记、选定的批次及资料，工具不代为提交。
3. 在检出的版本运行 `project open`。project 标识项目，worktree、branch、commit 区分所见范围。已存在批次的老项目沿用 Git 根提交身份。只在当前树恢复当前提交的已核对记录，重复运行可复用。未确认的内容不会转成决定。
4. 切换或更名前执行 `project before-switch`。safe 为 false 时先按 remedy 保护原操作。未提交的记录可查 local，其他分支遗留的记录可查 held。已误改名时先在同一树恢复原分支和基线，再封存、提交、改名。工具不替你移动引用。回到原分支后重新 open。
5. 发现缺片、规则不兼容、失去归属的批次或损坏的 SQLite 时保留整个原树和本地库，在另一完整副本核对 Git 批次并恢复。Git 无法恢复仅存在本地库中的操作，不能用空库强行覆盖。
