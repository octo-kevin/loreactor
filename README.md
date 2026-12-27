# loreactor

Cultivate knowledge. Engineer consistency.

Loreactor 是一套以需求点为中心的轻量级项目知识管理规范与工具，帮助团队和 AI 追溯需求、界定任务，并用实际成果核对验收条件。

## 试用 M1

M1.1–M1.5 已完成两份隔离样本的接管演练，等待用户最终验收。[M1.6 资料分析覆盖](docs/m1/coverage.md)已列入计划，待实现。正式入口保持不变。在仓库根目录使用 Python 标准库和 Git 即可运行。以下命令只读。

```sh
python3 -B -m loreactor --help
python3 -B -m loreactor scan --ref HEAD
python3 -B tools/m1_gate.py status
```

- [本地接管与恢复](docs/m1/cli.md)说明如何操作隔离副本、检查批次并重建视图。
- [开发复核索引](docs/m1/review.md)列出每个任务的测试、修复提交、验收报告及待用户复核项。
- [SDD 与 TDD 开发流程](docs/sdd-tdd.md)记录已确认的里程碑职责边界、单任务开发约束和需求附件建议。

## 设计文档

- [需求分析](docs/requirements.md)整理产品目标、首版验证场景和待决问题。
- [设计原则](docs/design-principles.md)记录已采纳的十条原则、理由和验证方法。
- [领域模型](docs/domain-model.md)说明需求点、知识、变更、决策和交付之间的关系。
- [模型验证](docs/research/domain-model-validation.md)用 Loreactor 的需求历史和 Git 工作树实验检查模型的适用边界。
- [工程设计](docs/engineering-design.md)说明如何分批保存修改记录、按需求查询活跃内容、定位重叠修改和追溯文档来源。
- [首版规划](docs/mvp.md)以 Loreactor 接管自身为目标，列出四个里程碑和 M1 的任务边界与验收标准。
- [M1 任务图与执行规则](docs/m1/README.md)连接 21 份单任务 SDD，说明怎样检查前驱报告、执行本任务的 TDD 并留下验收结果。
- [OpenSpec 调研](docs/research/openspec.md)对照主规格与交付行为，复盘五组并行变更实验。
