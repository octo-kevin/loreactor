# 只读查询

在目标仓库根目录用 `PYTHONPATH=/工具仓库绝对路径 python3 -P -B -S -m loreactor query` 加以下子命令。工具与资料同仓时可将路径写为 `"$PWD"`。-P 确保目标仓里的旧包不会覆盖指定工具。所有命令默认只叠加本工作树、本分支尚未提交的记录。传 `--ref <Git 引用>` 只读固定提交，传 `--expect <version>` 拒绝换版。

## 固定版本

- `snapshot` 输出仓库、分支与工作树、规则、批次、提交、操作清单、未提交项、核准依据和缺件。健康只说明材料一致，未核准项目的 binding 为空。
- `snapshot --ref HEAD` 返回提交快照。后续跨页查询可用其完整 commit 和 version。历史查询不打开本地库。相同 Git 历史在新副本能重建。当前查询另外固定工作树路径和本地操作内容。
- `healthy=false` 时查看 gaps 和 conflicts。保留同 ID 两种内容供核对，均不作为有效记录。缺件不会由其他工作树填补。只读查询不自动接管；已封存副本的恢复方法见 [M1.6 移交](../m1/handoff-16.md)。

## 定位需求

- `lookup --id R04` 精确找编号。`lookup --text 滚动更新` 按连续文字查标题、别名、规则、条件和片段，忽略大小写。`--tag` 可多次传入，所有过滤条件取交集。
- `lookup --source docs/requirements.md --line 99` 按原位置查用途。也可用 `--fragment` 指定片段。返回 matched 命中字段、scope、status、sources 和可追踪的 ref。资料已登记却未关联时返回 unlinked，无匹配返回 no_match。
- current 是当前可查候选，包括待核关联。history 是复刻过程或已退出的版本。多义保留全部，不能据排序选用。`--limit 10` 后原样重复条件并加 `--cursor <next>`，直到 next 为空。版本或条件变动返回 STALE_CURSOR。

## 当前依据

`effective R04 --scope web` 按稳定需求 id 和目标 target 分组。scope 可记录单个端或端列表。project 或 * 表示通用，查询默认展开各已知范围。修订采用 kind=revision，确认状态 confirmed，supersedes 只列该目标同范围的直接旧 ref。未涵盖的范围继续使用原值。废弃用 retired 的后继。M1 原件只从核准投影进入，候选片段单列。

- effective 每条保留 area、ref、来源、规则、共享约束、例外和 criteria 条件标识。pending 与 inactive 供复查。冲突时 disputes 返回双方，last 为可确定的最近共同依据，仅供核对。缺版、成环和空值均不能默认通过。
- kind=outcome 只计入 claims 声明。kind=evidence 需要相同 id、revision 引用和适用范围，criterion 指向条件，有 verified 状态和 proof 引用才列入该项 evidence。missing 列出无证据条件。查询不签发验收。

## 沿版本取证

`trace <ref> --depth 1` 从 lookup 或 effective 的 ref 展开一层。nodes 保留加工记录和 originals，edges 给出引用或同一复刻序列里的前版关系。compared_history 仅说明复刻对照，不说明采纳。more 可继续查询，revisited 表示已访问。breaks 包含断点。只读取该提交祖先中的原提交、对象和区间，current_paths 仅列同一对象现在出现的路径。外链未转存时不能还原原文。

`diff <旧ref> <新ref>` 输出 files 原件与行级变化、fields 结构字段和 basis 加工规则、基线及仍用旧版的直接引用。多份附件按记录顺序对照，换序须核对路径。location 表示所取文字相同但定位已变，content 的含义仍需复查。二进制件只比对象。

## 谁还在改

`activity R04 --scope web` 聚合 proposal、analysis、task、boundary、recheck、outcome 和 issue 记录。变更用 change_id 关联，每个提议只改一个 target。shared 列共享目标。基线、当时分支和提交、操作身份、前后引用及未提交标志随结果返回。direct、shared、linked 分别代表直接、重叠和引用，重叠仅是线索。

decision 在同一变更中引用提议并指定目标和范围，或在处理记录的 closes 数组中列出要结束的操作。归档 change 只结束相应提议。active、closed、uncertain 分列活跃、已决与缺定位项。rules 与 evidence_gaps 另列规则和缺证。

## 影响清单

`impact <旧ref> [新ref] --scope web` 沿 refs 和 depends 反查，路径每段取适用范围的交集。review 是待复查项，stale 仅说明证据需要重核。历史、废弃和 supersedes 在 stops 中解释。display 只列入 redraw。缺少显式引用的共同目标列在 possible，由 Agent 核查。visited 是实际扩展的对象与范围对数，inspected 是本次构造索引的记录数。

只在 equivalence 操作有 before、after、适用范围、理由 reason 和 verified 结论时采用 relocate，保留原始位置。未核对内容时 certain 为假。影响清单本身不授予执行许可。

## 动作限制

`eligibility R04 --scope web [--checks 文件或-]` 返回 allowed、required、reasons 和解除建议。read、supplement、review 供查阅、补证及处理问题。implement、accept、publish 分别表示实施、验收和发布。缺现行依据、争议、受影响的未知状态及未复查的依赖默认限制后三项。即使通过也仍需任务审批和验收。

默认检查仅包括本地快照及其依据。启用额外检查的项目须由接入层提供完整策略，例如下例。version 和 repository 必须取自同次 snapshot。results 只接受匹配规则、版本、仓库和适用范围的通过结果，多个匹配项都须合格。blocks 用于传入未决项。对应的 decision、proof、reviewed_version 和范围齐备后才可视为 reviewed。Python 调用可传 impacts 追加只读待核清单。此处不查询远端，也不验证输入提供方的身份。

```json
{"required":{"ci":"gate/1"},"results":[{"name":"ci","rule":"gate/1","repository":"<repository>","version":"<version>","scope":"web","status":"pending"}],"blocks":[]}
```

## 准备上下文

`context R07 --purpose develop --budget 1800` 返回 JSON。`--read` 只看中文摘要，`--purpose` 可选 plan 规划、analyze 分析、develop 实施、review 复核。`--checks` 与 eligibility 用法相同。预算以阅读视图字符数计。例外、禁止项、边界、缺证与限制保留，必要条件超限会标出 over_budget。

完整结果中 facts 是按范围的当前依据，pending、active、review 与 disputes 分别列出待核、进行中、旧依赖和冲突。dependencies 列直接关联，证据引用随条件返回。根据 expand.refs 用 `trace <ref> --expect <version>` 展开。查历史用 `lookup --id <id> --expect <version>`。若 expand.git_ref 非空，两者都加 `--ref <完整提交>`。同树未提交答复换版会拒绝拼接，需要重取上下文。

结构化摘要用 pending_total 标出待核总数，pending 只展示前四个引用。按需用 `effective <id> --scope <范围> --expect <version>` 取回所有待核项。历史提交仍需加 `--ref`。活跃任务、约束和行动限制不受此预览上限影响。
