# M2 查询与新会话移交

## 在隔离副本重现

[版本清单](query-handoff.json) 固定封存提交、规则、三个直接输入、Skill 和两类检查配置。其 commit 属于接管副本。实际工具版和验收结果由 [M2-10 报告](reports/M2-10.json) 固定。复制品需有完整历史，不能只复制当前 Markdown 或从原工作树挪用 SQLite。

在受验工具根目录执行下面的命令。第一条创建临时副本并在其中复现正反样本。后两条演示如何在另备的空目录下取得当前依据。避免在资料仓库中加载它自带的旧版模块。

```sh
python3 -B -S docs/m2/acceptance/query_trial.py --archive /root/projects/loreactor-audits/20261227-m16/fixed
export PYTHONPATH="$PWD"
git clone --no-local /root/projects/loreactor-audits/20261227-m16/fixed "$EMPTY_COPY"
cd "$EMPTY_COPY"
python3 -P -B -S -m loreactor restore --ref HEAD
python3 -P -B -S -m loreactor query context R04 --purpose analyze
python3 -P -B -S -m loreactor query context R07 --purpose review
printf '%s\n' '{"required":{"ci":"gate/1"},"results":[]}' | python3 -P -B -S -m loreactor query eligibility R04 --checks -
```

EMPTY_COPY 由调用方指定为尚未使用的绝对路径。restore 是可选的本地恢复，重复执行新增数应为零。完整查询从 [query](query.md) 和 [查询 Skill](../../skills/loreactor-query/SKILL.md) 开始。先固定 snapshot，再按词或编号 lookup，按用途 context。后续用 --expect 同版取数。查原件与差异用 trace 和 diff，查当前工作及关联用 activity 和 impact，按实际检查配置使用 eligibility。只读查询不写业务决定。

## M3 使用边界

- 用 `loreactor.query_handoff.verify(packet, tool_root)` 核对版本清单。M3 的实际放行另外检查 M2-10 报告。仅在隔离副本调用 `sample`，它会按原提交恢复本地索引。
- 写入工具沿用 `loreactor.journal.Journal`、`loreactor.batches.export` 与 `loreactor.restore.restore_ref`。业务引用和具体存储操作分开。refs 要指向真实操作，fact- 开头的查询投影可通过 depends 表达语义引用，按其原件和版本定位。当前查询从本工作树补入尚未提交的操作，固定 --ref 不叠加。
- 传入额外检查时，调用方负责确定实际需要哪些检查及来源。未启用 CI 的本地样本与已启用但结果缺失的样本必须分开。允许启动验收不能证明交付合格。开发与复核仍需任务报告和有效授权。

## 发现的问题及后续核查

| 编号 | 复现与证据 | 当前处理及后续影响 |
| --- | --- | --- |
| M2-I01 | 3e0508a 增加 120 份无关输入，[局部统计](evidence/M2-06.json)和[上下文实测](evidence/M2-08.json) | 阅读和复查范围稳定，构造索引仍需扫描输入。M3 注意频繁保存时延，M4 量测批量检查。沿用 M16-03。 |
| M2-I02 | 06d9c3a 跨端检查、引用角色、局部替代等八组反例，见[前后对照](evidence/M2-07-review.json) | 已回到所属任务补红灯，逐项修复及更新报告。M3/M4 要检查同一目标、局部作用域与全局查询是否一致。 |
| M2-I03 | a3caed7 在旧项目路径先加载旧包，[独立会话](evidence/M2-09.json) | 已用 -P 及固定工具路径复验。M4 管理工具必须固定在 M3，不能加载被管理仓的代码。 |
| M2-I04 | f7f9b66 读取 R07 时，R10 只在正文出现。R19 有通过声明但时区缺证 | 继续通过原文查证，M3 在新增记录中显式登记依赖和逐项证据。文字引用能否转为正式关系仍须分析，不能自动推断。 |

M16-01 中多用途片段可能覆盖过广，因此只把待核项用作检索线索。M16-02 中的新旧文档差异仍保留，按实际规则和受验修订解释。M2 不处理写入权限、远端状态或团队入口发布。
