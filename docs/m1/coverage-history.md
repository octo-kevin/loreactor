# 沿第一父链复刻覆盖记录

运行 `python3 -B -S -m loreactor coverage-history --ref <固定版本> < notes.json`。输入对象的 `notes` 数组按提交登记单版 [分析](../../skills/loreactor-extract/references/analysis.md)，可选 `rules` 以完整提交号指定从该步开始使用的加工规则名。缺输入的新增段保持待分析。只给终点输入不会填补以前的决定。

每个 `steps` 元素记录输入摘要、上一步、规则和版本。`analyzed` 表示显式登记，`kept` 统计原位沿用，`reuse` 从新位置指回旧位置，`removed` 列出退出的位置，`pending` 是本步新增或改变的待核项。总欠项以末端 `items` 中未完成的行为准。`impact.origins` 指明依据发生何种变化，`points` 和 `requirements` 只追随 `depends`，不沿 `display` 扩散。拆合导致旧位置失配时保留候选与旧版，不推断等价。

每步的 `coverage.step` 及其分片与本地进度在一个事务中落盘。重复相同输入自动接续。执行 `export` 后，新的工作区可 `restore` 后续跑。只读时将 `inspect` 还原的操作序列和末步 ID 传给 `loreactor.coverage_history.read_history(rows, id)`。按上一步 ID 可以还原任意历史时刻。`track(ref, repo, write=False, notes=...)` 从原件全量重算，供比对。复刻不执行采纳，也不访问独立复查结论。
