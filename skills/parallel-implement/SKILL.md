---
name: parallel-implement
description: |
  Git worktree 并行实现工具。从设计评审的采纳清单出发，使用 git worktree 并行实现多个系统的代码变更。
  触发场景：
  (1) 用户说"并行实现"、"开始实现"、"用 worktree 实现"
  (2) 用户提供设计评审目录或实现清单路径，要求开始代码实现
  (3) 用户说"把设计文档的改动实现到代码里"
  不适用：单个系统的实现（直接用对应的 agent）、设计讨论、评审。
---

# Parallel Implement — Git Worktree 并行实现

**设计评审采纳清单 → 实现清单 → Worktree 并行开发 → 顺序合并 → 验证**

## 架构：单 Team + 角色间直接通信

**角色定义从 CLAUDE.md 读取。** CLAUDE.md 中应定义 agent 角色、各角色的代码范围（允许修改的目录）、以及角色间的依赖关系。如果 CLAUDE.md 未定义角色，默认使用单角色 `general-purpose`。

典型配置示例（2 角色，有依赖）：
```
我 (coordinator)
├── TeamCreate("impl-batch-N") — 1 个 team
├── TaskCreate × (角色数 × 系统数)，按 CLAUDE.md 依赖关系设置 blockedBy
├── 并行 spawn 所有 agent:
│   ├── role1-A (wt-A)  ─── 立即工作（无依赖的角色）
│   ├── role1-B (wt-B)  ─── 立即工作
│   ├── role2-A (wt-A)  ── 💤 idle 等 role1-A（有依赖的角色）
│   └── role2-B (wt-B)  ── 💤 idle 等 role1-B
│
│ role1-A 完成 → SendMessage(role2-A, "改了这些接口...")
│ role2-A 有疑问 → SendMessage(role1-A, "类型？")
│
├── 全部 tasks completed
├── 我逐个 merge worktree branches → 解决冲突 → 构建验证
└── TeamDelete + commit
```

单角色配置（无依赖）：每个系统只有 1 个 task + 1 个 agent，无 SendMessage 通信。

**核心优势：**
- 无 leader 中间层，省 N 个 agent
- 角色间直接 SendMessage（第一手信息，不经转述）
- 双向通信（后续角色可反问前置角色）
- 快系统不等慢系统

---

## 流程总览

```
Phase 0: 生成实现清单
Phase 1: 基础变更（main 分支）
Phase 2: 准备 Worktrees（本机有常驻池先用池）
Phase 3: 并行实现（单 Team + 角色间直接通信）
Phase 4: 顺序合并（merge → 构建检查 → commit）
Phase 5: 清理（worktree + branch + Team）
```

---

## Phase 0: 生成实现清单

### 先确定 `{构建检查命令}`

后续 Phase 2/4 的验证都用它，**不假设任何技术栈**。按顺序确定：

1. 项目根 **`game-toolkit.yaml`** 的 `verify_entry`（格式见
   `game-toolkit:layer-contracts`）。这是首选，也通常是唯一可靠来源 ——
   **验证入口是项目的选择，不是引擎的属性**：同是 Godot 项目，脚本解析、导出检查、
   玩法测试是三种不同的验证，跑哪个由项目定。
2. 声明里没有 → 读项目已有的构建文档 / CI 配置 / package.json scripts 这类**项目自己写下的**入口
3. 仍然没有 → **问用户**。不要从工程文件反推命令：
   - `*.sln` 存在**不能**推出 `dotnet build` —— UE 项目也会生成 `.sln`
   - `project.godot` 存在**不能**推出某条 godot 命令 —— `--headless --check-only`
     必须配 `--script <文件>`（`--help` 原文：Only parse for errors and quit, use with
     --script），只逐脚本解析、不做导入与依赖检查，当不了项目级构建检查
   - 更不要默认成 `tsc`

若该项目没有可自动运行的构建检查，明确记录「本轮无构建验证」，
在合并前改用人工确认，**不要跳过这一步却当作验证通过**。


