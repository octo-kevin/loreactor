# 多分支操作

在目标 Git 仓库根目录运行 `PYTHONPATH=/固定工具根目录 python3 -P -B -S -m loreactor`，下文省略此前缀。JSON 输入走标准输入。工作树本地操作和已提交历史分开。见 [M3 单树操作](../m3/work.md)。

## 空项目和分支接续

1. 在空 Git 仓库调用 `project init`。工具仅建 `.loreactor/project.json`、批次入口和忽略的本地索引。已有文档时返回 `intake_required`，按 [M1 接管](../m1/README.md) 处理，不推断内容已获准。
2. 首次提交之前就能 `work collect` 收录对话和外部件，按 [单树流程](../m3/work.md) 取版本并封存。仓库文件还没有 Git 版本时会明确保留未读状态，提交后用 prior 补录。自行审阅和提交项目标记、选定的批次及资料，工具不代为提交。
3. 在检出的版本运行 `project open`。project 标识项目，worktree、branch、commit 区分所见范围。已存在批次的老项目沿用 Git 根提交身份。只在当前树恢复当前提交的已核对记录，重复运行可复用。未确认的内容不会转成决定。
4. 切换或更名前执行 `project before-switch`。safe 为 false 时先按 remedy 保护原操作。未提交的记录可查 local，其他分支遗留的记录可查 held。已误改名时先在同一树恢复原分支和基线，再封存、提交、改名。工具不替你移动引用。回到原分支后重新 open。
5. 发现缺片、规则不兼容、失去归属的批次或损坏的 SQLite 时保留整个原树和本地库，在另一完整副本核对 Git 批次并恢复。Git 无法恢复仅存在本地库中的操作，不能用空库强行覆盖。

本地另存 `.loreactor/local/pending.json`，仅含操作标识、摘要与本地归属，用于发现待导出索引丢失。保留此目录整体，禁止纳入 Git。原有忽略规则不足时先修复，工具不会覆盖规则。受管项目按本树、标记、分支、祖先和可用的本地分支日志核对归属。改名后重建同名分支不能凭名字认领原日志。改写日志、移动仓库或换项目标记时可能需要在原环境核对恢复。日志不可用及早期无归属凭据的记录仅能依靠已有信息，切换前务必封存。本地目录整体丢失无法据 Git 推断尚未提交的工作。资料分流限 Git 可见材料，不收录忽略项与保留目录 `.loreactor/`。

## 合入前未接管的资料

1. 记下接收方合入前的提交 BASE。用 `legacy scan BASE` 比较当前提交的原件，并读取同树待处理记录。用 `--after COMMIT` 只看提交。保留 BASE 直到本轮复查完成，不能把疑义合入后的版本直接当成干净基线。carried 指向更早未复查的收录，回到其 before 继续。mismatches 提示原件与已登记版本不符，按 sources 找回前版并补录。输出的 parents 记录合入顺序，old、new 标明路径与 Git 对象，fragments、removed 标明行号、变动片段及可疑对应。affected 按登记的引用追到受影响工作。只移动同一对象会保留依据，省去重新提取。
2. 每个变动文件单独 `legacy capture`，输入 `{"before":"BASE","key":"差异编号","expect":"本次版本","at":"2026-12-27T15:47:00+08:00","purpose":"补录旧分支例外","requirements":["R10"]}`。同一版本和用途可重试。保留原始合入提交和父序。只收录资料，既有决定保持原版。
3. 对 uncovered 里的每个新片段按 [单树收录](../m3/work.md) 调用 `work learn`，use 用上一步返回值，fragment 用片段 id。无法读文本的材料须给具体位置和 proof。删除时看 old 和 removed 的历史依据，说明受影响内容如何处置。按需使用 `work assess` 跟踪下游，受影响的任务和成果分别复查。
4. 改动事实时以所提取的知识或该 use 为 sources 调用 `work propose`，让负责人查看旧值和新版差异并作 `work decide`。解释性确认不能更新事实。确认的修订在本次复查前仅供核查。保持原意时也要说明复用依据，待决提议需逐项处理。
5. 传 `legacy review` 一个带 before、key、expect、at、actor、proof、mode 和 decisions 的对象。确认换版用 change，保留用 retain。decisions 列出该用途对应的全部需求决定编号，纯参考资料用空数组。proof 说明对照了哪些片段、依据或任务。不自动判断原意，不代替后续任务验收。复查后再扫，查清 blocking 和 gaps，封存并提交所选批次，再按相同 BASE 和确定的提交核对。

