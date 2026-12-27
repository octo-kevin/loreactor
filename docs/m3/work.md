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

## 逐项确认

再次展示 `change`，核对 replaced_by、decided_by、原话、各项差异和未决问题。只有人类对当前内容的明确答复可以形成 `work decide`。沿用 Git 身份与协作审阅，工具保存操作者提供的原答复，不以字符串证明身份。例外若改变拟改值，先更新提案再答复。下例中所有占位符均取自同一次展示。

```json
{"op":"review1","expect":"<version>","proposal":"draft-1","proposal_version":"<proposal_version>","kind":"requirement","actor":"负责人","reply":"按刚展示的范围确认","at":"2026-12-27T14:30:00+08:00","choices":[{"key":"range","version":"<item.version>","action":"confirm","exceptions":[]}]}
```

- `interpretation` 只记录解析复核。`requirement` 的 confirm、correct、retire 分别追加采纳、纠错或废弃版本，reject 和 withdraw 仅关闭候选。决策与修订同事务。计划须另审。禁止用“其他同意”批准未展示的版本。
- 每次只交一组或明确列出的独立决定。任何错误都会回滚本次事务。按报错的组、原值和当前值重新展示，未受影响的组可单独再交。写出失败从 `resume` 与 `seal` 恢复，勿重复创建决定。
- 需要拆合时先以 `clarify` 保存原需求的澄清及来源，再展示带 structure 的独立候选。示例 `{"kind":"split","trigger":"requested","clarification":"reply-1","origins":["parent"],"destinations":["child"],"routes":{"parent":{"周期":["child"]}}}`。trigger 可取 requested 或 ambiguous。各 key 属于 items，一起提交，答复另带 approve_structure=true。拆分保留父级，合并用 merge 并废弃原项。每条旧验收条件须出现在对应新项，目标、父链和约束去向由人复核。
- 同一目标的全局与局部范围不能在同一决定内重叠，也不能把局部旧值直接扩展为全局基础。拆合须与澄清的目标、范围一致。废弃仍有有效子项的父级前先整理父级关系。恢复已废弃目标时先读到废弃版本，再明确用 correct 追加纠正。

## 变更复查

1. 变更时对同一工作树里两版资料、知识、加工规则或需求执行 `work assess`。例如 `{"op":"review-1","expect":"<version>","before":"old","after":"new","id":"R04","scope":"web","reason":"适用条件已变化"}`。按业务位置展示依赖、可能重叠、字段和加工规则差异。遇到 impact_gaps 仍需回原件，工具不会补造引用。已启动的任务和实测沿用原版，followup 另列后续修改。
2. 仅当结构化知识和适用条件不变且 Agent 已核对原文，才增加 `"mode":"relocate","location":"新版第 9 页"`，登记位置和复用依据。只有显示信息变化才允许该捷径。
3. `work rechecks` 按 id、scope 查待核与已处理项。共享证据可按 `uses` 数组里的 id、scope、criterion 分别登记。`work resolve` 示例为 `{"op":"reviewed-1","expect":"<version>","check":"<ref>","scope":"web","version":"<check.version>","actor":"复核者","decision":"invalidate","proof":"旧测试只覆盖 7 天"}`。每条关闭只适用于指定版本、范围、条件。
4. 复核可记录 reuse 或 invalidate。propagate 需另给 next 下游待核编号数组。改事实先走提案确认，change 必须带替代被复查需求的已采纳 revision。所有复查都不把旧凭证转写为新验收。

## 任务图与计划审阅

按 [规划 Skill](../../skills/loreactor-plan/SKILL.md) 处理。`work plan` 输入示例中的 r7 必须是实际现行修订。导入已确认但没有单列 criteria 的历史要求时，任务的 criterion 是供审阅的操作化条件，不回写需求。

```json
{"op":"draft","batch":"preview","expect":"<version>","milestones":[{"id":"M3","goal":"预览","excludes":["合并"],"outputs":["view"],"entry":["P1"],"exit":["P1"]}],"tasks":[{"id":"P1","stage":"M3","goal":"显示未提交","allow":["preview.py"],"keep":["不发布"],"criteria":[{"id":"R07","revision":"r7","scope":"web","criterion":"展示"}],"inputs":{},"outputs":["view"],"human":false}]}
```

`work plan-review` 示例为 `{"op":"reply","expect":"<version>","plan":"draft","plan_version":"<plan_version>","actor":"项目负责人","reply":"计划按本版执行","at":"2026-12-27T15:09:00+08:00","approve":["P1"],"rework":[]}`。限定批次的复核委托另行登记。`work plan-status` 用 `{"op":"draft"}` 查看局部退回、依赖、审阅原件编号和缺口。ready 只供编制规格，不等于允许开发。

