# GitHub Actions 接入验证

试验对应 [M4-11](../../specs/M4-11.md)，通用交付见 [CI 接入规范](../README.md)。两个 YAML 放在文档目录。正式项目需要独立确认事件、工具来源、检查对象及状态读取权限。

## 复现配置

从含完整历史的研发仓库根目录运行。先检查 [精简检查器提取范围](../source_subset.py)，目标是已经验收的 `e32b9e2`。命令只在临时目录写检查器副本。

```sh
T=$(mktemp -d)
python3 -P -B -S docs/m4/ci/source_subset.py "$PWD" "$T/tool"
PYTHONPATH="$PWD" python3 -P -B -S - "$T/tool" <<'PY'
import json, sys
from pathlib import Path
from docs.m4.ci import github_example as g
d = Path("docs/m4/ci/actions")
tool = g.bundle_digest(Path(sys.argv[1]))
for name in ["push", "merged"]:
    data = json.loads((d / (name + ".json")).read_bytes())
    sample = g.generate(data, tool)
    assert g.yaml(sample).encode() == (d / (name + ".yml")).read_bytes()
    print(name, sample["on"], tool)
PY
```

- [推送](push.json) 只接收 `codex/20261227-test-loreactor-ci`，取 `after`。私有库内只实跑这份 [配置](push.yml) 和独立样例。当前分支或主线的最新提交都不能替换事件中的版本。
- [合并](merged.json) 要求已关闭且确实合入 `preview/approved+v2`，取 `pull_request.merge_commit_sha`。[配置](merged.yml) 单列，保留原来的 build。仅用离线事件验证，未向平台创建或合并 PR。事件字段参见 [GitHub 事件说明](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)。
- 平台样本只使用 `--watch docs`、无接管基线、没有外部引用的 confirmed revision。遇到范围外输入应使用完整工具。精简包只为隔离测试，运行时把校验过的 20 个 Python 文件复制到临时目录。项目自行接入时要在受信通道固定工具、工作流及读者权限，不能由受检分支自己决定可信配置。

## 平台记录

| 提交 | 运行 | 观察 |
| --- | --- | --- |
| `43e87a0` | [52088656292](https://github.com/octo-kevin/loreactor/actions/runs/52088656292) | 检出失败，知识检查跳过。保留环境故障，单独处理。 |
| `17f4fe3` | [52089443736](https://github.com/octo-kevin/loreactor/actions/runs/52089443736) | 仅修正检出，S1 网页版 30 通过。 |
| `ec1a1b7` | [52089616573](https://github.com/octo-kevin/loreactor/actions/runs/52089616573) | 同报 `docs/orphan.md` 和 7、14 两个值，退出 1。 |
| `1d28db9` | [52089777202](https://github.com/octo-kevin/loreactor/actions/runs/52089777202) | 撤回孤立材料，新值 9 显式取代两者，退出 0。 |

首次运行在 SHA-256 项目中初始化为 SHA-1，三次拉取失败。后续固定 [checkout v6.0.3](https://github.com/actions/checkout/releases/tag/v6.0.3) 的 [检出实现](https://github.com/actions/checkout/blob/df4cb1c069e1874edd31b4311f1884172cec0e10/src/git-source-provider.ts)。三次业务检查使用同一配置和工具。运行前后的接收引用变化只包含测试者推送的确切提交。没有写回步骤，作业仅有 contents 读取权限，不保留检出凭据。

## 复核检查和旧工作树

逐个查看 [记录](../../evidence/M4-11.json) 的 `platform`。每项含推送前后引用、精确提交、平台两读、实际报告、工具和旧树检查。敏感日志和凭据不归档。取得受权副本后，在项目根目录用完整工具复查。

```sh
PYTHONPATH="$TOOL" python3 -P -B -S -m loreactor.ci \
  --repository octo-kevin/loreactor --commit "$RECEIVED" --name knowledge --watch docs
```

`RECEIVED` 取上表对应的完整提交。按 `digest`、`problems`、退出码和标准输出摘要与两个环境比对。第一次检出失败没有可比的业务报告。

[读取示例](../github_example.py) 由可信调用方传入只读 `get`、受信的五个报告身份字段和实际读取时间。正式认证与拉取凭据由项目配置，不放进文档。

1. 完整 API 可按 [工作流运行接口](https://docs.github.com/en/rest/actions/workflow-runs) 调 `read_push`。先独立审阅工作流文件和固定的 `workflow_id`，按接收提交和分支过滤，选最新运行和尝试。完整接口在离线样本中验证。
2. 实测的连接器按仓库、提交和 push 查找，返回中缺少提交和尝试号。`read_filtered` 要求固定 `workflow_id=470130842`，核对精确提交上的工作流原文，按唯一运行 ID 查作业，按唯一作业 ID 查日志。检查步骤必须执行，日志只接收一行 `LOREACTOR_REPORT`。前后两次运行与作业的快照都要相同。由运行号和作业号定位，禁止推测尝试号。若无法保证精确过滤或完整返回，必须停止放行。
3. 按 [共享状态约定](../../work.md#旧工作树与接收分支) 刷新接收引用与 `status.json`，运行 `cross-check S1 --scope web --action publish`。对 implement、accept 同样核对。缺结果、等待、失败及仅有新版通过时，受影响旧树保留查询和补证。把三个版本的各自结果放在一起，旧失败依然阻止三项动作。
4. 这些时间戳只证明当时的观察。重查时要从平台重新读取。离线可复核已归档的内容、版本和当时的判断，不能借旧报告给当前动作放行。

平台上的四次执行均在私有隔离测试分支。真实验证没有接触开发分支的远端或正式工作流，未执行合并。
