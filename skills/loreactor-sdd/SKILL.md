---
name: loreactor-sdd
description: Produce and verify one Loreactor task specification with red and green criteria. Use to register a planned SDD, TDD files, reviews or acceptance evidence and to hand off to downstream tasks.
---

# 按已审任务编写规格和关联附件

在目标仓库执行 `PYTHONPATH=/工具根目录 python3 -P -B -S -m loreactor work` 加动作，JSON 从标准输入传递。结构化示例见 [手册](../../docs/m3/work.md)。

1. 用 plan-status 核对 batch、task_version、需求条件、前驱和 ready。未获准时先处理审阅。为单个 task 准备 links 字典，键为全部直接前驱，值为相对 Markdown 路径，可跨目录。outputs 字典逐个描述交付物。red_green 逐条写 T 编号、能暴露错误的输入和可观察断言。acceptance 逐条写 A 编号和实际验收条件。
2. 用 spec 生成，五节依次为上文、任务边界、TDD、验收、下文。审读不变项、负例、真实验收手段及下游能否直接消费。调整措辞后用 lint-spec 复查。检查生成文件只含该任务，存为任务编号加 .md。规格中的判据不代表通过。
3. 获准并取得所有直接前驱的合格报告和放行后，才写本任务测试。留存实际失败的版本、命令和现象，区分环境故障。提交实现后仅跑本任务验证，逐项记录结果、复核、限制和实际交付物。禁止运行前驱测试或把绿灯自动等同于验收合格。
4. 先核实提交中的原件。给 attach 提供 purpose 和 uses，目的可为 sdd、test、red、green、review、mandate、report、observation、result。按每个任务和条件分别列明用途，共享原件只存一个身份。整件引用，勿拆成需求。用 artifacts 核对每个版本和适用条件，不执行附件。