## 单任务规格和整件附件

使用 [SDD 和 TDD Skill](../../skills/loreactor-sdd/SKILL.md) 按已审任务生成五节规格。`work spec` 只返回待测 Markdown 和规格 SHA-256。`work lint-spec` 输入 plan、task 和 markdown。出现 SPEC_INPUT 时核对前驱文件名和资源，SPEC_TDD 指向缺失或重复判据。文本是否足以验收需另审。

```json
{"plan":"draft","task":"P1","links":{},"outputs":{"view":"只读预览命令和边界示例"},"red_green":[{"id":"T01","red":"同树确认 7 天后仍显示 30 天","green":"重开后显示 7 天并标明未提交"}],"acceptance":[{"id":"A01","condition":"两棵工作树对照，原树保持未提交的决定，另一树不受影响"}]}
```

文件入 Git 后用 `work attach` 关联整件，下例的 revision 等字段必须和任务的一条条件完全一致。可选 version 固定 Git blob。使用 `work artifacts` 按 task、plan、id、scope、criterion、revision、purpose、path 组合回查。用返回的 commit、path、version_id 和 sha256 比对原件。同一路径换版须追加。引用依赖 Git 历史留存。

```json
{"op":"p1-spec","expect":"<version>","path":"docs/preview/P1.md","commit":"HEAD","purpose":"sdd","uses":[{"plan":"draft","task":"P1","id":"R07","revision":"r7","scope":"web","criterion":"展示"}]}
```

关联 SDD 时还会在本次提交中逐个核对直接前驱的相对路径、任务编号与所引用输出，跨目录链接必须在同一快照中可解析。只读规格，不运行前驱测试。

## 批次委托与技术复核

1. 先核对 Git 协作中的人类原文及实际受托主体。仅有将来授权的意向时，用 `mode=intent`。已明确委托才用 `grant`。下例假设计划含 P1、P2 两项。版本取自同一份 `plan-status`，任务逐项列出，exclude 中的排除项优先。

```json
{"expect":"<version>","op":"g1","mode":"grant","grantor":"负责人","delegate":"agent-7","quote":"委托 agent-7 在本时段实现、测试并技术复核 preview 的 P1，排除 P2。","at":"2026-12-27T15:30:00+08:00","start":"2026-12-27T16:00:00+08:00","end":"2026-12-27T17:00:00+08:00","batch":"preview","plan":"draft","plan_version":"<plan_version>","tasks":{"P1":{"task_version":"<task_version>","path":"specs/P1.md","spec":"<sha256>"}},"actions":["implement","test","technical_review"],"exclude":["P2"]}
```

2. 用 `work mandate` 登记。spec 是指定 Git 普通文件原始字节的 SHA-256 小写十六进制值。规格尚未生成时填 null。生效范围内任一任务缺文件、摘要或已审计划依据，整条记录按 intent 保存。补齐后重新核对并另记授权，原意向不会自动生效。已有文件与所给摘要不同会拒绝。工具不从原文推断权限，也不凭字符串认证身份。
3. 每次行动前用 `work mandate-check` 核对下例中除 op、revision、inputs、verdict、opinions 外的字段，action 限上述三种且必须明列。复核时用 `work mandate-review` 交完整对象。revision 是受验版本，inputs 的键须恰为计划所列直接前驱，值为实际报告版本，opinions 逐项写明判断。verdict 可为 accepted 或 rework。执行或测试权限不能代签技术意见。业务裁决、实质性需求变化、最终验收、合并均保留给人。

```json
{"expect":"<version>","op":"tech-1","mandate":"g1","batch":"preview","plan":"draft","plan_version":"<plan_version>","task":"P1","task_version":"<task_version>","spec":"<sha256>","actor":"agent-7","role":"delegated_agent","action":"technical_review","at":"2026-12-27T16:10:00+08:00","revision":"<受验版本>","inputs":{},"verdict":"accepted","opinions":{"T01":"可见未提交预览","A01":"独立工作树复核通过"}}
```

4. 时间须带时区，采用记录的发生时刻。早于授权、早于开始、到达结束时间均拒绝。上例在 17:00 报 OUTSIDE_MANDATE，改为 P2 报 MANDATE_SCOPE。授权人用 `work mandate-revoke` 追加 `{"expect":"<version>","op":"stop","mandate":"g1","actor":"负责人","quote":"立即撤回","at":"2026-12-27T16:20:00+08:00"}`。此后补填 16:10 也不能新增复核。换版需重新核对并另记授权。
5. `work mandate-status` 用 `{"op":"g1"}` 查看原授权、固定 Git 来源和撤回，用 `{"op":"tech-1"}` 还原复核当时的依据。上述 16:10 的原复核仍有效。Python 接口 `mandate.review_status(frame, op, expected={...})` 可按字段核对受验版本、前驱、主体和意见。valid 只表示该意见当时有授权，退改也可以是有效意见。时间或范围不明时按 reasons 回查。规格条款、逐项证据覆盖和前驱实际结果由后续检查核实。