仅比较 Git 所见内容，沿用 M1 片段边界和保留目录。不能凭推测将改名且同时改写的文件视作移动。尚未复核的原始资料差异单列，查询保留通过其他核验的既有依据。原接管 `check` 和 `render` 仍按当时的全部原件检查。

## 还原三方操作

在目标仓库根目录比较两个已提交版本。沿用本页开头的固定工具前缀。

```sh
three-way --left "$LEFT" --right "$RIGHT"
three-way --merge "$MERGE"
```

- 第一条固定两端引用后取 Git 的最佳共同祖先。第二条按双亲合并提交的第一、第二父提交顺序比较，合并后的工作树和索引都不参与。多于两个父提交时需明确指定比较的两端。有多个最佳祖先时保留疑义，核实后可加 `--base "$BASE"` 指定其中一个。两个显式项目标记不一致时拒绝比较。按提交查 `repositories`，没有标记时沿用 Git 根提交身份。
- `common` 列出两端共有的操作，`base_ids` 是 Git 起点已见的操作。`new.left`、`new.right` 给出新增 ID。用 `operations[ID]` 查原记录和引用，用 `origins[ID]` 取各快照的提交、批次、文件、Git 对象版本及行号。来源位置反映在哪个快照中读到该行，不推断首次写入时间。同 ID 内容不同的版本及位置全部进入 `conflicts`，不选赢家。
- `changes.left` 和 `changes.right` 只列已确认或已废弃修订的净变化。`base` 在顶层指 Git 共同提交，在修改项内指业务前版。`anchors` 保留共同修订和可追溯的 M1 事实。仅有历史观察的 `fact-…` 标为 `history=true`，须显式引用才能作为对照。提议、决定、分析和证据保留在操作中。按 `related`、`sources`、`base_sources` 回查修改依据及原依据，`evidence` 只列对应末版的证据 ID，证据通过与否仍须核对原记录。
- 例如两端原为 30 天，甲在一次提交内依次确认网页 21 天和 7 天，乙只确认移动端 14 天。甲的 `lineage` 串起三版，`before` 和 `after` 是 30 和 7。乙只有移动端的 30 到 14。中间修订和未确认提议可查。局部修订覆盖一般规则时按 `scope` 和 `except_scopes` 识别剩余范围。
- Git 起点不可得时，仅沿可验证的共同记录与明确前版追溯。缺片、缺前版、过期或不确定的替代关系见 `gaps`。用目标、范围、版本和记录位置补查，不能把空的净变化列表当作通过。命令只生成对照输入，业务冲突、旧分支补录复查和验收仍由后续流程核对。它不读取未封存的本地操作，不执行合并或写入权威记录。

## 识别竞争和独立修改

用 `compare-branches --left A --right B` 比较固定端点，或 `compare-branches --merge M` 核对双亲和实际合入的资料。两种调用都只读，必要时补 `--base`。先读 blocking，再查对应 key 和原因。

- independent 按需求、目标、字段、范围列出修改。两个需求可以各自拥有一个 period，不能凭同名合并。一般范围 project 要扣除 except_scopes。相同值同时保留多个 claims 和确认来源。合并结果仍需核实，不能从某项独立推断整份资料通过。
- conflicts 含共同字段值 before 和同处竞争的主张。用 claims 的 sources 回读固定原文和片段，origins 查批次，lineage 和 related 查依据。用 `query trace` 复查后，再请人裁决。废弃与同范围内容修改也要对照。
- uncertain 保留缺失前版、未知范围、记录冲突或尚未复查的决定。materials 列出已知共同起点之后尚未登记、未处理或错版的原件，按上节补录。缺 Git 起点时还须单独核实资料。执行前必须处理所有适用限制。
- proposals 和 evidence 是原始记录索引，含历史版本。按精确修订核对证据，不能拼成一次验收。Agent 核对术语、例外和不同文件组合后的含义，向负责人展示共同值、主张、影响和仍有疑义的位置。不同 target 之间的隐含语义关联仍需人工或 Agent 识别。

