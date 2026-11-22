# 项目提供的要求键

以下配置可选。缺省继续使用原有 manifest 身份、Markdown 标题、CSV 或 HTML 物理行及现有匹配顺序。

```yaml
requirement_keys:
  type: command
  command: [python, tools/requirement_keys.py]
  inputs: [tools/requirement_keys.py, docs/retired-table-map.json]
```

收集和 `--plan` 各运行项目命令一次。参数按数组传递，末尾追加临时请求 JSON 文件的绝对路径。
进程在工程根运行，标准输入为空，参数不经 shell。Windows 拒绝将 `.cmd` 或 `.bat` 作为可执行文件。
命令超时为 60 秒，超时终止命令树。标准输出与标准错误各限 8 MiB，超限终止。标准输出只写一个 UTF-8 JSON 对象。
启动失败、非零退出、无效响应或依赖文件缺失会报出原因并退出。所有报告产物在写盘前完成序列化与 UTF-8 编码。
响应的行号必须是文件内的物理行号，响应字符串必须能按 UTF-8 编码。
`inputs` 为工程根相对文件路径，填写命令脚本、映射及其他本地输入。命令数组、依赖的字节指纹和现行锚点表指纹参与增量判断。
单报告 `--report` 只核语法。`--carry` 保留基线身份和快照，这两个入口及显式历史重汇总均不执行命令。

请求示例（省略的历史文件信息由 `"file": "unknown", "line": 0, "end_line": 0, "detail": ""` 表示）。

```json
{
  "version": 1,
  "docs_root": "/absolute/design",
  "baseline": [{"key": "old-table#r5#12345678", "file": "legacy.csv", "line": 5, "end_line": 5, "detail": "名称列"}],
  "current": [{"file": "data/table.html", "line": 42, "end_line": 55}]
}
```

`baseline` 按输入行顺序排列。文件、起止物理行和 `detail` 来自第一条出处，`detail` 是行号后的文本。
收集器优先从同轮报告中按行号及内容核对完整出处，缺失时用 RUN 自带的文本。计划和无基线收集的基线数组为空。`current` 是本轮有起止两行的出处数组，计划时为空。

命令返回的键值示例。

```json
{
  "version": 1,
  "files": {
    "data/table.html": {
      "identity": "items",
      "anchors": {"42": "record/A/name", "55": "record/B/name"},
      "ambiguous": {"43": "一行含多个字段"}
    }
  },
  "migrations": {"0": {"file": "data/table.html", "line": 42}},
  "current": {"0": {"anchor": "category/names"}}
}
```

- `files` 的路径相对 `docs_root`。`anchors` 按正物理行号提供稳定锚点，可用 `ambiguous` 登记歧义行及原因，同一行只能归一处。
  文档身份和锚点为非空字符串，排除井号、竖线和换行。歧义行在收集时明确报错。未登记的单行以及未参与项目锚点的文件沿用默认键。
- `current` 按零基索引为本轮登记文件的范围给出 `{anchor}` 或 `{reason}`。理由会提示分析者改用唯一出处。跨记录范围由项目判断是否存在唯一共同地址。
- `migrations` 按基线零基索引给出 `{file, line}`、`{file, line, end_line}` 或 `{file, line, end_line, anchor}`。
  结构化范围附稳定 `anchor`，Markdown 范围核对实际行后按最近标题铸键。无关行省略，无法解析的相关行返回 `{"reason": "旧出处歧义"}`。
- 明确待核优先于任何配对。可迁移旧行按基线原 `h8` 和新前缀配对，再试达到阈值的唯一措辞改写。两边均为稳定地址时，原有漂移规则不会跨地址配对。
  历史产物保留原键，待核在 `TRANSITIONS.md` 记录原键和原因。稳定率保留原键完全相同的行定义。

Markdown 迁移沿用所有正文要求共用的章节锚点，表格行用于验证旧出处能定位到现行章节。
地址内相似度沿用现行措辞改写规则，结果展示「要求键迁移并改写」，供复核核对。
项目锚点的出处请写设计根下完整相对路径，短出处的同名消歧和增量判断沿用原有规则。
