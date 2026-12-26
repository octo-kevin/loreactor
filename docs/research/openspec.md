# OpenSpec 调研记录

2026-12-26 · [OpenSpec v2.4.2](https://github.com/Fission-AI/OpenSpec/releases/tag/v2.4.2) · [源码快照 4f28a56](https://github.com/Fission-AI/OpenSpec/commit/4f28a56a994ddbcdd647c1639036ab8c8b6d62a6)

这次调研关注两个问题。只读主规格能否了解当前交付？两项独立修改能否在归档后同时保留？以下结果仅适用于所测版本和路径。

## 设计借鉴

- **区分长期规格与一次变更。** [主规格](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/docs/concepts.md#L26-L76)按能力组织行为要求及场景。每次变更集中记录动机、规格增量、设计和任务。归档后仍可回看当时的依据。
- **一项变更可涉及多条要求。** [一份实际提案](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/openspec/changes/archive/2026-11-27-add-apply-lifecycle-checkpoints/proposal.md#L1-L30)要求执行阶段处理特定动作，核验阶段忽略同一批动作。归档增量中的两条要求及其场景分别出现在 [Apply 主规格](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/openspec/specs/opsx-apply-skill/spec.md#L49-L97)和 [Verify 主规格](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/openspec/specs/opsx-verify-skill/spec.md#L270-L278)中。
- **分开处理生成顺序和变更影响。** [默认工作流](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/schemas/spec-driven/schema.yaml#L161-L273)中，规格和设计都依赖提案，任务依赖这两项。[更新工作流的设计记录](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/openspec/changes/archive/2026-10-19-add-update-workflow/design.md#L79-L92)解释了为何只改设计也可能需要回头复查提案。

## 主规格与交付行为

在同一版本中核对 Claude Code 初始化行为，得到三组证据。

| 核对对象 | 观察结果 |
| --- | --- |
| [初始化主规格](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/openspec/specs/cli-init/spec.md#L233-L251) | 对有适配器的工具要求生成 9 个旧命令文件。用该快照中的原文件运行 `openspec show cli-init --type spec` 仍能读到此要求，`openspec validate cli-init --type spec --strict --json` 报告 0 个问题。 |
| [规格增量](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/openspec/changes/share-skills-in-agents-folder/specs/cli-init/spec.md#L19-L46)、[发布说明](https://github.com/Fission-AI/OpenSpec/releases/tag/v2.0.0)和[测试断言](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/test/core/init.test.ts#L398-L409) | 该变更仍位于活动变更目录，要求只安装 Skill。发布说明和测试也表明旧命令文件已停止生成。 |
| 官方 Linux x64 CLI | 在另一空目录运行 `openspec init --scope project --tools claude --no-animation`，生成 7 个 Skill、0 个旧命令文件。 |

即使排除全部历史文件，主规格仍可能落后于已交付行为。读取时需要能辨认目标、实际版本和核验依据。

## 并行起草、依次归档

用两个终端的报表默认日期范围模拟局部修改。每组均在独立的临时目录内进行。

1. 在同一份主规格中把网页端和移动端都设为 30 天，分别设置首次访问场景。
2. 从这份原稿同时起草两项变更。A 只改网页端为 7 天，B 只改移动端为 14 天，另用 C 只改网页端为 14 天作对照。
3. 每份增量用 `MODIFIED` 写出受影响的完整要求块。两端共用一条要求时，未修改的场景仍携带起草时的旧值。拆分时只写目标终端的要求块，文件数量不变。
4. 按表中顺序依次运行 `openspec validate <变更名> --strict --json` 和 `openspec archive <变更名> --yes --json`，每次归档后读取主规格。

| 同一文件内的组织方式 | 顺序 | 最终网页端 | 最终移动端 | 观察 |
| --- | --- | --- | --- | --- |
| 一条要求，两个场景 | A → B | 30 天 | 14 天 | A 被旧值覆盖 |
| 一条要求，两个场景 | B → A | 7 天 | 30 天 | B 被旧值覆盖 |
| 两条要求，各一个场景 | A → B | 7 天 | 14 天 | 两项都保留 |
| 两条要求，各一个场景 | B → A | 7 天 | 14 天 | 两项都保留 |
| 两条要求，两次都改网页端 | A → C | 14 天 | 30 天 | 后一次修改生效，未提示竞争修改 |

五组共十次严格校验、十次归档，退出码均为 0。CLI [按名称定位并替换完整要求块](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/src/core/specs-apply.ts#L553-L582)，[场景检查](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/src/core/parsers/requirement-blocks.ts#L675-L714)比较名称和数量。保留原场景名并带入旧值时，这项检查无法识别行为回退。

实验只覆盖 CLI 归档，未运行 Git 分支合并或模型驱动的同步。[CLI 帮助](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/src/cli/index.ts#L624-L631)标明这条合并路径处于维护模式。[归档 Skill](https://github.com/Fission-AI/OpenSpec/blob/v2.4.2/skills/openspec-archive-change/SKILL.md#L164-L187)另有同步和核对步骤。

**对 Loreactor 的启发**　可独立改变的行为应能独立定位。即使已经拆分，归并时仍需知道双方依据的修订，才能识别同时修改同一目标的情况。两种风险需要分别验收。