## 登记冲突并局部复查

只对已经在当前历史中的双亲提交整理，用 `compare-branches --merge <完整提交>` 查看。可在隔离整合副本里做。所有写入使用 `resolution <动作>`，传共同字段 `expect`（最近 `resolution status` 的 version）、`actor`（当前记录人）、`at`（带时区）。命令只追加到当前树，需显式 `work seal` 并提交完整批次，其他副本才能从 Git 重建。

1. `register` 加 `merge`、`version`（比较页版本）、`analysis`（影响及建议）。按需求、目标和范围登记双方与基线。同值和不同字段可归并，原修订仍保留，组合修订不继承旧验收。若发现未覆盖材料或未知范围，仍要按对应流程补证。重复登记相同输入不增加记录。
2. `notice` 加 `kind, id, target, scope, version, check, proof`。version 为原受检提交。`unknown` 的 proof 说明缺少什么，不填绕过人。`bypass` 另填 `bypassed_by` 和 `proof={commit,path,version}`，指向可回查的 Git 文件及 blob。文件为 JSON 对象，恰含 id、target、scope、version、check、bypassed_by。依据应来自受信任的记录渠道。缺结果或失败本身不能证明有人绕过。
3. `resolution status [--ref <提交>]` 按 ref 查 `cases`，逐一核对 version、scope、last、path 和 missing。`decide` 再传 `ref, version, scope, role, reply, evidence, choices`。须有 `human` 角色、原答复及可回查位置。choices 仅含有争议的字段，值为该字段选中的来源操作 ID，例如 `{"rules":"a"}`。取双方都未提过的值需另提修订。检查类事项使用 `{"action":"recheck"}`。
4. `review` 加同一 `ref, version, scope` 和 `decision`（上一步返回的 ID）、`proof`（逐项核对依据）。记录只对本次输入有效。表决不等于复查，解除一项不替代其他范围、资料或 CI 的检查。受限时仍允许查阅和补证。人类身份及原始凭据由项目审阅流程保证，工具核对记录绑定，不提供身份认证。

`loreactor.merge_state.status(frame)` 给出可重建的逐项状态。`pending(rows)` 可用于树检查，绕过凭据可由 `loreactor.resolution.verify_notice(repo, body)` 在 Git 中重验。

三方对照的 `unchanged` 单列连续修订后回到共同值的末版。登记时它仍然是来源，和实际改动共同被新结果取代，不把恢复原状算成一个相反主张。曾经明确复查选择的字段有独立依据，即便上次沿用了某一方的值，后来只改标题，原参与方又有新主张时也要再次核对。真正的共同前版之前的裁决仅作为历史。

## 检查提交内容

项目选择材料范围和已核准的固定起点。默认对照空集检查全部 Git 原件，另有经核验的 M1 接管时沿用接管原件。`--watch` 可重复指定仓库内的文件或目录，匹配完整路径段，所有已登记来源和批次仍检查。`--base` 是已核准的完整提交号，须为接收方父提交或其祖先。不能随每次提交向前移动来跳过未处理文档。首次空树无需填 base。最小示例沿用本页工具前缀。

```sh
loreactor_cli() {
    PYTHONPATH="$TOOL" python3 -P -B -S -m loreactor "$@"
}
loreactor_cli export --op-id decision-a --op-id revision-a
loreactor_cli inspect-tree --staged --base "$BASE" --watch docs --batch "$BATCH"
loreactor_cli inspect-tree --ref "$COMMIT" --base "$BASE" --watch docs
```

将示例的操作编号换成本次选择，按实际步骤分别执行。也可用 `work seal` 导出。确认输出清单及其每一片，再自行暂存所需完整批次。检查不代为导出或暂存。`--batch` 可重复。也可重复给出 `--op` 指定已封存操作，批次仍须完整。缺省不选新增本地批次，双亲已提交的批次由工具读取。一次提交只处理相关范围，未选草稿不被追加。先以 `resolution status` 核对已有争议和依据，再按本页相应步骤处理原件与决定。

