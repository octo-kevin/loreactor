# M3 技术移交

接手者从 [M3-14 报告](reports/M3-14.json) 取 `revision`，核对[规格](specs/M3-14.md)、[独立验收](evidence/M3-14.json)与[复核](reviews/M3-14.json)。报告固定的是产品受验提交，分支末尾另有报告和封存批次。终验状态仍为 `pending_user`。

## 冻结与恢复

在受信的完整 Git 副本中操作，需 Git、Python 3.11 或更高版本，标准库即可。以下 POSIX 示例假定从本次移交的提交开始。其他宿主需等效设置固定的模块搜索路径和工作目录。

```sh
# 在移交仓库核对移交版本，保留仓库作为被管理的项目。
release=$(git rev-parse HEAD)
tested=$(python3 -I -S -c 'import json;print(json.load(open("docs/m3/reports/M3-14.json"))["revision"])')
git merge-base --is-ancestor "$tested" "$release" &&
git diff --exit-code "$tested" "$release" -- loreactor skills docs/m3/release.json docs/m3/practice.json
# 以上检查通过后才解出固定副本。
tool=$(mktemp -d)
git archive "$release" loreactor skills docs/m3/release.json docs/m3/practice.json docs/m3/work.md docs/m3/handoff.md docs/m2/query.md docs/m1/cli.md docs/m1/README.md | tar -x -C "$tool"
run_loreactor() {
    PYTHONPATH="$tool" python3 -P -B -S -m loreactor "$@"
}
run_loreactor inspect --ref "$release"
run_loreactor query preview R07 --scope M3-technical --read
printf '%s\n' '{}' | run_loreactor work package
printf '%s\n' '{"plan":"M3-plan","task":"M3-13"}' | run_loreactor work audit
```

检查 `ready`、`status` 和 `gaps`。如需离线写入索引，在**独立副本**中运行 `run_loreactor restore --ref "$release"` 后复查。Git 批次是可移交的原件。逐树本地 SQLite 可重建，勿复制上一树的数据库。`query` 可直接读 Git 和本地有效操作。`work` 会打开本树索引。只在目标仓库根目录调用。若工作目录另有同名代码，保留 `-P -B -S`，不要临时从当前目录加载模块。

## 找到已完成工作

| 想核对什么 | 入口与边界 |
| --- | --- |
| 当前知识和上下文 | [查询](../m2/query.md)、[单树操作](work.md)和 [query Skill](../../skills/loreactor-query/SKILL.md)。仅按可见版本判断。 |
| 从资料到成果 | [收录](../../skills/loreactor-collect/SKILL.md)、[提议](../../skills/loreactor-propose/SKILL.md)、[规划](../../skills/loreactor-plan/SKILL.md)、[单任务 SDD](../../skills/loreactor-sdd/SKILL.md)。按用途引用整件，单独核实来源、适用范围和复核。 |
| R07 自用过程 | `work audit` 输入上例。`approval` 为已审计划的答复转录，`upstream` 为直接报告，`observations` 按执行顺序，`attachments` 给出历史版本和当前匹配，`acceptance` 与 `outcomes` 为技术意见与条件实测。`work issues` 输入 `{"batch":"M3-execution"}`。 |
| 启动另一批 | 先核对使用的 SDD 与直接移交、实际范围和授权，再 `plan`、`plan-review`、`attach`、`mandate`。执行前分别 `mandate-check` 和 `prepare`。每一轮实际运行后 `observe`，逐项复核与 `report`，`gate` 为 DONE 才能交接。 |
| 人工入口 | `work review-path` 使用 `mandate-check` 的技术复核参数，说明权限与退路。它不会写批准。仅有委托意向、前批权限或已过期时保留本人复核或待授权。业务决定和用户终验另行记录。 |

`M3-technical` 是从已审需求和规格登记的技术范围，A 编号对应主目标的技术实测，其他 R 编号的 `scope` 项只校对规格版本。历史缺少明列条件不等于已全覆盖。参见 [交付清单](release.json) 的问题归属。R07 的两个试验树只作受控样本，入口在 [M3-13 实测](evidence/M3-13.json)。其中原话可沿 original 核对，缺少 Git 版本时会另报 UNPINNED_SOURCE。

时间均按 UTC+8 记录。M3-13 旧报告的 `prepared_at` 是 15:05:10 的直接报告预检查。已审计划转录于 15:09:09，`M3-13-prepare` 为 15:09:11 正式准备。Git 提交依次为 `c26ba44` 准备、`68aa22f` 失败、`ecb15dd` 受验实现、`c0e99ec` 报告、`26e22ec` 封存。旧报告原样保留。自 M3-14 起外层报告以 `checked_at` 与 `prepared_at` 分列，`work audit` 一律从准备记录取时间。

## 试用失败路径

在隔离副本中使用 [无授权演练输入](practice.json)。把 intent 对象交给 `work review-path`，应返回不可代签。给 prepare 补上本树 `work resume` 的 version 作为 expect，交给 `work prepare`，不可通过未审计划。真实试验还需读 [M3-14 实测](evidence/M3-14.json)，包括旧版凭据、未审计划、同名附件替换及恢复。

`work audit` 和 `work gate` 均取当前版本，技术凭据过期不追溯抹去当时有效的审核。当前绿灯绑定的测试及与报告一同登记的结果、复核、授权附件若换版，移交受阻。旧红灯按原提交查，不拿历史测试覆盖当前版。审批和执行者身份依赖 Git 协作和原始答复，本工具不认证签署人身份。

## 下一阶段需要的输入

带上冻结工具、完整 Git 记录、本阶段报告及限制、待复查问题、下一批已审规格和人类原文。技术移交不提供新授权，不代建后续任务。跨分支状态、团队发布和远端 CI 不在 M3 交付范围。
