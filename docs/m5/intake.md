# 首份仓库资料与本地接续

[返回 M5](README.md) · [规格](specs/M5-06.md)

**首次暂存只登记参考。** 新路径在当前提交中尚不存在时，向 `work collect` 传入 `origin=repo`、仓库相对路径和 `version` 对应的完整暂存 blob。工具核对索引中的普通文件，按原始字节去重，返回 `gap=unread` 和空片段清单。提交后以新用途和 `prior` 固定原件，逐片分析，再复查影响。旧引用保留 `UNPINNED_SOURCE`。

## 在临时仓库演练

从工具仓库根目录在同一 Bash 会话按顺序执行。以下步骤只在新建样本内提交。真实项目沿用已核准的固定起点、监控范围和原有钩子，按封存回执选择完整批次。每次仅暂存本次所需文件，先审查差异。不得移动起点来跳过未处理资料。

### 建立固定起点

```bash
set -euo pipefail
TOOL="$PWD"
DEMO="$(mktemp -d)"
cd "$DEMO"
git init -q -b "codex/$(date +%Y%m%d)-test-intake"
git config user.name Fixture
git config user.email fixture@example.invalid
loreactor_cli() { PYTHONPATH="$TOOL" python3 -P -B -S -m loreactor "$@"; }
intake_value() {
    python3 -P -B -S -c '
import json, sys
value = json.load(sys.stdin)
for key in sys.argv[1:]:
    value = value[int(key)] if isinstance(value, list) else value[key]
print(value)' "$@"
}
loreactor_cli project init
git add -- .loreactor/project.json
git diff --cached --check
git commit -qm "test-initialize intake fixture" -m "- Save the isolated marker"
BASE="$(git rev-parse HEAD)"
AT="$(date +%Y-%m-%dT%H:%M:%S%z)"
```

### 暂存并首次提交

样本每轮只有一个新批次。`inspect-tree` 同时检查显式选择的操作和 Git 树。钩子应运行相同命令并传递失败状态，不能从暂存区反推预期批次。

```bash
commit_intake_batch() {
    local batch
    batch="$(loreactor_cli work seal | intake_value batches 0)"
    git add -- .loreactor/records
    git diff --cached --check
    git diff --cached
    loreactor_cli inspect-tree --staged --base "$BASE" --watch docs --batch "$batch"
    git commit -qm "$1" -m "- Preserve the checked example batch"
    loreactor_cli inspect-tree --ref "$(git rev-parse HEAD)" --base "$BASE" --watch docs
}
mkdir docs
printf '%s\n' '离线预览仅展示最近七日的记录。' > docs/guide.md
git add -- docs/guide.md
BLOB="$(git rev-parse :docs/guide.md)"
V="$(loreactor_cli work resume | intake_value version)"
loreactor_cli work collect <<JSON
{"op":"staged","expect":"$V","at":"$AT","origin":"repo","locator":"docs/guide.md","version":"$BLOB","context":"首份参考资料","purpose":"参考","requirements":["R01"]}
JSON
commit_intake_batch "test-register the staged guide"
FIRST="$(git rev-parse HEAD)"
loreactor_cli query trace staged --ref "$FIRST"
loreactor_cli legacy scan "$BASE"
```

此时 `blocking` 应列出新增资料。首次检查通过仅说明资料获准入库。若工作区内容不同，使用 `git show "$FIRST:docs/guide.md"` 查看受检版本。

### 按提交固定并复查

以下样本只有一个差异、一段文字。实际操作按路径和版本核对差异编号，检查所有未覆盖片段。只有确认规则保持原状时才使用 `retain` 与空决定列表。涉及业务修改时按[旧分支接入流程](../m4/work.md)补齐提案、决定和复查。

```bash
SCAN="$(loreactor_cli legacy scan "$BASE")"
KEY="$(intake_value items 0 key <<<"$SCAN")"
V="$(intake_value version <<<"$SCAN")"
PINNED="$(loreactor_cli work collect <<JSON
{"op":"pinned","prior":"staged","expect":"$V","at":"$AT","origin":"repo","locator":"docs/guide.md","version":"$BLOB","context":"核对首份提交","purpose":"参考","requirements":["R01"]}
JSON
)"
V="$(intake_value version <<<"$PINNED")"
PART="$(intake_value fragments 0 id <<<"$PINNED")"
LEARNED="$(loreactor_cli work learn <<JSON
{"op":"point","use":"pinned","expect":"$V","at":"$AT","claim":"展示最近七日记录","conditions":"离线预览","position":"第一行","fragment":"$PART"}
JSON
)"
V="$(intake_value version <<<"$LEARNED")"
CAPTURED="$(loreactor_cli legacy capture <<JSON
{"before":"$BASE","key":"$KEY","expect":"$V","at":"$AT","purpose":"参考","requirements":["R01"]}
JSON
)"
test "$(intake_value use <<<"$CAPTURED")" = pinned
V="$(intake_value version <<<"$CAPTURED")"
loreactor_cli legacy review <<JSON
{"before":"$BASE","key":"$KEY","expect":"$V","at":"$AT","mode":"retain","actor":"fixture","proof":"核对示例的七日限制仅作参考","decisions":[]}
JSON
commit_intake_batch "test-review the committed guide"
loreactor_cli legacy scan "$BASE"
loreactor_cli query trace point --ref "$(git rev-parse HEAD)"
loreactor_cli project before-switch
```

最后检查 `blocking=[]`、`safe=true` 和 `nodes.point.originals[0]`。该项须给出首次提交、路径、blob、片段、行号和正文。

## 拒绝与恢复

| 所见结果 | 处理方式 |
| --- | --- |
| `SOURCE_CHANGED` 或 `TREE_CHECK_FAILED` | 核对索引中路径、普通文件类型、blob 与完整批次。撤件、错版、链接或多带未登记资料均需处理。仅修正工作区不能改变索引。旧路径的修改仍走换版复核。 |
| `UNPINNED_SOURCE`、`ANALYSIS_REQUIRED` 或 `blocking` 非空 | 读取已提交原件，补齐固定用途、逐片分析与复查。暂存用途不能直接作为解析依据。 |
| `LOCAL_INDEX_MISSING`、`LOCAL_INDEX_INCOMPLETE` 或 `INDEX_UNREADABLE` | 停止写入，保留工作树和 `.loreactor/local`。从同一工作树的完整备份恢复正确索引，再用 `work resume` 核对 pending 和 local。可用 `query snapshot --ref "$FIRST"` 独立检查已提交记录。Git 无法找回从未封存的本地内容。 |
| `project before-switch` 返回 `safe=false` | 按提示核对 held、local 和 gaps。回原分支完成真实待办，再封存和提交。切换后运行 `project open`。工具只在能核实原分支归属、整批清单和每项记录时解除已提交批次，不把其他分支内容导入当前视图。 |

在工具仓库根目录运行 `python3 -B -S docs/m5/tdd/M5-06.py` 和 `python3 -B -S docs/m5/checks/intake.py` 可重放正反例。
