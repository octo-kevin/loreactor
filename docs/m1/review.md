# M1 开发复核索引

本页记录 `develop@522131a` 至 `3e1a87f` 的 M1.1–M1.5。[M1.6 补充计划](coverage.md)单独跟踪，不计入下列历史结果。原 13 份任务报告均已放行，覆盖 49 个 T 编号、18 个 A 编号。各任务在自己的受验版本运行，共 87 个测试方法。另有 11 项报告检查工具测试，单独计数。**最终验收待用户完成**。

## 建议先看这三处

| 复核项 | 重点 | 证据 |
| --- | --- | --- |
| [M1-06 提取](reviews/M1-06.json) | 参考、脚本预期和真实观察有无混淆 | [脱敏样本与引用](reports/M1-06.json) |
| [M1-09 差异](reviews/M1-09.json) | 需求数量不变时能否找出遗漏的 R10 条件 | [差异及双方出处](evidence/M1-09.json) |
| [M1-13 移交](reviews/M1-13.json) | 拆任务是否误拆需求、冲突有无被掩盖、能否离线恢复 | [样本逐项去向](evidence/M1-13.json) |

三处由 [本次限时授权](reviews/mandate.json) 放行，只覆盖对应 SDD、受验版本与前驱输入。授权不代表对业务事实、产品场景或合并的批准。

## 从红灯追到移交

点击任务看边界，点击报告看失败观察、绿灯证据、限制与下文，点击测试数看可执行用例。用 `git diff 红灯版本 受验版本` 定位修复。M1-01 沿用项目已有红灯。M1-06 的提取实现位于 `e591ed1`，受验版本还含授权校验。表中按任务编号列出，实际顺序以 Git 为准。

| 任务 | 交付 | 红灯 | 受验 | 报告 | 测试数 | T / A |
| --- | --- | --- | --- | --- | --- | --- |
| [M1-01](specs/M1-01.md) | 固定主线资料快照 | `522131a` | `bf95f58` | [f47728d](reports/M1-01.json) | [5](tdd/M1-01.py) | 4 / 2 |
| [M1-02](specs/M1-02.md) | 还原主线上的资料变化顺序 | `a0223b7` | `b89b699` | [abfa1f2](reports/M1-02.json) | [3](tdd/M1-02.py) | 3 / 2 |
| [M1-03](specs/M1-03.md) | 在工作树内原子保存操作和进度 | `398e423` | `7af6dcb` | [027722b](reports/M1-03.json) | [6](tdd/M1-03.py) | 4 / 1 |
| [M1-04](specs/M1-04.md) | 封存可随 Git 传递的 JSONL 批次 | `4095182` | `da4d69d` | [333143a](reports/M1-04.json) | [5](tdd/M1-04.py) | 4 / 1 |
| [M1-05](specs/M1-05.md) | 从封存批次还原操作集 | `cbd82b1` | `6fa9692` | [72b9595](reports/M1-05.json) | [6](tdd/M1-05.py) | 4 / 1 |
| [M1-06](specs/M1-06.md) | 从一个版本的资料提取可引用知识 | `f3e24a5` | `01bc3fc` | [73e10f2](reports/M1-06.json) | [4](tdd/M1-06.py) | 4 / 1 |
| [M1-07](specs/M1-07.md) | 从空记录逐次复刻知识演进 | `11d19f6` | `6f49bfe` | [cea540a](reports/M1-07.json) | [10](tdd/M1-07.py) | 4 / 2 |
| [M1-08](specs/M1-08.md) | 独立整理终点稳定态 | `017336a` | `7cc38d5` | [b362f66](reports/M1-08.json) | [5](tdd/M1-08.py) | 3 / 1 |
| [M1-09](specs/M1-09.md) | 找出复刻状态与稳定态的差异 | `7646d47` | `7b7706f` | [0a97a91](reports/M1-09.json) | [9](tdd/M1-09.py) | 4 / 2 |
| [M1-10](specs/M1-10.md) | 保存冲突处理结果并计算未解范围 | `d791930` | `b3070ec` | [cf6adbf](reports/M1-10.json) | [12](tdd/M1-10.py) | 4 / 1 |
| [M1-11](specs/M1-11.md) | 对接管提交执行只读检查 | `055e373` | `d884bc1` | [1f2d513](reports/M1-11.json) | [11](tdd/M1-11.py) | 4 / 1 |
| [M1-12](specs/M1-12.md) | 从核准记录渲染首份权威视图 | `af7d9ab` | `a808b7c` | [6073efc](reports/M1-12.json) | [8](tdd/M1-12.py) | 4 / 1 |
| [M1-13](specs/M1-13.md) | 在隔离副本完成首次接管验收 | `0110c49` | `6073efc` | [e2287a0](reports/M1-13.json) | [3](tdd/M1-13.py) | 3 / 2 |

