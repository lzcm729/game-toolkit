---
name: worktree-pool
description: |
  管理已经检出和编译的常驻 Git worktree，从认领、切分支到交回、合并后释放。用户说用 worktree、并行开工或要独立工作区，或者项目说明、本机记忆提到常驻池时，先用本 skill 核对。没有池且检出和构建成本低的项目，直接用 git worktree add 或 parallel-implement 的新建流程。大型 LFS 仓库在另建检出前先确认容量、构建成本和项目的工作区安排。
---

# 常驻工作区池

## 确认本机的池

读项目的 `AGENTS.md`、`CLAUDE.md` 和本机项目记忆。索引若提到常驻池，打开对应正文了解路径、用途和认领入口。核对配置、目录和入口是否都在本机。若文档和实物对不上，或 `git worktree list` 里有疑似池却无使用说明，先和用户确认。不同机器的路径、容量和端口可能不同。项目已指定本机认领入口时，沿用该入口并按本 skill 核对认领和交回。

已有常驻池时从池内分配。大型 LFS 检出同时占用对象缓存和多份工作树空间，短时间创建多份可能写满磁盘。引擎增量编译还依赖原有目录和产物。池满时缩小并行批次或等释放，保留池的路径。留意会自行检出的入口，包括 `git worktree add`、Codex 应用的 worktree 模式、Agent 的 `isolation: "worktree"` 和未指定已有路径的 `EnterWorktree`。给执行者直接传已认领的绝对路径。

## 登记和核对

本 skill 的 [认领脚本](scripts/wt_pool.sh) 在自己的 `scripts/` 目录。用 Bash 运行，Windows 用 Git Bash，Git 需 2.36 或更新版本。以下示例把 `TOOL` 设为该脚本的绝对路径。从主工作区或主仓库登记的 worktree 中执行。脚本从 Git 找到主工作区，默认读主工作区的 `.claude/worktrees/pools.conf`。用 `bash "$TOOL" --config <路径> <命令>` 可指定其他配置，路径相对当前目录。找不到配置会退出。各份配置要使用相同的池名和路径对应关系，因为租约按主仓库和池名存放。

### 配置示例

```ini
[pool-1]
path=.claude/worktrees/pool-1
purpose=实现与测试
PORT=31001
post_claim=bash "$WT_POOL_REPO/.claude/worktrees/ue-set-port.sh"

[pool-base]
path=.claude/worktrees/pool-base
purpose=对比基线
```

池名用小写英文字母、数字、下划线或短横线，以字母或数字开头。每池必填 `path`，相对主工作区，或写绝对路径。Windows 可用 `D:/路径` 或 Git Bash 的 `/d/路径`。键名和 shell 变量名采用同样的规则，区分大小写。值从第一个等号后读到行尾，允许空格和其他等号。可以留空行，也可以用 `#` 写整行注释。用途、端口、其他键值和钩子按本机需要填写。让配置和本机产物遵循项目的忽略约定。

`post_claim` 是可选的本机 Bash 命令，从池根执行。钩子收到池名 `WT_POOL_NAME`、池路径 `WT_POOL_PATH`、主工作区路径 `WT_POOL_REPO`，以及每个配置键对应的 `WT_POOL_CFG_<键>`（如 `WT_POOL_CFG_PORT`）。值以原样传递，只有钩子命令交给 Bash 执行，所以只使用可信的本机配置。示例中的命令适用于已把 [UE 端口钩子样例](references/ue-set-port.sh) 放进主工作区 `.claude/worktrees/` 的项目。样例用 Git Bash 的 GNU sed 更新 Windows UE 编辑器的 `ServerPort` 并保留 CRLF。

初次登记或调整配置时运行 `bash "$TOOL" setup`。它核对已有目录、Git 工作区根和主仓库的 `git worktree list`。主仓库的池已加锁就保留，否则用 `git worktree lock --reason` 加锁，防止池暂时离线时被 `git worktree prune` 清掉登记。独立仓库会标明，哪怕它借用了主仓库的对象，也有独立的分支引用。把需要合回的工作派到主仓库登记的 worktree，独立克隆用于项目指定的基线等用途。

## 认领

```bash
bash "$TOOL" list
bash "$TOOL" claim pool-1 路名 feat/本路 起点引用
bash "$TOOL" claim pool-1 路名 feat/已有分支
bash "$TOOL" claim pool-base 基线路名 - 起点引用
```