临时接入可让项目已有的 pre-commit 调用下列命令并传递失败状态。项目负责提供可信的工具路径、固定起点、监控范围和本次确实要提交的批次列表。示例用一个批次。无新批次时去掉末两项。不要由暂存内容反推本次选择。

```sh
PYTHONPATH="$TOOL" python3 -P -B -S -m loreactor inspect-tree --staged --base "$BASE" --watch docs --batch "$BATCH" || exit 1
```

`tree-check/2` 的 `tree_check` 只由树、父提交和相同规则输入计算。`loreactor.tree_check.committed(repo, ref, base=…, watch=…)` 无需本地库。`selection` 单独列出与当前树已选操作的差异。成功退出 0，失败非零。`TREE_CHECK_FAILED` 从标准错误的 `report` 看两处 problems。按 file、manifest、line 和 ops 查缺片、意外批次、引用、组合、原文及冲突。补齐分片应重新暂存清单指向的原片。多带批次先核实选择，历史批次不可改写。修正仅存在于工作区时仍以索引为准。用同一 base 和 watch 在提交后核对相同树。

首次提交要连同 `project init` 生成的 `.loreactor/project.json` 一并暂存。`PROJECT_MARKER_CHANGED` 要先核对项目身份，不能用另一份标记补缺。旧项目沿用已有历史。`INCOMPLETE_GROUP` 和 `MISSING_REVISION` 分别核对 M3 共同生效组的全部决定与获准产物。`INVALID_ATTACHMENT` 检查原提交、附件内容、任务版本及其审阅。资料原件登记只解决入库问题。换版后遇到 `SOURCE_REVIEW_REQUIRED` 时，按 `work assess` 完成新旧资料的影响复查，或按旧分支接入流程完成对应的 `legacy review`，再暂存本次记录。

## 按提交只读检查

在隔离的完整 Git 副本根目录运行。使用受信工具、Python 3.11 或以上和本地 Git。固定接收方事件给出的完整提交号、仓库标识和项目核准的规则。排队时就保存这些输入。工具直接读取 Git 对象，无需切分支，不读选择清单和 SQLite，不执行受检项目代码。报告输出到标准输出，保存在仓库之外。

```sh
PYTHONPATH="$TOOL" python3 -P -B -S -m loreactor.ci \
  --repository "$REPOSITORY" --name "$CHECK" --commit "$RECEIVED_COMMIT" \
  --base "$APPROVED_BASE" --watch docs
```

- `--repository` 是受信事件给出的非敏感项目名或编号。`--commit` 只接受完整提交 SHA。`--base` 是已经核准的资料起点，沿用树检查的祖先约束。已有完整接管证据时，实际基线见 `tree_check.base`。`--watch` 可重复。两项都省略时从接管证据或空状态全查。声明监控范围之外的受管原件仍然核对。
- `ci/1` 的 `repository` 为平台仓库，`project` 是记录标记或根提交集合摘要。`name` 是检查名。`policy` 包含树和接管规则、起点及排序后的监控清单。`rule` 取这份策略的稳定摘要。整次检查的 `scope` 为 `*`，各项诊断另给已知影响范围。`tree_check` 为公共结果，不含本地选择。`problems` 保留可定位的路径、批次、操作、目标和原因。`reproduce` 是用相同工具与环境在相同仓库执行的参数数组，请核对后调用，不要拼接成 shell。
- 退出 0 为 `passed`，1 为 `failed`，2 为 `unavailable`。缺历史、参数错误、非正常退出、无报告或身份不符时均不能放行。`loreactor.ci.valid` 只验证结构和内容一致性，摘要不能证明来源。项目还需从受信状态源核对仓库、项目、提交、检查名、规则和实际运行结果。保留旧报告，补录与裁决在本地完成，修正提交单独检查。测试样本见 [M4-08 验收记录](evidence/M4-08.json)。

