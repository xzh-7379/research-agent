# Toolformer、ReAct 和 Self-RAG 分别需不需要训练模型及训练数据的来源

## 背景
本报告旨在回答 Toolformer、ReAct 和 Self-RAG 这三种方法分别是否需要训练模型，以及它们的训练数据是如何构建的问题。

## Toolformer 是否需要训练模型及训练数据来源
Toolformer 需要通过对语言模型进行微调（finetuning）来训练模型 [Toolformer, 第11页]。它会使用带有 API 调用的增强数据集对模型进行标准语言建模目标的微调 [Toolformer, 第4页]。
其训练数据是通过自顶向下（self-supervised）的方式构建的，利用语言模型本身在提示词引导下自主生成候选的 API 调用 [Toolformer, 第3页] [Toolformer, 第15页]。具体包括：模型对输入文本采样候选 API 调用位置并生成 API 调用 [Toolformer, 第3页]；执行 API 调用获取结果 [Toolformer, 第3页]；通过基于损失减少（loss reduction）的过滤机制保留能有效降低预测损失的 API 调用 [Toolformer, 第3页]；最后将筛选后的 API 调用及结果与原始输入文本交织合并，构建最终的微调数据集 [Toolformer, 第3页]。

## ReAct 是否需要训练模型及训练数据来源
ReAct 可以通过微调（fine-tuning）的方式来训练模型 [ReAct, 第6页]。在面对大动作空间的复杂任务或防止超出输入长度限制时，会探索并使用微调方法 [ReAct, 第9页]。
其训练数据是通过人工编写或收集任务的交互轨迹（trajectories）来构建的 [ReAct, 第4页] [ReAct, 第15页]。进行少样本微调时，研究人员会从训练集中随机选择样本，并手动编写包含“思考-动作-观察”步骤的 ReAct 格式轨迹作为示范 [ReAct, 第4页]；在决策和交互环境中则利用专家轨迹来改进或微调 [ReAct, 第15页]。

## Self-RAG 是否需要训练模型及训练数据来源
Self-RAG 需要训练模型 [Self-RAG, 第5页]。它通过对预训练语言模型进行微调来训练两个核心模型：生成器模型和评判器模型 [Self-RAG, 第5页]。
其训练数据是通过分别构建评判器和生成器数据来收集的 [Self-RAG, 第4页] [Self-RAG, 第5页]。对于评判器模型，利用先进的 LLM 对文本片段标注反射标记，为每种类型收集 4k 到 20k 的监督训练数据 [Self-RAG, 第5页]；对于生成器模型，利用训练好的评判器和检索模型对原始输入输出对进行增强和处理，生成能够模仿推理过程的监督数据 [Self-RAG, 第5页]。

## 对比小结
- **是否需要训练模型**：Toolformer、ReAct 和 Self-RAG 均支持或需要通过微调的方式来训练模型。其中 Toolformer 和 Self-RAG 明确依赖微调来让模型掌握特定能力（如 API 调用、生成和评判），而 ReAct 在面对复杂任务或大动作空间时也会选择微调来提升性能。
- **训练数据来源**：Toolformer 采用自监督方式，由模型自身生成并经损失过滤机制筛选数据；ReAct 依赖人工编写或收集专家交互轨迹（如“思考-动作-观察”示范）；Self-RAG 则结合了先进 LLM（如 GPT-4）标注的反射标记数据以及通过评判器和检索模型增强生成的监督数据。

## 参考出处
- [ReAct, 第4页]
- [ReAct, 第6页]
- [ReAct, 第9页]
- [ReAct, 第15页]
- [Self-RAG, 第4页]
- [Self-RAG, 第5页]
- [Toolformer, 第3页]
- [Toolformer, 第4页]
- [Toolformer, 第11页]
- [Toolformer, 第15页]

## 出处检查
有效 20 / 共 20 条