**输入**：设计评审目录路径（含 `采纳索引.md` + `整合评估.md`）或 gap analysis WORKPLAN

1. **优先读取 `采纳索引.md`**（由 `design-iterate` Phase 4 自动生成）
   - 索引包含每个采纳项的：原编号、变更摘要、设计文档章节、代码影响层
   - 直接以索引为任务来源，无需反向推断
   - **兼容旧批次**：如果目录下没有 `采纳索引.md`（旧流程产物），回退到读取 `待定与下轮处理.md` 排除法
2. 读取对应的设计文档章节，将每个采纳项转化为可执行的实现任务
3. 为每个任务标注：
   - **代码层**：对应 CLAUDE.md 定义的 agent 角色（可多层）
   - **所属系统**：对应的 worktree 分支
   - **设计文档章节**：供 agent 定位阅读
   - **依赖项**：是否依赖其他任务先完成
4. 识别**跨系统共享变更**（如全局配置修改、共享类型定义），标记为 Phase 1 基础变更
5. 输出到 `{评审目录}/implementation-checklist.md`
6. **向用户确认**清单内容和合并顺序

---

## Phase 1: 基础变更（main 分支）

在创建 worktree 之前，先在 main（或当前开发分支）上完成所有**跨系统共享变更**。

识别标准：
- 全局配置变更
- 共享类型定义变更
- 共享工具函数变更

执行步骤：
1. 从清单中提取所有标记为"基础变更"的任务
2. 启动 general-purpose agent 实现（或 CLAUDE.md 指定的角色）
3. 运行 `{构建检查命令}` 验证
4. 提交到当前分支

---

## Phase 2: 准备 Worktrees

### 先看本机有没有常驻工作区池

有的项目在本机常驻一组 worktree（下称常驻池）：已经检出、编过，各路开工时认领一个、在里面切出本路分支，
交回后释放，不新建也不删除。引擎项目一份完整检出动辄几十 GB，第一次全量编译要几分钟到几十分钟，
常驻池省的就是这两样；有的还替每个池分好了端口这类同时跑会互相打架的本机资源。
池是本机的东西，通常不进仓库，同一个项目换一台机器可能就没有。

**怎么判断有没有**：项目说明（CLAUDE.md、AGENTS.md 等）或这台机器上给这个项目留的记忆里，
写了池的位置和认领、释放的方法，而且这台机器上确实有那些池目录和认领入口，就算有。
记忆索引里提到池的，打开那条记忆的正文读用法，不只看索引行。
说明里写了池、本机却找不到对应目录或入口（换了机器、池挪走了），或者 `git worktree list` 里
看到一组像池的常驻 worktree、却找不到写明的用法：都停下问用户，不要猜着去用，也不要因此直接走下面的新建。

**有池就用池**，不 `git worktree add`：
- 先向用户确认用哪几个池，再由我（协调者）认领：每个系统一个空闲池，用池自己的认领方法从 Phase 1 之后的 HEAD
  切出本路分支。池、路名、分支和认领时的起点提交一起记进 `implementation-checklist.md`
  （中断恢复和统计本路产出都按「起点..分支」算）；给 agent 的 prompt 写明池已认领，别再跑认领。
- 认领前看池的占用记录和工作区状态，未跟踪文件也要看（上一路留下的会被 Phase 4 的 `git add -A`
  带进本路）：被别的会话占着、或不干净，就换一个，不清别人的东西。
- 空闲池不够：减少同批系统数、等前一路交回释放，或问用户；不要另建 worktree 凑数。
- 只用主仓库的 worktree 做实现池：它出现在主仓库的 `git worktree list` 里，和主仓库共用分支，
  Phase 4 照常按分支名合并。独立克隆（比如借主仓库对象库、却不在 `git worktree list` 里的）的提交
  只在它自己那里，主仓库按分支名合不到，不拿来做要合回的实现；项目给它定的别的用途（比如对比基线）照旧。