`tree-check/2` 增加对历史项目标记、已登记原件和在途影响复查的核对。对所有父分支逐一比较受检树，按原始字节补回缺片的当次即可重检。`REVIEW_REQUIRED` 需要对绑定版本执行 `work resolve` 并提交复查。`unavailable` 可能来自 Git 对象不全，须把固定来源提交和原件放入只读副本后重试。仅拉取 squash 后的接收分支，即便未设置浅历史，也可能缺少原始提交。不要用本次检查补拉远端来掩盖缺件。`ci/1` 同时绑定公共树规则，升级后不能沿用 `tree-check/1` 的通过结果。

## 旧工作树与接收分支

在任一关联工作树中以 `git rev-parse --path-format=absolute --git-common-dir` 找到 Git 公共目录。由项目管理者在该目录的 `loreactor/` 里维护两个机读文件。它们和业务分支隔离，不提交。工具不联网，也不执行项目提供的适配器。只有能更新受信配置和状态源的主体可以维护这两个文件。

`checks.json` 声明接收分支和必需检查。`parent` 给出本机可见的完整 Git 引用。引用由项目更新。`repository` 取平台仓库身份。`rule` 取已审查的 `ci.policy` 的稳定摘要，在独立环境核对规则，不能照抄待验证的结果。此例的摘要和提交变量为占位符，`max_age` 由项目按秒设定。

```json
{"schema":"cross/1","parent":"refs/heads/integration","repository":"team/project","checks":[{"name":"knowledge","rule":"<digest>","max_age":300}]}
```

`status.json` 是适配器按本次实际查询写出的观察快照。先从受信平台按仓库、受检提交、检查名和规则读取最新运行，再用同目录临时文件原子替换。`observed_at` 是实际读到该状态的时刻，须带时区。读取失败应更新为不可用，不能只更新时间保留旧结果。以一次重新查询替换同一绑定的旧运行，在平台保留历史。下面示例是等待状态。

```json
{"schema":"observations/1","runs":[{"repository":"team/project","project":"<Git 项目标识>","commit":"<接收方已检出基线>","name":"knowledge","rule":"<digest>","observed_at":"2026-12-27T08:00:00Z","run":"123","status":"pending"}]}
```

- 用 `cross-check R07 --scope web` 只读查看 `cross.tip`、`cross.commit`、`checks`、`reasons` 及动作。`--ref` 选定提交，排除本地操作。`--action implement`、`--action accept`、`--action publish` 任选其一，受阻时非零。实际基线是接收分支第一父链中本树已含的最近一次提交。父分支也要读取最新可见的标记和逐项复查。新版本通过不会放行旧基线。
- 状态可为 `pending`、`failed`、`cancelled`、`unavailable`、`passed`。通过必须携带原 `ci/1` 对象作为 `report`，并匹配平台身份、项目、提交、检查名和规则。失败缺可信报告时整项限制。有完整报告且所有问题可证无关时独立动作继续。可用 `targets` 为单项检查声明已审定的适用范围，例如 `[{"id":"R07","scope":"web"}]`。省略即全局，作用范围不明时从严处理。过期、重复、缺失、未来时间及数据不符均不能作为通过依据。
- 只从父分支取证时显式配置 `checks: []`。未设共享目录的单树项目仍可按 M3 使用。显式 `cross-check` 缺项目接入则受阻。已配置时 `query eligibility`、`query context`、`work resume`、准备、测试观察、报告和验收都会读取项目要求。外部传入 `policy` 只能增加约束。仍可查阅、补录和复查。先处理精确版本的争议或补证，重检对应提交再重试。受检版本本身存在未解分歧时需要接续修正提交。
- 在另一克隆或更换本机时重新接入。共同目录仅在本克隆内共享，不能证明远端引用或平台本身最新。项目接入层负责同步引用和每次受限动作前刷新状态。`max_age` 是拒绝陈旧结果的末道检查。

跨树检查沿接收方第一父链找基线。主题分支即使已经作为第二父提交被合入，也不能把自己的提交当成接收分支的受检版本。核对时保留使用方的具体范围，例如移动端依赖全局定义时，仍按移动端查这条依赖。明确引用其他范围的修订则检查被引用范围。请求写成 `unknown`、`?` 等占位值时不可据此证明独立。父分支给某个后来替换的规则单独登记缺证时，若能从修订血缘核对出旧树仍用旧值，且没有引用新版，旧值按本版结果判断。未能区分时仍限制动作。