## 任务准备、实测和完成

所有写请求使用新的 op、刚读取的 expect 和带时区的 at。各阶段均先审计划，再固定任务规格和引用。下例与前面的 P1 对应。受托操作还要在动作前单独核对 mandate-check。

1. `work prepare` 输入 `{"op":"prep1","expect":"<version>","at":"2026-12-27T16:01:00+08:00","plan":"draft","task":"P1","path":"docs/preview/P1.md"}`。上文只含直接前驱的结果、所需资源、限制和受验版本。跨计划的 external 要有已核准的报告摘要，非标准路径用 reports 字典指定。存在必需检查时传 policy，后续按相同要求提供本版结果。失败只列原因，不写准备记录。
2. 获准后编写自己的测试。运行并观察再执行 `work observe`。例如 `{"op":"red1","expect":"<version>","at":"2026-12-27T16:02:00+08:00","preparation":"prep1","phase":"red","revision":"<完整提交>","command":"python3 test_p1.py","exit":1,"observed":"未提交标记缺失","tests":{"T01":"fail"}}`。可使用 attachment 关联同提交的测试。环境问题用 environment，不能算红灯。实现后用同一 preparation、新 op 和 green 记录实测。退出码须为 0，各编号都须 pass。此入口只登记，不执行任何命令。
3. `work report` 给出 preparation、最新 observation 和 Git 内报告 path，或直接给 report 对象。沿用 [M1 报告](../m1/README.md) 的 task、spec、inputs、revision、command、tdd、acceptance、verdict、reviewer_type、reviewer、handoff。受托人另传 review 操作编号，授权、输入、受验对象、时间和逐项意见必须吻合。拒绝、待核、环境错误和已绿待验都不得解锁。
4. `work gate` 以 plan 和 task 查询。正常写入报告只表示已记录，以返回的 status 判定。DONE 仅可技术移交，最终验收保留 pending_user。修改上游后依赖它的记录可能变为 STALE。重新准备受影响任务，追加当次证据，不覆盖旧版。报告和检查结论分别保存在 task.report 和 task.check。

### 读取一份跨里程碑移交

用 `PYTHONPATH=/工具根目录 python3 -P -B -S -m loreactor work handoff` 从标准输入提交 JSON。下例核对 M2-01 与 M1-21 的实际交接。

```json
{"path":"docs/m2/specs/M2-01.md","inputs":{"M1-21":"bdd38b49d034400808748de87b31a309b695e4d2bf28d65d61a830fd094d4b46"}}
```

- `path` 指向当前 Git 快照中的 SDD，`report_path` 缺省取同里程碑的 `reports/<任务>.json`。可用 `expect` 锁定工作区快照。
- 已审计划锁定该报告时，可传 `expected` 指定报告原始字节的 SHA-256。未锁定时须传独立核准的直接前驱报告摘要 `inputs`，根任务传 `{}`。两者都传则都核对。只读取指定报告、SDD 和必要的授权与复核原件，既不展开更早的报告，也不加载或运行测试。
- 成功返回 `version`、`task`、`spec`、`digest`、`revision`、`result`、`outputs`、`limits`。报告不合格返回 `INVALID_HANDOFF` 和具体原因。摘要按原始文件计算，包括空白与换行。
- 受托报告按摘要读取 `mandates/<摘要>.json` 或历史 `reviews/mandate.json`，与 `reviews/<任务>.json` 校对任务、规格、输入、版本、主体、逐项意见及复核发生时间。授权起点含、终点不含。该核对只支持开发移交，保留用户终验，不认证作者身份或证据真实性。

传递失效时只比对依赖路径的 Git 对象编号和已登记的报告版本。即便报告未改，替换外部授权或复核原件也会使依赖它的移交失效。

## 逐条件核对成果

先在现行修订的验收条件上约定 `work criterion`，用作观察依据。例如 `{"op":"period-rule","expect":"<version>","id":"R07","scope":"web","revision":"r7","criterion":"默认天数","actor":"审阅者","basis":"已确认 7 天","mode":"objective","expected":7,"at":"2026-12-27T16:00:00+08:00"}`。工具按精确 JSON 值比较，先在外部测量。主观条件用 subjective 并省去 expected。

