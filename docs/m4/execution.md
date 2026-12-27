# M4 执行与复核

本批由 [M3 移交工具](../m3/handoff.md) 管理。产品受验版本 `5b94aed` 与封存版本 `dc1231c` 的工具、Skill、清单相同。使用封存版以便读到两份最终报告。首次计划转录与准备在 `f92864a`。原审阅版本 `a56666a` 到登记时 13 份规格、需求和计划均未修改。只新增执行记录，不改需求或审批范围。

## 独立复核入口

从本批完整 Git 副本根目录运行。安装位置使用本机尚未创建的独立目录。可将管理脚本固定为 M4-01 的受验版本，后续工作与固定副本分开。

```sh
base=$(mktemp -d)
tool="$base/m3"
python3 -I -B -S tools/m4_batch.py install "$tool"
python3 -I -B -S tools/m4_batch.py entry "$tool"
python3 -I -B -S tools/m4_batch.py check "$tool" --task M4-01 --action technical_review
```

`entry` 按首份准备当时的资料核对，`check` 以实际时刻、规格和冻结工具核对当次受托权限。已过期时前者仍可回看，后者应失败。该脚本仅用于核对本批，不生成审批或报告。执行时逐次使用冻结工具的 `mandate-check`，还需 `prepare` 的独立放行。工具漂移先用新目录重新安装。规划或边界变化先另行审阅并重新登记，旧记录不能授权新版本。

## 记录和范围

在同一终端定义以下函数，传入 [单树操作](../m3/work.md) 规定的 JSON。目标仓库与工具隔离。

```sh
manage_loreactor() {
    PYTHONPATH="$tool" python3 -P -B -S -m loreactor work "$@"
}
printf '%s\n' '{"op":"M4-plan"}' | manage_loreactor plan-status
printf '%s\n' '{"op":"M4-delegation"}' | manage_loreactor mandate-status
printf '%s\n' '{"plan":"M4-plan","task":"M4-01"}' | manage_loreactor audit
printf '%s\n' '{"batch":"M4-execution"}' | manage_loreactor issues
```

- `M4-input` 关联已审草案、规格及工具版本。`M4-technical` 中目标 R 编号的 A 条件取自已审规格，其他 R 编号的 scope 只核对执行边界。移交依赖固定的 M3-14 报告。`M4-plan-approval` 保存人类答复的转录。`M4-delegation` 保存原文、期限、操作和任务版本。仅可受托实现、测试和技术复核。范围以逐项规格为准。
- 每次行动前核实权限。输入只取 `needs` 的报告和实际移交，未获准不准备。`<任务>-prepare` 固定条件、上文和时间。`attach` 绑定整件，`observe` 记录实测红绿和提交。在实现前单独封存红灯。`docs/m4/tdd`、`evidence`、`reviews`、`reports` 分别保留用例、实际观察、受托复核和技术结论。
- `issue` 按发现、归属、影响和追加结论登记。`mandate-review` 只适用于实际获准的技术复核。`report` 与 `gate` 分开。`<任务>-report`、`criterion`、`outcome` 和 `retention` 完成后封存入 Git。`audit` 按任务核对准备、实测、附件、问题和实际结果。旧测试只按原件摘要核对。
- 本批不合并，不发布研发分支，不增改业务要求。仅 M4-11 可按单独授权在指定私有测试分支提交最小平台验证材料。最终验收、是否合并和后续批次由项目负责人决定。测试和独立演练中的模拟决定只对本地样本有效。