`work resume` 和 `work gate` 不再为读取而创建空索引。`CHECK_NOT_PASSED` 同时给出 `checked_commit`、`source_reason` 和平台身份是否错配。父分支标记正常、平台状态失效时仍应恢复同一基线的检查，更新 `observed_at` 必须对应真实读取。

## 生成项目的 CI 接入建议

按 [CI 接入规范](ci/README.md) 收集接收事件、提交来源、已有作业、历史、工具版本和只读能力。用 `ci-guide < docs/m4/ci/integration.json` 从脱敏描述生成差异，核对 `status`、`missing`、`patch`、`checks` 与 `reader`。已有等价作业时不重复生成。建议不会改写文件或启动流水线。平台端需由项目接入层验证原始事件、报告来源与接收引用。

## 合入后的团队视图

先按上面的共享状态约定核对接收引用、规则及必要平台观察。只用已提交冲突记录的项目也要明确给出 `checks: []`。工具从本机所见的接收方第一父链读取。它不会拉取远端、执行 Agent、切换工作树或改项目入口。

1. `team-view --read` 预览团队事实。`--id R07 --scope web` 只看一个范围，`--id` 可重复。省略筛选则重建全部范围。要看当前分支含未提交的决定，另用 `query preview R07 --scope web --read`。
2. `team-view --publish` 在当前工作树自己的 Git 目录 `loreactor-views/` 中原子保存一份派生 JSON。`path` 返回位置。每个项目、接收引用及筛选组合各自保存。同一个请求在另一棵树中单独生成。`--read` 只打印阅读文本，审计时省略它以查看结构化输出。
3. `team-view --ref COMMIT --rule team/1` 复查已接收的旧版。只有接收方尖端可发布。`view.index` 用需求编号和范围定位 `pages`。每页 `selected` 指出实际展示内容的提交，`facts[].origin` 可反查原件、决策和加工记录。按该提交运行 `query trace REF --ref COMMIT`，原会话材料可用 `work materials` 核对。任务和原件仍整件关联。`conditions` 只取同版证据。历史报告和场景仅供对照。
4. `current` 代表本范围已放行。`held` 只展示受限范围最后能从接收历史核准的值。需要核实早期 CI 时，在状态源中一并保留已重查的对应版本观察。多方争议不能把某一方当作共同前版。`gap` 表示没有能复核的值。`retired` 表示已废弃。`candidates` 与 `disputes` 单列，不能据此判断任务已完成。
5. 若全受限，`--publish` 返回 `TEAM_VIEW_RESTRICTED` 并保留旧文件，可去掉选项查看原因。若只有部分受限，允许更新独立范围，受限部分有明确状态。检查漂移、输入损坏或写入失败时保留原文件。缓存只用于阅读，不能放行动作。修订、补证并重检后重新生成。

换机时先恢复完整 Git 对象和项目策略。`project open` 恢复当前检出的本地操作索引。团队视图自身的索引每次从指定版本构建，不需要旧 SQLite。相同记录、选择、规则和检查输入得到相同摘要与输出。旧发布文件无需参与重建。本地未提交的工作需要单独保护。

登记归并后，`merge.case` 引用双方原件及共同前版供追溯。尚未裁决或复查的范围由归并状态继续限制。另有任务、证据仍使用已替代版本时要单独复查。按提交回看已核准内容时，即使后来出现争议，也可在 `held` 下读到该版，操作仍受限。废弃只有在该版检查通过后才截断回溯，同页其他目标仍按自己的生效记录展示。

解析所得的参考主张可从 `work materials` 或决定与候选的 `origin.records` 核对。没有提议时不据此推断业务范围。接管时产生的大批候选关联在阅读版按页计数。去掉 `--read`，按 `view.index` 找到本页，查 `candidates[].after`、`conditions`、`exceptions` 和 `origin.point`，逐项核对主张与原文位置。
