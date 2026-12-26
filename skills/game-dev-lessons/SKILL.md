---
name: game-dev-lessons
description: >
  游戏开发的实战判据与清单：数值模拟与调参、机制准入、经济与奖惩、玩家感知、反馈与界面、玩法验收、评审与试玩节奏，以及讨论设计时的默认倾向。
  A supplement, not the entry point for open-ended design talk: design-discuss leads discussions,
  game-design-theory answers theory questions, game-ui-design covers UI principles, design-iterate runs multi-view reviews.
  Use when running or reading numeric simulations, tuning balance parameters, a tuning change shows no effect,
  simulation and in-game results disagree, checking whether a new mechanic, state, economy rule or threshold
  should be admitted, diagnosing playtest feedback such as "too weak", "didn't notice", "confusing",
  the same complaint surviving several fixes,
  or writing acceptance criteria for a gameplay feature.
  触发：数值模拟、调参、改了没效果、模拟和实机对不上、新机制准入、经济与奖惩、阈值、试玩反馈、玩家没注意到、改了几轮玩家还说一样、玩法验收、五格、新设计项检查表、问题行。
---

# 游戏开发实战经验

在真实项目里跑模拟、调参、评审、试玩时踩出来的判据与清单，已去掉项目锚点，可直接用在别的游戏项目上。game-design-theory 给的是书本框架，这里给的是落到实操的判据。

**项目裁决优先。** 每一条都是默认倾向；和项目已经拍板的口径冲突时，以项目为准。

按场景找条目，只读对应的参考文件。

## 数值模拟与调参 → [references/sim-and-tuning.md](references/sim-and-tuning.md)

跑数值试验的工作环（先建模、写死逐格预期、再跑、逐格对照、修模型再选下一批）在 model-predict-verify，本节是它要用的判据。

1. 模拟结论要能复现，样本要够
2. 模拟代理只会用它认识的东西，新机制要接进决策模型
3. 快慢两套工具结论相反时，分歧本身就是诊断信号
4. 调参：先用极值测杠杆动不动，再二分收敛
5. 数值是放大系数，结构才是放大器：加料前按杠杆从高到低排除

## 机制与经济 → [references/mechanics-and-economy.md](references/mechanics-and-economy.md)

6. 机制准入与健康检查：一句话说不清的机制是设计欠债
7. 经济、奖惩与阈值的设计清单
13. 多出口资源的量尺、需求环与漏斗、软边、商店靠升级还是靠欲望、共同终点后休憩、归属只留一个定义

## 玩家感知与反馈 → [references/player-facing.md](references/player-facing.md)

8. 玩家感知到了才算做完
9. 反馈与界面的判断标准

## 验收与评审 → [references/acceptance-and-review.md](references/acceptance-and-review.md)

10. 游戏侧的验收：验完整的消费链，按感知通道选测量方式
11. 设计评审与试玩的节奏；判定条件只用玩家看得见的信息
15. 修玩家报的毛病：先问照着修的那套设计对不对；连改三次结果不动就看结构

## 讨论设计的默认方式 → [references/discussing-design.md](references/discussing-design.md)

12. 先结构后内容；规格只写客观动作；要重做的系统先按现状认；关系词先问清、先框架后细节、推理链回查起点、规则推出来的结果不另加规则、结论跟证据、讲规则带例子（design-discuss 讨论时会指到这一条）
14. 五格：从问题行开始的设计项检查表，先问要不要做、再问怎么做；两处固定时刻、判定规则、输出格式 → [references/five-cells.md](references/five-cells.md)

## 来源

作者在一个 Godot 塔防项目（2026-04 至 07，约 450 条经验）和一个 UE 多人项目里积累的经验，2026-09 去掉项目锚点后收入；第 13 条与第 12 条的后五点来自 2026-10-25 那个 UE 项目的一次资源结构讨论；第 14 条由同一讨论引出，10-26 在两例上试用后定稿。第 12 条的「规则推出来的结果，不另加规则去压」来自 2026-12-20 同一个项目的一次规则讨论：新规则推出了一个看着像老毛病的结果，助手为压住它列了两个另加规则的选项，还写了一句没核过的「看得出来」；拍板人两个选项都不要，要求管不到的照实写，随后定为长期规矩。第 15 条来自 2026-12 同一个项目：同一处手感三周改了多轮，补偿规则反复增加、替换和删除，拍板人要求质疑设计、不打补丁；同一时期还有一次反例，助手没查实就把毛病算到设计头上，复核后查明是公共逻辑造成的。
