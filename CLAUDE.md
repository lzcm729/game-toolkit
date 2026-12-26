# game-toolkit

Claude Code 插件源码仓库。当前版本 v4.27.0，游戏设计与实现契约工具箱：分层契约、设计文档工作流、配套编排、可插拔引擎适配的资源管线。

> 本文是**维护者文档**（怎么改这个插件）。只想用它的话看 [README.md](README.md)。

**GitHub**: https://github.com/lzcm729/game-toolkit
**作者**: lzcm729

## 这个目录的定位

这是插件的**开发主目录**（clone 到哪都行；作者放在 OneDrive 里跨机器同步）。真正被 Claude Code 加载运行的是另外两个副本 —— 后两个是 Claude Code 的固定位置，人人一样：

| 角色 | 路径 | 说明 |
|---|---|---|
| 开发主目录（此处） | 你 clone 的位置 | 改动在这里发生，push 到 GitHub |
| Marketplace 源 | `~/.claude/plugins/marketplaces/game-toolkit` | Claude 从此拉取发布版本 |
| 运行时缓存 | `~/.claude/plugins/cache/game-toolkit/game-toolkit/<version>` | 实际被加载的只读副本 |

## 开发回路

```
1. 在此目录修改 agents/ skills/（3.0.0 起没有 commands/）
   改完跑测试：在仓库根直接 `pytest`，范围在 pytest.ini 的 testpaths（skills、scripts、evals），
   新 skill 带 tests/ 自动算进去。4.12.0 之前这里手写目录清单，五个 skill 的 375 条测试一直没在跑。
   scripts/tests/test_skill_files.py 管 SKILL.md 本身：name 与目录同名、description 不超 1024 字符、
   引用的 references/、scripts/、examples/ 文件都在。
   **改了 asset-config 的 SKILL.md、check_config.py 或 generate-assets 的
   examples/README.md**，发版前再跑一次冷启动评测：
     python evals/asset-config-cold-start/run_eval.py
   它让一个没有本插件上下文的 AI 只照着指引从零建配置 —— 指引和校验器
   对不上的地方，我们自己读是读不出来的（4.4.0 的五处全是这么撞出来的）。
   约 15 分钟、要调外部 AI，所以不进普通测试。怎么读结果见 evals/ 里的 README
2. 更新 version（遵循 semver）——`.claude-plugin/plugin.json` 一处 + `.claude-plugin/marketplace.json` 两处
   + `.codex-plugin/plugin.json` 一处，四处要一起改（verify_release 会查这四处）
3. 补 CHANGELOG.md 条目
4. git commit（commit message 参考 git log 风格：feat/fix/chore 前缀）
   —— 内容生成和 git 操作**分成两条命令跑**，别用 && 串起来。3.3.0 那次
   生成脚本报错退出了，同一条命令里的 commit && push 照跑，推出去一个
   版本号还停在上一版的 commit。
5. 校验这条 commit 能不能发（打 tag 之前，不是之后）：
     python scripts/verify_release.py --version X.Y.Z
   查的是 commit 里的内容，不是工作区 —— 未提交的正确内容不能替错误的 commit 背书。
   退出码非 0 就别往下走。
6. tag + push：
     git tag -a vX.Y.Z -m "..." && git push origin main --follow-tags
   tag 推出去之后就不再移动。发错了发修正版本（3.4.1 这种），
   因为别人本地的 tag、插件缓存和已安装版本不会跟着 force-push 变。
7. 把 marketplace 镜像对齐到 origin/main：
     M=~/.claude/plugins/marketplaces/game-toolkit
     git -C "$M" fetch origin main && git -C "$M" reset --hard origin/main
   直接 git pull 会报 refusing to merge unrelated histories——这个镜像是
   shallow clone，拉不到共同祖先。首次可先 git -C "$M" fetch --unshallow。
   镜像没有本地改动，reset --hard 安全。
8. 重启 Claude Code 或运行 /plugin update game-toolkit 让新版本生效
   ——运行时缓存按 version 号建目录，不改 version 就不会重装
```

发版节奏上，git 历史里的约定是：功能性改动用 `feat:` / `fix:`，版本号单独一条 `chore: bump version to X.Y.Z`。

## 目录结构

```
.claude-plugin/plugin.json      # 插件清单（name/version/description/author）
.claude-plugin/marketplace.json # marketplace 清单（两处 version 要和 plugin.json 一起改）
.codex-plugin/plugin.json       # Codex 的插件清单（version 同步）；skills 指向 ./skills/，agents/ Codex 不读
.agents/plugins/marketplace.json# Codex 的 marketplace 清单：把本仓库当 marketplace，插件根就是仓库根（path ./）
agents/                         # 4 个 sub-agent（.md，frontmatter + 系统提示词）
skills/                         # skill（每个一个子目录，含 SKILL.md 和资源）
CHANGELOG.md                    # 版本记录，每次 bump 同步补条目
PLANNED.md                      # 下一版计划（未发布）。标题刻意不用 ## x.y.z：
                                #   verify_release.py 靠那个格式找 CHANGELOG 最新段，
                                #   带版本号的计划标题会被当成真版本段造成假通过
scripts/verify_release.py       # 发布自检（校验 commit 而非工作区）
scripts/export_codex_agents.py  # agents/*.md → 项目 .codex/agents/*.toml（Codex 自定义 agent；插件清单带不进去）
FEEDBACK.md                     # 给使用者的反馈 prompt：让他们的 agent 写使用报告贴 issue（任何 harness）
evals/                          # 手动跑的评测（调外部 AI，不进普通测试）
  asset-config-cold-start/      #   冷启动：没上下文的 AI 只照指引建配置。评分器的测试进普通套件

（3.0.0 起没有 commands/ —— 11 个 slash command 连同 11 个 agent 一起移除，
 原因见下方「3.0.0 砍掉了什么」）
```