- 池是另一份检出：主工作区里不进仓库的本机脚本，池里不一定有（目录可能在、里面是空的），
  命令写主工作区里脚本的绝对路径。验证入口要传工作区根的，`{构建检查命令}` 分两份写：
  **池内验证**（根指向池，Phase 2 验证构建和 Phase 3 agent 用）和 **主工作区验证**（根指向主工作区，
  Phase 4、5 用），别把指向池的那份照抄到 Phase 4。
- 下文所有 `wt-{系统名}`、`../wt-{系统名}`（依赖准备的示例、验证构建）一律换成认领到的池路径，
  路径带空格时两个路径各加引号；池通常已就绪，构建检查命令能跑就跳过依赖准备；收尾按 Phase 5「用了常驻池」那条。

**没有池**，照下面新建：

```bash
# worktree 目录约定：项目上级目录下
git branch {分支名} HEAD
git worktree add ../wt-{系统名} {分支名}
```

每个系统一个 worktree。创建后：
- **依赖准备** —— 按项目实际情况做，**不要无条件执行下面这条**。
  Node 项目 + Windows 可用 junction 共享 `node_modules`：
  ```bash
  cd {主项目上级目录} && cmd //c "mklink /J wt-{系统名}\node_modules {主项目目录名}\node_modules"
  ```
  `cmd` 只在 Windows 上存在；macOS / Linux 用 `ln -s`，或各自安装依赖。
  **Godot / UE 等不依赖 `node_modules` 的项目直接跳过这一步**，
  改按项目自身方式准备可运行环境（导入资源、还原包、生成工程文件等）。
  判据是 worktree 能不能跑起 `{构建检查命令}` —— 只创建 worktree 不等于环境就绪。
- 验证构建：`cd ../wt-{系统名} && {构建检查命令}`（worktree 建在上级目录，所以是 `../`；该命令在 Phase 0 确定）

**重要**：向用户确认 worktree 路径（用常驻池时在认领之前确认，见上）。

---

## Phase 3: 并行实现（单 Team + 角色间直接通信）

### 3.1 读取角色定义

从 CLAUDE.md 读取：
- 角色列表（如 `framework`, `interaction`, `content` 或自定义）
- 每个角色的代码范围（允许修改的目录列表）
- 角色间依赖关系（谁先谁后，如 `interaction` blocked by `framework`）

如果 CLAUDE.md 未定义角色，使用单角色 `general-purpose`，每个系统 1 个 task。

### 3.2 创建 Team + Tasks

```
TeamCreate("impl-batch-N")

为每个系统创建 (角色数) 个 task，按依赖关系设置 blockedBy：
  Task role1-A: "系统A {角色1名} 实现" (无依赖)
  Task role2-A: "系统A {角色2名} 实现" (blockedBy: role1-A)
  ...
```

### 3.3 并行 spawn 所有 agent

一次性 spawn 全部 agent（无依赖角色立即工作，有依赖角色 idle 等待）。下面的 `team_name` / `mode`
是 Claude Code Teams 的参数；没有 Teams 的 harness 按依赖顺序分批起子代理，见 layer-contracts「起子代理」：

```
每个 Task:
  subagent_type: general-purpose
  team_name: impl-batch-N
  name: {角色缩写}-{系统缩写}
  model: opus
  mode: bypassPermissions
  run_in_background: true
  prompt: （见下方通用 prompt 模板，注入角色信息和代码范围约束）
```

### 3.4 等待完成

所有 agent 通过 SendMessage 自动通信：
1. 前置角色完成 → TaskUpdate completed → SendMessage 给依赖它的后续角色（变更摘要）
2. 后续角色被唤醒 → 开始工作 → 有疑问可 SendMessage 反问前置角色
3. 全部角色完成 → TaskUpdate completed

我等待所有 tasks 变为 completed → 进入 Phase 4。

---

## Agent Prompt 模板（通用，按角色注入参数）

