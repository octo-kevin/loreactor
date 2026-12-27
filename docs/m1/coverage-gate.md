# 接管检查与兼容

在同一工作树按 [接管流程](cli.md) 保存 replay、baseline 的 reconcile 结果，记录其 review。再按 [覆盖历史](coverage-history.md) 和 [独立复查](../../skills/loreactor-review/SKILL.md) 保存历史步骤、单版分析输入、冻结观察和逐项核对。核对清单见 [定位说明](coverage-findings.md)。

1. 给 `python3 -B -S -m loreactor coverage-attach` 输入 JSON。`review` 指原接管比较的 ID，`history` 指历史覆盖末步 ID，`note` 是 analyze 的原始输入，`audit` 含 blind 和 answers。缺复查时可先填 null 并保存阻塞。`relations` 可选。
2. 补件时传 `supersedes` 指向前次覆盖记录。原件升级先复刻新版本。正式业务冲突继承旧 ID，仍走 `decide` 和 `recheck`；技术复查不得假冒业务决定。新记录只消除已补的证据缺口。
3. 明确核准单个用途时另给 `grants` 数组。每项包括 point、owner、scope、version（知识的规范 JSON 摘要），以及含 type=human、by、source、quote 的 confirmation。只核准指定版本与用途。未给时所有关联仍待核准。
4. `export` 后暂存相应批次。用 `check --staged` 或 `check --ref <提交>` 核对实际 Git 输入。通过后 `render --ref <提交> --output <独立目录>` 可加 `--checked <检查输出文件>`。缺件或争议返回非零，旧入口保持原状。
5. 历史批次仅用 `check --legacy --ref <旧提交>` 重现 check/2。默认 check/3 和渲染都需覆盖证据。仅有 check/2 的记录不得当作新版验收。

附带的人工决定样本只用于隔离验收。Git 协作方仍须核对确认来源是否真实。
