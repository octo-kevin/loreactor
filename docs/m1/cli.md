# M1 本地接管与恢复

在有完整 Git 历史的隔离副本中运行。仅依赖 Git、Python 标准库及其 SQLite 支持。本轮环境为 Git 2.53.0 和 Python 3.14.4。用 `-B` 避免生成字节码。所有命令在仓库根目录执行。程序输出 JSON，错误写入标准错误并以非零状态退出。

## 首次接管演练

从开发分支根目录开始。示例将工具与测试项目分开，测试项目固定在 `522131a`。把输出放在临时目录，避免作为新资料进入 Git。即使有多份稳定态资料，仍要沿第一父提交逐次复刻，独立整理终点，再对照。

```sh
set -eu
run=$(mktemp -d)
tool="$PWD"
base=$(git rev-parse --verify '522131a^{commit}')
git clone -q --no-local --no-checkout "$tool" "$run/project"
(
  export PYTHONPATH="$tool"
  cd "$run/project"
  git switch -q --detach "$base"
  python3 -B -m loreactor scan --ref "$base" > "$run/inventory.json"
  python3 -B -m loreactor replay --ref "$base" > "$run/history.json"
  python3 -B -m loreactor baseline --ref "$base" > "$run/baseline.json"
  python3 -B -m loreactor compare --history "$run/history.json" --baseline "$run/baseline.json" > "$run/diff.json"
  python3 -B -m loreactor reconcile --history "$run/history.json" --baseline "$run/baseline.json"
  python3 -B -m loreactor review > "$run/review.json"
  python3 -B -m loreactor export > "$run/batch.json"
  python3 -B - "$run/batch.json" <<'PY'
import json, subprocess, sys
with open(sys.argv[1], encoding="utf-8") as stream:
    plan = json.load(stream)
paths = [plan["manifest"], *(item["file"] for item in plan["parts"])]
subprocess.run(["git", "add", "--", *paths], check=True)
PY
  git diff --cached --check
  python3 -B -m loreactor check --staged > "$run/checked.json"
  python3 -B -m loreactor render --staged --checked "$run/checked.json" --output "$run/view"
)
printf '%s\n' "$run"
```

查看 `view/index.md`、`diff.json` 的差异和提示、`review.json` 的未决集合。以上脚本只暂存新副本内的清单与分片，没有提交。若需查看已经提交且可移交的样本，见 [离线恢复步骤](review.md)。后续主线变化可通过 `git diff --name-status "$base" HEAD` 单列，原结果只适用于固定起点。

## 资料与冲突

- 扫描登记各类已提交文件。内置提取器针对本项目的编号标题、场景表、任务附件。非结构化材料需由 Agent 按 [提取 Skill](../../skills/loreactor-extract/SKILL.md) 解析，保留原文位置与缺口。检查通过不能说明任意输入都已被理解。
- `replay --notes` 从标准输入读以完整提交 ID 为键的注记数组映射。位置、原文和用途按当时版本校验。相同资料、规则和注记可重跑接续。时间未知的补充仅在 `baseline --supplements` 中按提取输入数组提供。
- 复刻遇到冲突继续保存。复刻后查看 `review` 的 `unresolved`。材料确有裁决时，用 `decide` 和 `recheck` 各从标准输入追加一个 JSON 对象。核对原始授权，禁止替人填写裁决。详见 [字段及范围校验](../../loreactor/review.py)。
- 决定指向冲突操作 ID，带原范围、版本、选择、原因和人类确认原件的定位。复查指向决定 ID，带通过或失败、复查人和证据。补齐后再次导出并暂存新增批次。未解冲突、缺片或来源变化会使 `check` 失败。

## 版本和阻塞条件

当前接管使用 `replay/2`、`baseline/2`、`compare/2`、`review/2`、`check/2` 和 `render/3`。历史和终点输入要来自同一提交，各自使用对应的规则。复查旧样本应配套使用当时的工具版本。换版演练另用空副本，保留旧的记录、报告与未决项。

本阶段仅验证已有项目首次接管。未发现可定位的需求时检查会阻塞，必须先补齐原始依据。场景缺少有效需求、同名任务存在互斥原件、任务附件没有可关联的 SDD 时也会指出问题。文件无法解析但只作参考时可以保留提示。执行前要核对哪些材料是关键依据。

**任务验收另查。** `check` 检查资料还原、冲突与归属。任务附件只展示原报告中的声明。针对 Loreactor 自己，另在受验开发版本运行 `python3 -B tools/m1_gate.py check M1-13` 核对原移交的任务图、测试结果字段、证据和授权。含 [M1.6](coverage.md) 的交付另查 `python3 -B tools/m1_gate.py check M1-21`。通用接管不会自动执行被接管项目的测试脚本。

## 提交与重建

每个工作树的 `.loreactor/local/` 只放本地状态。提交前审阅 `git diff --cached`，确保记录和引用可共享。只传递 `.loreactor/records/` 下的清单及全部对应 JSONL 分片。默认每片最多 1,000 条、1 MiB，单条过大时需审查内容并显式调整 `--max-bytes`。中断后可用 `export --batch 批次编号` 恢复同一批次。

下列命令适用于**已经提交接管记录**的副本。在仅含旧项目源码的副本中，沿用上面设置的 `PYTHONPATH`。先检查提交，再按需重建工作树本地库。渲染也可直接从提交进行。

```sh
out=$(mktemp -d)
receipt=$(git rev-parse HEAD)
python3 -B -m loreactor check --ref "$receipt" > "$out/checked.json"
python3 -B -m loreactor restore --ref "$receipt" > "$out/restored.json"
python3 -B -m loreactor render --ref "$receipt" --checked "$out/checked.json" --output "$out/view"
```

`check --staged` 可供临时 pre-commit 钩子调用，`check --ref` 可供只读 CI 使用。当前只支持一次接管的明确复核入口，尚未安装用户钩子、配置远程 CI 或实现多分支持续归并。保留 Git 中的原始资料和对应规则版本。