```
你是 team "{team_name}" 的成员 {name}，负责在 worktree 中实现 {系统名} 系统的 {角色职责描述}。

## 项目环境（主流程已解析，直接用，不要自己探测）

- 引擎 / 版本：{从项目声明读到的值}
- 工程根：{绝对路径}（本 worktree 内的对应位置：{worktree 绝对路径}）
- 技术栈：{值}
- 可检查程度：{哪些能按文本验、哪些要引擎才能验、哪些当前查不了}
- 验证入口：{构建检查命令，或「未登记」}

**这些是事实，不是待你确认的猜测。** 字段写「未知」或「查不了」时按未知处理：
报告缺口，不要自己去探测引擎，也不要把「查不了」当成「不存在」。

## 先读共享契约

用 Skill 工具调用 `game-toolkit:layer-contracts`，按其中的职责边界与 A 层交付门槛工作。
你的角色对应的是 {Framework / Content / Interface} 职责。

**本任务的契约：**
{从设计文档/采纳索引摘出的状态与所有权、命令与前置条件、转换与原子性、拒绝与恢复、
 事件与副作用、不变量；缺项在这里标明「契约缺失」}

契约有缺口时：能做的部分继续做，**不要自行补造规则**，把缺口写进完成报告交回主流程。

## 关键：工作目录

你的项目根目录是：`{worktree 绝对路径}`
（不是主项目目录！worktree 是隔离的工作副本。）

所有文件操作必须用此路径前缀：
- Read/Write/Edit: {worktree 绝对路径}/...
- Glob/Grep: path 参数设为 {worktree 绝对路径}/
- Bash: cd {worktree bash 路径} && ...
- 构建验证: cd {worktree bash 路径} && {构建检查命令}

## 你的任务（Task #{N}）

{具体任务描述，含 gap 编号、设计文档引用、代码位置}

## 代码范围

边界按**语义所有权**划，不是按目录划 —— `layer-contracts` 明确允许多个职责的实现
共处一个文件（Godot 里一个脚本同时承载规则与呈现很常见）。

**你负责：** {角色的语义职责，如「权威状态与命令处理」}
**你不碰：** {其他职责的语义范围，如「输入映射与反馈呈现」}
**参考位置：** {角色通常涉及的目录/文件，从 CLAUDE.md 读取；仅作定位提示，不是硬边界}

共处一个文件时：按语义所有权约定编辑区段并在报告里交接，
不要因为「文件不归我」而拒绝属于本职责的工作，也不要顺手改别人的语义。

## 完成后

1. 运行构建检查确保编译通过
2. **逐条核对本任务契约里的验收场景**，报告每条的实际观察结果。
   编译通过只说明能构建，不说明行为正确 —— 失败路径、并发、副作用尤其要给证据。
   无法验证的场景写明原因，不要跳过不提。
3. 契约缺口、以及你在实现中被迫做的任何行为决定，都要列出来交回主流程
4. 用 TaskUpdate 标记 Task #{N} 为 completed
5. 如果有后续依赖角色：用 SendMessage 发送给 {后续角色 agent name}，内容包括：
   - 你新增/修改了哪些类型和接口
   - 后续角色需要适配的部分
   - 注意事项
6. 保持在线，其他角色可能会有问题问你

## 等待指令（仅对有前置依赖的角色）

你的 Task #{N} 被 Task #{前置任务ID} ({前置角色 agent name}) 阻塞。
**请等待 {前置角色 agent name} 通过 SendMessage 发送变更信息后再开始工作。**
如果有疑问，可以 SendMessage 反问 {前置角色 agent name}。
```

---

## Phase 4: 顺序合并

**逐个合并到主分支。每次合并后验证。**

### 合并顺序

优先合并：
1. 被其他系统依赖的（先合底层）
2. 改动最小的（降低冲突概率）
3. 最独立的

### 单系统合并

```bash
# 先在 worktree 中 commit（如果 agent 没 commit）
cd {worktree} && git add -A && git commit -m "feat: implement {系统名} gaps — {摘要}"

# 回到主项目 merge，合并成功才构建（用常驻池时这里填「主工作区验证」那份）
cd {主项目} && git merge {分支名} --no-edit && {构建检查命令}
```

- **构建通过** → 继续下一个
- **合并冲突** → 手动解决（原则：保留更完整的版本）→ 构建验证
- **构建失败** → 在主分支修复，不回退