- 新开一路时，从用途匹配且空闲、改动为零的池里选。被占用或有改动就换池，保住上一路的工作。脚本把未跟踪文件也算作改动，Git 忽略的文件可以保留供下次增量构建。
- 起点统一用主仓库解析。独立克隆里的同名分支或远端引用可能滞后。已经有人代为认领时，拿交接信息核对路径、分支和占用记录，直接开始自己的工作。
- 续做只有远端、本地尚无的分支时，在空闲池用 `claim <池> <路名> <分支> origin/<分支>` 建本地分支。省略起点的写法只查已有本地分支。
- 单独运行 `claim` 并看退出码。管道最后一个命令的成功可能掩盖认领失败，导致后续操作跑到别人分支。认领后用 `git -C "$POOL" branch --show-current` 和 `git -C "$POOL" status --short --untracked-files=all` 核对。基线用 `git -C "$POOL" rev-parse HEAD` 核对提交。
- 已有记录的路名和分支都匹配时，用不带起点的 `claim` 续用。脚本仍会占位并检查改动，必要时切回记录分支，再执行钩子。续用沿用原记录并返回原租约号。旧记录会提示「旧记录，无租约号」。路名或分支不符，或命令带了起点，先释放现有占用再认领。
- 记录池、路名、分支、起点 SHA 和入口返回的租约号（本脚本输出里的 `lease=`）。租约在脚本和编译器退出后仍有效。钩子失败、续用切换失败或首次切换失败且可能已动工作区时，脚本报错并保留记录，便于持有人核对分支、改动和钩子副作用，再修复或释放。

### 大批 LFS 资源怎么切

主仓库的 worktree 共用对象库和默认的本地 LFS 缓存。切到含大量新资源的提交时，smudge 会逐项下载，可能长时间卡在切换。只改文本且无需加载资源时，可用 `GIT_LFS_SKIP_SMUDGE=1 bash "$TOOL" claim …`，允许资源暂时以指针形式检出。

需要运行引擎时，切换或合并后先在对应工作区跑 `git lfs checkout` 补上缓存里已有的对象，缺的用 `git lfs pull` 补。确认要加载的资源开头没有 LFS 标记 `version https://git-lfs.github.com/spec/v1`，指针交给引擎会被当成损坏资源。若 `git lfs pull` 卡在索引刷新，确认是自己启动且确实卡住的进程再结束它，随后运行 `git status` 检查索引。其他工作区或 Git 客户端也可能在下载，它们完成的对象可以共享。

## 在池里干活

- 文件操作、构建、测试都以认领到的池为根；启动命令前核对根路径。忽略的本机脚本可能只在主工作区，用脚本的绝对路径，并显式传入池根。并发编译上限、端口、引擎参数和验证结果位置读项目的本机说明。
- 同仓库的分支、远端引用、仓库级配置、钩子默认共享，`git stash` 也是共享栈。需要暂存就先在自己的任务分支提交临时提交，避免其他会话弹出你的改动。Git 会阻止不同 worktree 同时检出同一分支，遇到提示先核对路径及分工。
- 按任务授权在本路分支提交并交回，主工作区操作、向远端推送和合并由对应负责人处理。这能保住其他会话所在的分支和它们正在使用的共享状态。

## 交回、合并和释放

交回写明池、分支、起点与最终提交、租约号、池内验证结果和证据位置。证据留日志、截图、视频、JSON、CSV、Markdown 等交付材料，清理自己生成的原始帧、工程副本、编译产物和临时用户目录。先检查其中是否有指向池的目录链接。Windows junction 验证确为链接后，用 Python `os.rmdir(链接路径)` 或 `cmd /c rmdir "链接路径"` 摘掉链接本身。Linux/macOS 的目录符号链接可用 `unlink`。之后再清理普通证据目录，避免递归沿链接删到池里的真文件。

合并确认后再释放。如果用户决定放弃这路且池里仍有改动，由用户决定提交到本路分支、留补丁或丢弃，处理干净再释放。用本脚本释放时，`LEASE` 是租约号，只有路名时用 `LANE`。

```bash
bash "$TOOL" release pool-1 --lease "$LEASE"
bash "$TOOL" release pool-1 --lane "$LANE"
```

优先用租约号，路名可能被复用。旧的 `lane=`、`branch=`、`since=` 三行文件也算占用，释放时用准确的 `--lane`。仅在确认原持有人已停用池且无法提供匹配凭据时用 `--force`。释放只移除主工作区 `.claude/worktrees/<池>.lease`，保留池、检出和分支。池仍检出该分支时，等下一次认领切走再删分支。

切换到新脚本时，让旧入口停止写租约再启用新入口，两者的文件格式兼容，旧入口没有原子占位。若进程被强制终止留下 `<池>.lease.lock`，先确认该池已无人认领、释放或执行钩子，再核对租约和池状态。若有 `<池>.lease.pending`，查看后清除这份未发布的记录，再移除残留的占位文件。已发布的租约仍按正常释放流程处理。
