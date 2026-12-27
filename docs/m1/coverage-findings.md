# 核对覆盖与同版冲突

把同一原件的 `snapshot`（fragments）、`history`（coverage-history）、`analysis`（analyze）和 `review`（semantic-review，未复查填 null）组成对象，交给 `python3 -B -S -m loreactor coverage-findings` 的标准输入。可用 `owners` 列出接受的需求 ID。只定位差异，正式放行另执行 check。

不同知识以 `target` 标记作用对象，`scope` 标记范围，项目级范围使用 project。`value` 仅用于已有可比较值的规则，如 stop、warn。条件、例外、范围或自然语言出现分歧时保留待查。补充 `relations` 数组时每项需提供当前 `analysis_id`、两个知识 ID 组成的 `points`、`actor`、`reason` 和 `relation`。关系分 equivalent、disjoint、conflict 与 unknown。相反的明示值不因一句“同义”而消失。

`differences` 沿用 history、baseline 双侧结构。缺侧为 null，同版冲突两侧各给出一项主张。`source` 绑定原件 Git 提交、对象版本、行号和片段，`affects` 指向需求，`remedy` 给出处理方向。阻塞项和提示分别列于 blocking、warnings。输入顺序不会改变同一位置与内容的差异 ID。普通参考缺口仍需有独立判明用途的依据。