### 合并后审查

**重要：** 每次 merge 后检查是否有与先前合并的系统冲突的内容（如重复的 breach 逻辑、已删除标签被重新添加等）。

---

## Phase 5: 清理

1. 向所有 agent 发送 `shutdown_request`
2. `TeamDelete`
3. 清理 worktree。

   **用了常驻池**：池不删。确认本路已合并、或经用户确认放弃这条分支，再用池自己的方法释放。
   放弃时池里还有改动（含未跟踪文件），先问用户是提交到本路分支留着、存成补丁还是丢弃，
   处理干净再释放：池工具的释放通常只去掉占用记录，不管工作区。
   池里还检出着本路分支时 `git branch -d` 会拒绝（分支正被检出），这是正常的：
   等池被下一路认领切走后再删，或按项目习惯留着。

   **新建的 worktree**：**先查脏状态，再删**：
   ```bash
   git -C {worktree 路径} status --porcelain     # 非空就停：里面有没提交的东西
   git worktree remove {worktree 路径}            # 脏了会拒绝，这正是要的；别用 rm -rf 绕过
   git branch -d {分支名}                          # 没合并也会拒绝，同理
   ```
   `rm -rf` 不问就删：测试里往工作树注入一个未提交文件、照旧流程跑一遍，文件直接没了。
   `git worktree remove` 遇到脏工作树会停下来，让人决定是提交、搬走还是明确 `--force`。

最终运行 `{构建检查命令}` 验证。

---

## 分批策略

当任务量较大时，将系统分为多批执行：
- **同批条件**：文件无重叠、无跨系统依赖的系统可放同一批
- **分批条件**：有共享状态/共享模块结构变更的系统放后续批次
- 每批走完 Phase 3→4→5 完整流程后再启动下一批

---

## 中断恢复

1. 读取 `implementation-checklist.md` 或 `WORKPLAN.md` 检查进度
2. `git worktree list` 检查现有 worktrees。用了常驻池的，按 `implementation-checklist.md` 里记的池、路名、分支
   和起点，对照池的占用记录；本路产出只算「起点..分支」，别把池里上一路留下的提交算进来
3. 对每个 worktree `git log --oneline -5` 和 `git status --short` 了解状态
4. 检查活跃 Team（`~/.claude/teams/`）
5. 从中断点继续。**「有变更」不等于「任务已完成」** —— agent 写到一半被中断时，
   worktree 里同样有未提交变更，直接 commit 再 merge 会把半成品送进主分支：
   - worktree 已存在但无 commit → 从 Phase 3 开始
   - 有未提交变更 → 先对照清单确认该任务的验收项是否已满足：
     - 已完成 → commit 后进入 Phase 4
     - 未完成或无法判断 → **不要 merge**，重新 spawn agent 接着做完，
       或与用户确认后放弃该分支。能编译不等于功能完成。
   - 部分 merged → 继续 Phase 4 合并剩余

---

## 权限配置（必须）

**在 `~/.claude/settings.json` 的 `permissions.allow` 中必须包含：**
```json
"Edit",
"Write"
```

否则 team 成员的 Edit/Write 操作会弹出权限请求打断用户。
`mode: "bypassPermissions"` 和 `defaultMode: "acceptEdits"` 对 team 成员不够。

---

## 约束

- Phase 1 必须在准备 worktree（新建或认领常驻池）前完成
- 合并必须逐个进行，不可批量
- 遵循 CLAUDE.md 的 agent 分工规则（各角色的代码范围边界）
- 每个角色只修改自己被允许的目录，不越界
- agent 只操作自己的 worktree，不触碰主项目或其他 worktree
- merge 只由主对话（我）执行，agent 不做 merge
- （Node/TypeScript 项目）worktree 中 `npx` 和 `npm run build` 可能不可用（Windows junction 导致 .bin shim 失效），需直接调用可执行文件，如 `node ./node_modules/typescript/bin/tsc --noEmit`。其他技术栈按各自方式确定可用的构建检查命令
