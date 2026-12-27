---
name: loreactor-plan
description: Plan and review a Loreactor milestone or revise task boundaries. Use for scoping tasks, mapping requirement criteria, verifying handoffs and recording plan approvals before writing specifications.
---

# 编制计划和粗审任务边界

从项目根使用 `PYTHONPATH=/工具根目录 python3 -P -B -S -m loreactor work`，动作放在 work 后，JSON 对象从标准输入传入。输入样例见 [操作手册](../../docs/m3/work.md)。

1. 用 resume 查版本，用 query context 的 plan 视角确认每个需求的当前范围、版本、条件和未结限制。先处理 rechecks。每个任务都要有实际适用的 criteria，可有多项。展示与隔离可为两个任务，沿用同一个需求编号。不得擅拆需求。
2. 明确 batch 和每个里程碑的目标、排除项、入口、出口和交付物。按可独立验收的工作拆分，列出任务 id、stage、goal、可修改的 allow 和须保留的 keep、是否需要主观验收 human、预期下文 outputs。inputs 用前驱编号到资源名数组表示。跨阶段从出口到入口，只能取对方声明交付的资源。已有上游不在本计划时，另给 external 字典，每个编号包含已验报告的 SHA-256 摘要 report 和 outputs。
3. 调用 plan 保存草案，核对 order、uncovered 和每个任务的上下游、范围及排除项。向人类展示计划版本和边界，保留原意见。确认范围进 approve，退改项进 rework，其余留待确认。用 plan-review 提交这一次真实答复。不可将技术复核授权当成业务计划审阅。
4. 修订用新 op，原 batch 和 prior 指向上一版。变动项和受影响下游重新审阅。用 plan-status 核对 ready、review、gaps 和 blocked_by。获准计划供起草规格。当前不执行任务，不授予代签权限。
