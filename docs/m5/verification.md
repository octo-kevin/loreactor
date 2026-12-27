# 怎么判断绿灯有没有意义

[审计与修改依据](review.md) · [单任务流程](../sdd-tdd.md) · [开发资料怎么保存](materials.md)

准备任务时只读直接前驱的报告、证据与移交内容。下列回归用于交付复查，独立执行。要求本地有完整 Git 历史和已提交的受验文件，使用 Python 标准库。脚本只应在可信版本上执行。

## 复查一份报告

```sh
python3 -B -S -m tools.verification --task M5-05
python3 -B -S tools/tdd.py --task M5-05
python3 -B -S -m tools.probe_tdd --task M5-05
```

1. 第一条只检查记录。对照单任务规格、直接报告摘要、审阅、输出、红绿提交中的测试原件、方法名、结果及行为证据。从 Git 读出该任务当前生效的检查记录，逐项核对报告原件、授权意见及两轮观察。旧报告、擅自替换的输出、相同方法数的虚构方法名均不得沿用原批准。完整 M5 交付后省略选择项可查全部。M5-01 至 06 沿用各场景的对照，按[已复核清单](checks/legacy_controls.json)核验。历史 M4 的全部移交另用 `python3 -B -S -m tools.verification --m4` 在原版上复验。
2. 第二条从提交创建隔离副本，执行当前回归。按实际方法和规格中的 T 编号对照。缺项、跳过、只打印成功、非零退出或执行期间改动受验文件均不能通过。标准输出保留资料，独立检查 unittest 的结果流。
3. 第三条在两个临时副本中先跑原件，再刻意移除一处规则。在本例中让不同规则的同名计划通过，必须触发预期业务断言。仅进程失败、其他断言、语法错误、变异锚点失效均不能算检出。

M5-07 起，行为复核按 `behavior/1` 留存场景、规则、错误、复现命令、基准、预期及实际信号、证据和结论。报告中只接受预期断言或具体拒绝原因。结构、摘要相符只能证明内部一致，不能排除共同错误。抽查必须回到独立原件和真实输入。技术交付仍与用户验收分开。

## 复查整批

```sh
python3 -B -S tools/tdd.py --list
python3 -B -S tools/tdd.py
python3 -B -S -m tools.probe_tdd
python3 -B -S -m tools.probe_tdd --handoff
python3 -B -S -m tools.probe_tdd --bootstrap
python3 -B -S -m unittest tools.test_m1_gate
for name in delivery intake impact technical recovery
do
    python3 -B -S "docs/m5/checks/$name.py" || exit 1
done
```

`--list` 显示任务、运行版本和脚本。可重复传 `--milestone M1` 等限制范围。用 `--lane current` 或 `--lane historical` 分开查看。全套默认跑两组。回归与定向变异可以各传 `--output` 指向仓库外不同且尚不存在的目录，保存命令结果、原始日志和摘要。默认对照七个本批风险点。另用 `--handoff` 回放原审计中漏检的六个错误，分别针对查询示例、发布清单和归档复核。M4-13.2 已按现行的两份影响范围调整替换位置，保留“只复核一项即结案”的错误。`--bootstrap` 独立测试自举验收器能否发现缺少计划审阅、通过改写路径复用证据以及两端都遗漏争议。变异只覆盖[登记的错误](../../tools/probe_tdd.py)，不可推算正确率。

| 原始任务 | 历史复现 | 当前版本怎样保持同一业务断言 |
| --- | --- | --- |
| M1-11 至 13 | 在 `3e1a87f` 运行原脚本 | [补齐覆盖、独立复核与归属前提](checks/current_m1.py)，仍检验导出、暂存、恢复及移交 |
| M3-10 | 在 `dc1231c` 运行原脚本 | [先验证拒绝，再逐项评估](checks/current_m3.py)任务、证据与区间。原本的隐式复用仍须被拒 |

## 需要原始演练资料的检查

从仓库根目录运行 `python3 -B -S docs/m5/checks/team_replay.py .loreactor/acceptance/m5/inputs 新输出目录` 核对旧接管样本。使用 `python3 -B -S docs/m5/checks/replay_impact.py 旧自举目录` 核对旧笔记和换版依赖。这些演练需要本地原件，与无需原件的持续回归分列。不要将演练中的裁决应用到生产资料。