### agents/（按功能分组）

- **分层三件套**：`framework.md`（规则与权威状态）、`content.md`（实例与数值）、`interaction.md`（玩家输入与反馈）——职责边界见 `layer-contracts` skill，别交叉
- **设计评审**：`game-designer.md`（被 design-iterate 委派或用户明确要求独立执行时用；开放式讨论走 design-discuss skill）

### skills/

- **共享定义**：`layer-contracts/`（三件套与 split-doc-layers 共用的分层定义与 A 层契约门槛，不直接面向用户）
- **设计流程**：`design-discuss/`（讨论+收录）、`design-iterate/`（多视角评审迭代）、`doc-consistency-check/`（文档矛盾检查）、`collect-rulings/`（裁决单页面收用户拍板：`裁决单.json` → build_page → HTML，结果 `裁决结果-<date>.json` → read_rulings 出复述表；每张单抽几道裁决题盲选，先选后看倾向，blind_stats 汇总累计读数；页面交互没有自动化测试，改 template.html 后要在浏览器里走一遍，动了保存和同步就在页面里塞一个假的 `window.claude.use("db")` 走；Artifact 只是 Claude Code 上的可选传输，见其 references/）、`split-doc-layers/`（Framework/Content/Interface 三层拆分）、`doc-summary-layer/`（仓库详稿＋阅读平台摘要的两层管理，平台适配在项目侧）
- **知识/理论**：`game-design-theory/`（四本设计书知识库）、`game-dev-lessons/`（实战判据与清单，已去项目锚点）、`model-predict-verify/`（数值问题的建模—推演—验证—更新工作环）、`visual-tuning-loop/`（靠眼睛定的画面和动作：先搭几秒出图的台子，定了再录像）、`game-ui-design/`（引擎无关的游戏 UI 原则）、`book-to-reference/`
- **可选技术适配**：`react-game-ui/`（Web 栈的游戏 UI 实现模式，只在项目确实用 React 时才用）
- **代码/文档同步**：`sync-code-ahead/`（代码→文档）、`sync-docs-ahead/`（文档→代码 gap 分析）
- **实现执行**：`parallel-implement/`（git worktree 并行实现）、`worktree-pool/`（本机常驻工作区池的认领与释放，脚本读主工作区 `.claude/worktrees/pools.conf`；parallel-implement 有池时照它做）、`generate-assets/`（schema-driven 批量资源生成，
  路径系统 Godot / filesystem）、`asset-config/`（建立与维护 asset-config.yaml；
  那份配置不属于 generate-assets，后者只是目前唯一的消费者）

### 3.0.0 砍掉了什么

一次性移除 23 个组件（11 agent + 11 command + 1 skill + docs/workflows），占当时正文的 61%。

- **整体来自另一个项目**：`e2e-runner` / `tdd-guide` / `build-error-resolver` /
  `refactor-cleaner` / `doc-updater` 及其配套命令。它们的示例里是
  `searchMarkets('election')`、`.from('markets')`、`HeaderWallet`、Solana wallet、
  MetaMask/Phantom 连接 —— 从一个预测市场 dApp 的 `.claude/` 整体搬来，示例一行没换。
  不是「偏 Web」，是根本不是为游戏写的。
- **绑死浏览器技术栈**：`visual-debugger`、`frontend-performance-reviewer`、
  `design-review-agent` 及其命令、`react-game-ui`。Godot / UE 用不上，
  且与已装的 `example-skills:webapp-testing`、`browser-use`、playwright MCP 重复。
- **与官方重复**：`security-reviewer`、`pragmatic-code-review-subagent`、`planner`
  及其命令 —— 官方 `/security-review`、`/code-review`、`Plan` agent 都更成熟。
  这条判断本插件早就做过（见 2.x 的「架构设计与通用代码评审已移除」），
  只是当时没执行完。

更早的移除：Web/Node 脚手架（`new-website` 等 5 个）与撞名的通用 `code-review.md`，2.0.0。

## 插件组件编写约定

- **agent** 文件：前置 YAML frontmatter（`name`、`description`、`tools`），正文是系统提示词。description 必须讲清楚何时触发、何时不用
- **skill** 目录：一个 `SKILL.md` 作为入口（frontmatter 同 agent），可挂脚本/模板/参考资料到同级文件
- **slash command**：本插件 3.0.0 起不再提供。若将来再加，`description` 必填——缺了它命令不进列表，Claude 不会主动挑到
- 需要脚手架或规范时直接调用官方 `plugin-dev` 插件的 skill（`plugin-dev:agent-development` / `skill-development` / `command-development`）
- 仓库是公开的：正文、示例、测试里不写作者自己项目的名字、目录路径、平台 token、真实数据（4.12.1 清过一轮）。
  唯一的例外是奶茶塔防那套命名示例（`milk-tea-defense.yaml` 及引用它的测试与说明），它是有意保留的完整样例项目（2026-10-10 定）

## 协作注意事项

- 中文沟通
- agents/skills 描述里对"何时使用 / 何时不使用"都要写清楚——Claude 是靠 description 判断是否触发的，含糊就会漏触发或乱触发
- 不要随手 `--no-verify` 跳过 hook
- `.orphaned_at` 由 Claude Code 自己写，已在 `.gitignore`，不要 commit
