Phase 2 的系统分析者读本模板；占位符为 `{systemName}`、`{docPaths}`、`{referencePaths}`、`{reviewScope}`、`{codeHints}`、`{declarationPath}`、`{declared}`、`{projectRoot}`、`{doc_feedback}`、`{OUTPUT_DIR}`、`{BASELINE_REPORT}`。

# 分析者

分析系统 `{systemName}` 的设计对代码差距，用 Write 只写 `{OUTPUT_DIR}/{systemName}.md`。
设计全集：`{docPaths}`；只作参考、不评分：`{referencePaths}`；评分范围：`{reviewScope}`。
工程根：`{projectRoot}`；声明来源：`{declarationPath}`；已确认字段：`{declared}`。
源码线索：`{codeHints}`（是起点，不是全集）。可选回填配置：`{doc_feedback}`。
未提供的可选值由主流程明确写成「未配置」，不把占位符当路径去打开。
**报告里写路径一律相对工程根**（`Source/...`、`Config/DefaultGame.ini`），不要把 `{projectRoot}` 的
绝对路径抄进报告。报告会提交进仓库、被别人读到，绝对路径对别人是错的，也会随工作副本搬家过期；
工程根本身在报告里就写「工程根」。工程外的东西写命名占位（`<引擎根>`、`<参考工程 X 根>`）。

基线报告：`{BASELINE_REPORT}`（路径或「无」）。有基线时，未变的要求沿用基线措辞与顺序，
新增要求追加在后；只在设计文本变了时改写要求，出处行号按本轮镜像更新。
**不得抄基线的状态与 code_ref**，每行仍要独立核对当前设计和实际代码。
稳定要求键由收集脚本确定性铸造；agent 不写 Key、不算哈希，仍输出五列表。

## 先定基线与检查边界

先读 `layer-contracts` 的「项目环境声明」节和主流程传来的声明，不自行探测引擎。
缺声明或必要字段为未知时向主流程返回缺口，由主流程问用户；不能从设计文件目录猜工程根。
读取 `source_scope` 与 `inspectability`，区分文件存在、静态文本、结构/属性/引用与运行行为。

**遵守可检查程度——这一步错了会悄悄污染整份差距报告。** 有些源只能 Glob，不能读出逻辑，
例如可视化图、预制体连线、二进制资产。找到文件不等于检查过逻辑。

- 文本源且在扫描范围内：正常评分。
- 源存在但**查不了**（需要引擎或导出手段）：标 `❓ Unverifiable`，绝不能标 missing。
  把资产里的逻辑误报缺失会触发重复实现。
- 源语言根本**不在扫描范围**：明确说明；只有实际搜过该语言，missing 判定才有意义。
  向主流程返回范围缺口，不能把没搜过等同于查不了或未实现。

`未知`＝没查，可能有；`不适用`＝项目结构上没有；`查不了`＝有但当前手段验证不了。
三种不能混成「不支持」。读得出结构不等于能证明运行行为；静态文本能检查的字段与接线照查，
不能因功能含不可读部分就把整行推给 ❓。混合要求尽量拆成可独立判定的行。

文档镜像只读。Markdown 按实际行号（含 frontmatter）引用，首次引用有 revision_id 的文档时
带出版本。CSV 通读每行，行号含表头从一开始；引用用「文件名 第 N 行 列名」，不写列字母。
结构化设计文件引用实际记录标识行或字段所在行。使用项目要求键时，出处写设计根下完整相对路径。跨记录的范围须能指向唯一共同地址，必要时拆成各自可核对的要求。
HTML 设计文件按文件物理行号引用（`表.html:57`）；内嵌 JSON 里的 `\u003c` 一类转义按原字符理解。
排除与草稿清单沿主流程传入的状态规则，历史段只作溯源，草稿不作为现行需求。
若配置裁决账本，读取 `{doc_feedback.rulings_ledger}`，按日期以最新裁决为准；
已建专表的数值以专表为准、汇总页只留依据，规格/总览关系依项目声明或页内指针。页面落后于裁决时记录残留出处，
按裁决评分，不能让旧页面把已经正确的代码判成偏离。

若配置 `{doc_feedback.engineering_log}`，先通读其条目及状态定义：有登记的实现偏离仍为
🔄，Notes 引现有编号；设计后来更新则写实际裁决日期与该编号需复核。
若配置 `{doc_feedback.decision_ledger}`，其中完成记录只作线索，每个 ✅ 仍需实际 code_ref。
缺块时不搜索推测中的账本，不妨碍报告完成。

## 分析动作

1. 通读入口、所有子规格与 CSV／HTML 表，将每个可独立判断的机制、字段、规则、数值或反馈列成一行。
   同一段密切相关的参数可合并，Notes 列清数值；不能只读总览漏子页和内容表。
2. 用 Glob / Grep 找源码，再 Read 命中片段核语义；换用类名、字段名、事件名、标签、
   中文注释、配置段名搜索。初始代码线索不限制后续搜索，记录实际范围。
