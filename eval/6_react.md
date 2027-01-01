# Generative Agents 是怎么评估智能体行为可信度的？评估结果说明了什么

## 背景
为了验证生成式智能体（Generative Agents）在模拟人类行为时的表现，研究者设计了一项基于人类评估的实验，用以评估智能体行为的可信度（believability），并通过消融实验探究不同组件对可信度的影响 [GenerativeAgents, 第13页]。

## 评估方法与设计
- **评估任务与过程**：研究者招募了 100 名美国人类评估员（通过 Prolific 平台，有偿参与），让评估员观看沙盒世界（Smallville）中随机选择的智能体生活回放，并访问智能体记忆流中的所有信息 [GenerativeAgents, 第13页, 第14页]。
- **实验设计与访谈**：研究采用被试内设计（within-subjects design），让评估员对比同一智能体在不同架构及人类基线条件下生成的访谈回答，并按可信度进行从高到低的排名 [GenerativeAgents, 第13页]。访谈包含五个问题类别，分别测试：自我知识维护、记忆检索、计划生成、突发事件反应以及反思能力 [GenerativeAgents, 第13页]。
- **对比条件**：实验对比了 5 种条件：
  1. 完整生成代理架构（Full architecture） [GenerativeAgents, 第13页, 第14页]。
  2. 无反思架构（Ablated architecture with no access to reflection） [GenerativeAgents, 第13页, 第14页]。
  3. 无反思或计划架构（No access to reflection or planning） [GenerativeAgents, 第13页, 第14页]。
  4. 无记忆、计划或反思的完全消融架构（代表以往大语言模型代理的先前技术水平） [GenerativeAgents, 第13页, 第14页]。
  5. 人类众包工人编写行为的基线条件（Crowdworker condition） [GenerativeAgents, 第13页, 第14页]。
- **分析方法**：研究将排名数据转换为 TrueSkill 评分（类似于 Elo 评分系统的多玩家推广），以进行可解释的比较，并采用 Kruskal-Wallis 检验和 Dunn 事后检验来评估统计显著性 [GenerativeAgents, 第14页]。

## 评估结果与说明
- **完整架构表现最优**：评估结果表明，完整的生成代理架构产生了最具可信度的行为（TrueSkill 评分 $\mu = 29.89, \sigma = 0.72$） [GenerativeAgents, 第14页]。
- **组件缺失导致性能单调退化**：随着架构中记忆流组件（观察、计划、反思）的逐层剥离，代理行为的可信度显著下降 [GenerativeAgents, 第14页]。无反思架构次之（$\mu = 26.88$），接着是无反思或无计划架构（$\mu = 25.64$） [GenerativeAgents, 第14页]。表现最差的是完全消融架构（无记忆、计划或反思，$\mu = 21.21$） [GenerativeAgents, 第14页]。
- **显著的效应量与统计显著性**：将代表先前技术的完全消融条件与完整架构相比，标准化效应量高达 $d = 8.16$（即 8 个标准差） [GenerativeAgents, 第14页]。Kruskal-Wallis 检验和 Dunn 事后检验确认了条件之间整体差异具有统计显著性（$p < 0.001$） [GenerativeAgents, 第14页]。
- **人类众包基线的表现**：人类众包工人编写的条件（$\mu = 22.95$）表现较差，且与完全消融的基线之间没有显著的成对差异，这说明了代理架构在生成结构化响应时的优势或众包工人在角色扮演任务中的局限性 [GenerativeAgents, 第14页]。

## 小结
Generative Agents 的行为可信度评估表明，记忆、计划和反思机制对于生成人类般可信的智能体行为至关重要。完整架构在各项评估中显著优于消融版本和基线，证明了所提出架构设计的有效性 [GenerativeAgents, 第14页]。