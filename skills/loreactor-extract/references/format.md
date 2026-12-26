# 单资料协议 extract/1

输入含 `source` 和数组 `points`，可选 `gap` 和 `content`。可直接用[调研](research.json)、[脚本](script.json)、[脱敏讨论](discussion.json)作为离线命令的标准输入。前两例需保留 Loreactor 样本提交。

| 字段 | 约定 |
| --- | --- |
| `source.id / path` | 稳定来源 ID 和本版路径、地址或对话定位 |
| `source.kind` | `document` 文档、`quote` 用户原话、`reference` 调研、`script` 脚本、`record` 实测记录、`link` 地址或 `attachment` 附件。只有有具体运行版本和观察的材料才标 record |
| `source.commit / version` | Git 资料给出完整提交及 blob ID。外部可读资料省去 commit，传入 UTF-8 文本 content 并以该文本的 SHA-256 十六进制值作 version。外部未读资料可用已知版本或 null |
| `source.time` | `known` 表示有当时的出处，`unknown` 仅供终点核对。外部版本摘要仅固定内容，不能证明当时可见 |
| `source.state` | `read` 已读。其余均需说明 gap。`partial` 只提取有原文的部分。`unvisited` 未访问和 `unparsed` 未解析时 points 为空。不支持的二进制保留原始定位，可另引经授权的转写 |
| `points[]` | 每项有稳定知识 id、requirement、purpose、claim、conditions 和 position。推断加布尔值 inference。position 的 start、end 从 1 开始且含末行，quote 为这几行原文，用 LF 连接，不加末尾换行 |

输出包含 rule、source、knowledge 及 gap。每个知识点保留输入字段，增加来源角色 role、用途限制 use 和 claim 与 conditions 的组合摘要 meaning。角色 expected 只代表脚本预期。observation 要求原料是实际运行记录。traceable 表示可回查，reconcile_only 仅用于终点复核。工具能核对输入和原文，无法鉴别材料作者或替人判断语义。只要调整观点或条件，摘要就会变，换句话说也需重新核对。

命令成功仅输出 JSON，不写入项目。失败时返回非零退出码，标准错误含 code。QUOTE_MISMATCH 表示位置或文字不符，SOURCE_MISMATCH 表示外部文本与版本不符，UNREADABLE_SOURCE 表示无法按 UTF-8 读取。禁止把脚本断言、网页标题或推断升级为已交付事实。
