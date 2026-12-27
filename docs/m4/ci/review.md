# 从 CI 报告定位资料并核对撤销范围

这次复核对应 [项目接入规范](README.md) 和 [M4-10 的独立观察](../evidence/M4-10.json)。示例是隔离项目。先把项目已知的接收基线、受检提交和工具目录分别设为 `BASE`、`RECEIVED` 和 `TOOL`。

## 报告只有路径和片段编号

`UNREVIEWED_MATERIAL` 没有已登记的操作时，`locations` 可以为空。此时先查 `problems[].path`、`key` 和 `fragments`，再查源文件的行号。

```sh
PYTHONPATH="$TOOL" python3 -P -B -S -m loreactor legacy scan "$BASE" --after "$RECEIVED"
```

按同一资料的路径和变更键寻找对应片段，再按片段编号取原文的起止行。以本次审阅的 `atlas/ice.md` 为例，两个片段对应第 1、2 行。若无法匹配，先核对检查基线和 Git 对象，保留缺口。若报告列出竞争修改，则从 `ops` 和 `locations` 查各批次与操作行。保留原报告，另行收录、裁决或纠正并重检。

## 配置已经被其他人改过

保存首份建议的 `patch[].job` 原值和 `remove[].expect`。从当前平台作业还原相同字段，确认作业键、触发条件及全部字段都未改变。可以直接比较规范化对象，或用 `loreactor.codec.digest(job)` 核对原摘要。下面以只含规范化作业对象的 `job.json` 为输入。

```sh
PYTHONPATH="$TOOL" python3 -P -B -S -c 'import sys; from loreactor.codec import loads,digest; print(digest(loads(sys.stdin.buffer.read())))' < job.json
```

只有原提案中的新增作业才有移除建议。摘要变化、原始条件无法完整还原、另有依赖或已有作业被复用时，不自动删除。本次复核分别验证了已修改的作业保留、未修改的可复原到原始配置字节。停止使用必需检查还需项目负责人另行审阅。