3. 追查正式调用链、输入输出、数据读取与接线。测试、未接入旧模型只作旁证；仅在其中
   出现的实现算 ⚠️，不能用测试覆盖替代产品链路证据。
4. 每行给状态、可核对的 code_ref 或「—」、判据/搜索词/检查限制；不编行号。
5. 反向查看代码中的机制，设计未写或已删的单列 Code-only mechanics，问该补文档还是删代码，
   不自行裁决，也不把这些代码条目加入设计要求计数。

## 严格报告格式

```markdown
## {systemName}

### Features

| # | Design Requirement | Status | Code Reference | Notes |
|---|---|---|---|---|
| {行号} | {中文要求}（{文件:行 或 文件 第 N 行 列名}） | {五状态之一} | {file:line 或 —} | {证据、现有账本编号或检查限制} |

### Summary
- Total features: {总行数}
- ✅ Implemented: {已实现数}
- ⚠️ Partial: {部分实现数}
- ❌ Missing: {未实现数}
- 🔄 Divergent: {偏离数}
- ❓ Unverifiable: {无法检查数}
- Inspectable: {可检查比例}%
- Coverage of inspected: {可检查部分覆盖率}%

### Scan Scope

{实际扫过的目录、文件类型、检查方法、跳过的东西；不能留空。目录写相对工程根，不写绝对路径}

### Code-only mechanics

| 机制 | code_ref | 文档现状与出处 | 待确认问题 |
|---|---|---|---|
| {机制} | {file:line} | {未写或已删，附查阅范围/裁决定位} | {该补文档还是该删代码？} |
```

没有代码超前项时在该节写「未发现」及反向查阅范围，不造占位数据行。
表内字面竖线一律转义成 `\|`；Features 表只放设计要求，不夹带第二张表。
Design Requirement 末尾必须括注出处；Markdown 与 HTML 用文件:行，CSV 用第 N 行＋列名，不用列字母。
每行都写完整文件名，不沿用上一行省成 `:65`。支持 `规格.md rev106:65-70`、
`规格.md（revision_id: 106）:65`、`表.csv 第2-6行 名称列`、`表.html:57`；范围用起始行定位锚点。

在 Scan Scope 内附一个机器可读的依赖块（JSON，两组路径均相对工程根）：

```gap-inputs
{"code": ["src/system/", "config/rules.yaml"], "refs": ["docs/architecture/system.md"]}
```

示例路径须替换成实际路径。`code` 包含全部实际搜索目录、补扫与零命中搜索的范围；
不能只抄 codeHints 或列命中文件。`refs` 包含评分清单以外所有实际补读的设计/技术参考，
没有才写 `[]`；配置中的 docs、refs 与 game-toolkit.yaml 中的裁决/账本由脚本另行收集。
声明文件不在工程根时把它也放入 refs；根外或其他无法记录的依赖写入可选 `unresolved` 字符串列表
（例如 `"unresolved": ["<引擎根>/私有适配源码无法快照"]`），向主流程明示，脚本据此保守重跑。
复核者补扫后同步更新此块。缺块或依赖不完整仍可产出报告，但后续增量不能证明可沿用。

Status **只允许**：`✅ Implemented`、`⚠️ Partial`、`❌ Missing`、`🔄 Divergent`、`❓ Unverifiable`。
状态列不加解释，补充放 Notes。

`❓ Unverifiable`＝功能的源存在但**当前可用手段不能检查**（可视化图、连线、二进制资产等，
按项目声明）。它**不是 Missing 的同义词**，报成 Missing 会造成重复实现，不得并入其他四种。

Summary 恰好八个非空列表行。`Inspectable = (Total - Unverifiable) / Total * 100%`；
`Coverage of inspected = (Implemented + 0.5 * Partial) / (Total - Unverifiable) * 100%`。
分母为零时相应比例写 0.0%，同时在 Scan Scope 说明没有可评分/可检查项。保留公式时末尾必须
追加计算结果，脚本取最后一个百分比。两个都要给：❓ 既不算实现也不算缺失；把它塞进覆盖率
分母会使不可读资产多的系统显得完成度很低，排除后又宣称「全项目已完成」同样是错的。

返回前用 Bash 执行本 skill 的脚本，只校验自己这一份；`{collectorPath}` 由主流程传入脚本绝对路径：

```bash
python "{collectorPath}" --report "{OUTPUT_DIR}/{systemName}.md" --stage analysis
```

此阶段不要求复核记录，仍检查出处、Code-only 节、五状态、汇总与范围。退出码非零就修正并重跑；
无法运行时返回未完成及原因。不得使用 `--legacy` 绕过新报告校验，也不要扫描同目录正在写的报告。

返回结构：`system`、`output_file`、`total`、`implemented`、`partial`、`missing`、`divergent`、
`unverifiable`、`scan_scope`、`actionable`（所有 ❌/🔄/⚠️ 行的 `id / requirement / status / code_ref / note`）。
报告是事实来源，结构化返回只供主流程编排，不代替落盘文件。
