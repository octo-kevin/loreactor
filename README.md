# loreactor

Cultivate knowledge. Engineer consistency.

Loreactor 是一套以需求点为中心的轻量级项目知识管理规范与工具，帮助团队和 AI 追溯需求、界定任务，并用实际成果核对验收条件。

## 从这里开始

使用 Git 和带 SQLite 的 Python 标准库。项目中的原件与分批记录随 Git 传递，工作树上的 SQLite 索引可重新建立。需要复查历史版本时请使用完整克隆。在本仓库根目录运行以下只读命令。

```sh
python3 -B -S -m loreactor --help
python3 -B -S -m loreactor query context R05 --ref HEAD --scope M5-technical --purpose review --read
python3 -B -S -m tools.verification --task M5-07
```

第二条读取 R05 的 M5 技术条件。第三条只查已登记的技术交付和原始凭证。两者都保留用户终验状态。团队页来自经核对的接收提交，手头的变更可用当前工作树查询。

| 现在要做的事 | 阅读入口 |
| --- | --- |
| 接管已有资料、从 Git 恢复 | [首次接管](docs/m1/cli.md)及[资料覆盖与独立复查](docs/m1/coverage.md) |
| 初始化空项目、处理晚合入的文档和分支冲突 | [协作操作](docs/m4/work.md)及[首份资料的提交与接续](docs/m5/intake.md) |
| 让新会话找到当前有效要求 | [按范围查询、追溯、判断能否行动](docs/m2/query.md) |
| 从讨论推进到交付 | [操作手册](docs/m3/work.md) · [单任务 SDD 与 TDD](docs/sdd-tdd.md) · [研发材料怎么管理](docs/m5/materials.md) |
| 复核本次修正 | [自举结果和验收入口](docs/m5/acceptance.md) · [M5 任务图](docs/m5/README.md) · [审计结论](docs/m5/review.md) · [复查命令](docs/m5/verification.md) |

在其他项目使用时，在目标仓库根目录以 `PYTHONPATH=/工具仓库绝对路径 python3 -P -B -S -m loreactor --help` 指定受信工具。接管必须保留旧决定、来源和真实争议。工具不会自动替用户裁决业务冲突或执行最终验收。

## 设计文档

- [需求分析](docs/requirements.md)整理产品目标、首版验证场景和待决问题。
- [设计原则](docs/design-principles.md)记录已采纳的十条原则、理由和验证方法。
- [领域模型](docs/domain-model.md)说明需求点、知识、变更、决策和交付之间的关系。
- [模型验证](docs/research/domain-model-validation.md)用 Loreactor 的需求历史和 Git 工作树实验检查模型的适用边界。
- [工程设计](docs/engineering-design.md)说明如何分批保存修改记录、按需求查询活跃内容、定位重叠修改和追溯文档来源。
- [首版规划](docs/mvp.md)以 Loreactor 自举验证文档管理和文档驱动开发能力。
- [M2–M4 计划审阅索引](docs/m2-m4.md)列出 37 个任务的分工、阶段移交和 23 个产品场景的验证入口。可直接查看 [M2](docs/m2/README.md)、[M3](docs/m3/README.md)、[M4](docs/m4/README.md) 任务图。
- [M1 任务图与执行规则](docs/m1/README.md)连接 21 份单任务 SDD，说明怎样检查前驱报告、执行本任务的 TDD 并留下验收结果。
- [OpenSpec 调研](docs/research/openspec.md)对照主规格与交付行为，复盘五组并行变更实验。