`work outcome` 示例为 `{"op":"trial","expect":"<version>","rule":"period-rule","product":"<成果版本>","environment":"离线首屏","observed":"首尾共 7 天","proof":"<证据路径或定位>","actor":"date-suite","role":"tool","actual":7,"at":"2026-12-27T16:08:00+08:00"}`。失败同样登记，复验用 prior 指向上一观察。纯文档审定用具名 human，以 verdict 的 passed 或 failed 替代 actual。若按受托技术意见判断，role 为 delegated_agent，必须另带对应的 report 操作编号。涉及任务报告时核对受验提交、条件、有效版本与技术放行。跨版复用显式给出 reuse 旧证据编号和对应单条 clearance。

`work outcomes` 用 id、scope 或空对象查询。requirements 可按 children 逐层展开，current 指向当前观察，observations 保留历史和主体。未验为 pending，已知不满足为 failed，全部明列条件与子项均有合格证据才显示 passed。原任务报告、需求采纳和用户终验各自独立。

## 问题及复盘

`work issue` 记录一个问题在某阶段的观察。用新 op 和 prior 追加新判断。found 表示本次观察阶段，owner 指修订归属。version 是受影响版本。refs 可给出同树内的证据编号，dissent 保留异议。检索用 `work issues` 的 batch 或 issue 过滤。

```json
{"op":"i1","expect":"<version>","issue":"I-1","at":"2026-12-27T17:00:00+08:00","actor":"复核者","found":"M3","owner":"M2","version":"<受验版本>","plan":"draft","tasks":["P1"],"id":"R07","scope":"web","severity":"defect","breach":true,"reproduce":"已确认 7 天再重开","impact":"错用 30 天","evidence":"suite#trial","status":"open","frequency":"repeated","cost":"medium","next":"修正查询并复验 P1"}
```

- structural 和 unknown 沿声明依赖列出受影响路径，defect 局限所列任务，improvement 可在无违约时 deferred。待核时保留修复入口并限制相关验收和发布。已知失败不得改名延期。resolved 另给 fix 和按受影响任务编号列出的 reviews。查明原疑点无影响用 unaffected，仍要有逐项复核理由。
- 优先级只供人类定下一批。P0 是未决结构性风险，P1 是其他阻塞，P2 和 P3 区分快速累积或广泛影响的改进与局部改进。同级依次按影响数、频率（once、repeated、frequent）和成本（low、medium、high）排序。closed 的历史仍可回看。不会修改计划、创建获准的下一批或改变 Git 引用。

## 草稿保留与软清理

先将空对象交给 `work retention`。protected 从权威与历史根节点给出引用路径，其他保留记录的引用亦保护。只考虑有范围的中间笔记和分析草稿，正式需求只走废弃。浅克隆、记录缺片乃至整批历史文件丢失时先恢复完整历史。

展示清单后，按实际选择调用 `work cleanup`。示例 `{"op":"clean-1","expect":"<清单版本>","actor":"项目负责人","reason":"清理未使用的草稿","at":"2026-12-27T17:05:00+08:00","selection":["draft-2"]}`。列表混有受保护项时整体拒绝，关联草稿不能留下断链。新引用会使原清单过期。工具追加带原件摘要的清理记录，把草稿移出活跃集合，禁止后续工作继续引用。原件仍可显式回读，适用于保留 Git 历史，不提供物理擦除。

## 分支预览

在要接续的工作树运行 `query preview R04 --scope web --read`。去掉 `--read` 可取 JSON。复查同一快照时带 `--expect <version>`，需要检查结果时带 `--checks <文件>`。此命令只看当前树，历史查询另用 `query effective --ref <提交>`。预览不会打开可写索引、发布或确认。

- `current` 列出按范围解析的已确认条款。`uncommitted` 标记本树已保存但未入提交的记录，`missing` 是缺少对应凭证的条件。`local` 只列与这次查询直接有关的事实、争议和活跃操作。
- `pending` 单列尚未采纳的变更。沿 `sources` 或 `query trace <操作号>` 看依据。`materials` 保留待核资料，`boundaries` 展示活跃边界。`uncertain` 中的定位不明项须回查。
- 有分歧时读 `allowed` 和 `reasons`。`last_trusted` 仅展示有唯一共同祖先的分歧，不能据此执行。缺少可信基础时保留空值。外部检查与跨树同步仍由接入方提供。
- `loreactor.preview.rehearsal` 只比对演练记录的结构。真实技术验收另查 Git 对象、实际隔离和 `work gate`，不能凭样本放行。

## 复核和移交

`work audit` 输入 `{"plan":"M3-plan","task":"M3-13"}` 查阅一次执行、依赖、附件、授权和逐项结果。`work review-path` 用技术复核参数检查代签路径。`work package` 输入空对象检查安装包清单。操作方法及范围见 [M3 技术移交](handoff.md)。
