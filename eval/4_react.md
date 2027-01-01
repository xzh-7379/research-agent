# Toolformer、ReAct 和 Self-RAG 分别需不需要训练模型？训练数据是怎么来的

## 背景
本文旨在探讨 Toolformer、ReAct 和 Self-RAG 这三种方法在模型训练需求上的差异，以及它们各自的训练数据来源与构建方式。

## Toolformer
* **是否需要训练模型**：Toolformer 需要对语言模型进行微调（finetune） [Toolformer, 第3页]。
* **训练数据是怎么来的**：
  1. 从纯文本数据集 $C$ 开始，利用语言模型的上下文学习能力采样大量的潜在 API 调用 [Toolformer, 第2页]。
  2. 执行这些 API 调用，并通过过滤标准（判断获取的响应是否有助于预测未来的 Token，即加入 API 调用及其结果是否能使损失减少至少 $\tau_f$）来筛选有用的 API 调用 [Toolformer, 第2页] [Toolformer, 第3页]。
  3. 将保留的 API 调用与原始输入交织合并，构建成一个增强了 API 调用的新数据集 $C^*$ [Toolformer, 第3页] [Toolformer, 第4页]。
  4. 使用标准语言建模目标对模型进行微调 [Toolformer, 第4页]。

## ReAct
* **是否需要训练模型**：ReAct 主要采用基于提示词（Prompting）的方法（通过少样本示例指导推理和行动），但也支持进行微调（Fine-tuning） [ReAct, 第4页] [ReAct, 第6页]。
* **训练数据是怎么来的**：
  * 在提示词阶段，通过从训练集中随机选择少量案例（如 HotpotQA 和 Fever 分别选 6 个和 3 个），由人工编写 ReAct 格式的轨迹作为少样本示例 [ReAct, 第4页]。
  * 在微调阶段（例如在 HotpotQA 上使用 3,000 个示例），依赖人类编写的数据或专家轨迹 [ReAct, 第6页]。

## Self-RAG
* **是否需要训练模型**：Self-RAG 需要训练两个模型：批评模型（Critic $C$）和生成器模型（Generator $M$） [Self-RAG, 第4页]。
* **训练数据是怎么来的**：
  * **批评模型（Critic）的数据**：利用如 GPT-4 这样的先进 LLM 对每个片段的反射标记（reflection tokens）进行预测和人工评估对齐，为每种类型收集 4k-20k 的监督训练数据 $D_{critic}$ [Self-RAG, 第5页]。
  * **生成器模型（Generator）的数据**：给定输入-输出对 $(x, y)$，使用训练好的检索模型和批评模型对原始输出 $y$ 进行增强，精确模仿推理过程（评估是否需要检索、相关性、支持度和整体效用），从而构建包含反射标记的监督数据集 $D_{gen}$ [Self-RAG, 第5页]。

## 对比小结
* **训练需求**：Toolformer 需要对模型进行监督微调以学会何时及如何使用工具 [Toolformer, 第4页]；ReAct 主要作为提示词方法运行，但也可通过少量人类编写的示例进行微调 [ReAct, 第4页] [ReAct, 第6页]；Self-RAG 需要分别训练批评模型和生成器模型 [Self-RAG, 第4页]。
* **训练数据构建方式**：Toolformer 通过模型自身采样、执行并基于损失减少进行自动过滤来构建 API 增强数据集 [Toolformer, 第2页] [Toolformer, 第4页]；ReAct 依赖人工编写的少样本轨迹或人类专家数据 [ReAct, 第4页] [ReAct, 第6页]；Self-RAG 则结合了强大 LLM（如 GPT-4）对反射标记的标注以及利用训练好的检索和批评模型对输入输出对进行自动化数据增强 [Self-RAG, 第5页]。