# Chain-of-Thought 提示是怎么做的？在哪些任务上有效，对模型规模有什么要求

## 背景
本报告介绍了 Chain-of-Thought (CoT) 提示的核心机制、适用任务范围以及对模型规模的具体要求。

## Chain-of-Thought 提示的做法
Chain-of-thought 提示通过在少样本提示（few-shot prompting）的示例中引入由三元组 $\langle \text{输入, 思维链, 输出} \rangle$ 组成的提示来引导模型 [CoT, 第2页]。其中的思维链是一系列通往最终输出的中间自然语言推理步骤 [CoT, 第2页]。

## 有效的任务类型
Chain-of-thought 提示在需要推理能力的任务上非常有效，主要涵盖以下几类：
1. **算术推理（Arithmetic Reasoning）**：例如数学应用题基准测试 GSM8K、SVAMP、ASDiv、AQuA 和 MAWPS [CoT, 第2页] [CoT, 第3页] [CoT, 第21页]。该方法对更复杂问题的性能提升更显著 [CoT, 第5页]。
2. **常识推理（Commonsense Reasoning）**：例如 CSQA、StrategyQA、Date、Sports 和 SayCan 等任务 [CoT, 第22页]。
3. **符号推理与操作（Symbolic Reasoning）**：例如字母拼接（Last Letter Concatenation）和硬币翻转状态追踪（Coin Flip）等任务 [CoT, 第22页]。

## 对模型规模的要求
Chain-of-thought 提示是模型规模的一项涌现能力（emergent ability） [CoT, 第4页]。它对小型模型不会产生积极的性能影响，只有在使用规模达到约 100B 参数的模型时才会带来性能提升 [CoT, 第4页]。研究发现，较小规模的模型会生成流利但逻辑不通的思维链，其表现反而不如标准提示 [CoT, 第4页]。

## 小结
Chain-of-thought 提示通过在提示中构建中间推理步骤，能够有效解锁大语言模型在算术、常识和符号推理等复杂任务上的潜力，但该方法高度依赖约 100B 参数以上的大模型规模。