```sh
python3 -B tools/m1_gate.py status
python3 -B tools/m1_gate.py check M1-13
git log --reverse --oneline 522131a..e2287a0
```

两个检查命令读取规格与报告。它们不重新执行任何任务测试。证据真实性仍需核对原始材料和实际产物。

## 第一次自用发现了什么

首轮移交报告为 `aa92727`，使用说明补齐至 `9989f9e`。固定样本里的 TDD 文件没有经历后续修改。用完整的 `9989f9e` 首次自用时，59 次提交、100 个源文件、42 个任务附件让这个缺口显现。**六个测试文件虽已换版，历史复刻仍指向旧对象。** 暂存检查返回 1，未提交接管记录，也未追加业务裁决。见 [六组原始位置](evidence/intake-blocked.json)。

- 07、08 分别收紧历史与终点的正文识别。任务附件换版按 Git 对象判断。同页的竞争事实整组保留。普通表格、代码示例与否定句不再被误认为场景、需求或批准。
- 09、10 先核对归属及版本，再把裁决限定到原件和字段。11 检查裁决组合后的最终关联，识别文件类型变化。12 按任务分组展示完整附件和验收缺口。
- 原 07 报告变更后，09 的旧输入失效，10–13 被阻塞。逐项重新准备、执行自身测试和验收后恢复。13 的编排实现在 `de582ba`，复核使用全部新前驱已就绪的 `6073efc`。表中 07–12 的红灯为回归失败版本，初版红灯和报告可查 `git log -- docs/m1/reports`。

第二轮自用固定在 `447c069`。资料已能完整移交，另做了一次[反例检查](evidence/report-boundary.json)。在临时副本把一个 T 编号改为红灯，同时保留总评 `accepted`。任务门禁认定 `RED`，资料检查能复刻这份自相矛盾的报告。旧版视图误写成“任务报告合格”。`render/3` 改为展示原报告声明，提示独立检查任务证据。随后 M1-12 和 M1-13 重新验收。

## 移交结果

| 固定输入 | 主线步数 | 资料 | 操作 | 未决 | 待验证场景 | 恢复一致 |
| --- | --- | --- | --- | --- | --- | --- |
| `8f6744c` | 14 | 13 | 48 | 0 | 23 | 8 项，12 个文件 |
| `522131a` | 19 | 31 | 81 | 0 | 23 | 8 项，12 个文件 |

每份样本在独立副本中形成。先校准 `aaf05b2` 的 R04，再逐步复刻，另从固定树独立整理终点。对每份样本核对 10 个需求页与 23 个场景的全部组合，60 处应出现，170 处应缺席。P01–P10 的采纳范围对应设计原则第 3 行。R04 的三次内容修订和 R10 原文位置均随样本保留。文件数量和覆盖关系仅用于核对复刻完整性。

[证据清单](evidence/M1-13.json)中的 `delivery` 是**隔离包**内的提交。它属于对应的临时副本，不能在开发分支上直接检出。每次重新封存会有新的批次、提交和视图目录名。逐字节一致性只针对同一份封存记录和相同规则。

## 在空目录复查

从本开发树根目录执行。首条脚本会做一次新的隔离接管，不写入当前工作树。已有离线样本时直接将 `out` 设为含 `fixed` 和 `develop` 的绝对目录，跳过重新生成。把 `fixed` 换成 `develop` 可复查第二份样本。

```sh
set -eu
out=$(mktemp -d)
python3 -B docs/m1/acceptance/handoff.py --mainline 522131a --output "$out"
sample="$out/fixed"
scratch=$(mktemp -d)
(
  export PYTHONPATH="$PWD"
  git init -q --object-format=sha256 -b codex/20261227-test-recover "$scratch/repo"
  cd "$scratch/repo"
  git bundle verify "$sample/records.bundle"
  git fetch -q "$sample/records.bundle" HEAD
  git switch -q --detach FETCH_HEAD
  python3 -B -m loreactor check --ref HEAD > "$scratch/checked.json"
  python3 -B -m loreactor restore --ref HEAD > "$scratch/restored.json"
  python3 -B -m loreactor render --ref HEAD --checked "$scratch/checked.json" --output "$scratch/view"
  diff -qr "$sample/view" "$scratch/view"
)
```

两个项目样本均未使用模拟裁决。M1-13 的冲突注入与主线前进仅在 [测试副本](tdd/M1-13.py) 发生。后续正式接管还需要按规划验证 M2 新会话接手能力。
