# 开发记录

## 阶段 1：planner（2026-12-28）

### 做了什么
- `Plan` 结构化输出：只有一个字段 `steps: list[str]`，Field 的说明会随请求发给模型
- `planner_node`：从 MCP 服务器取论文清单（简称：标题）→ 填进提示词 → `with_structured_output(Plan)` 调模型 → 硬检查（0 步报错，超过 6 步只留前 6 步）→ 返回 `{"plan": 步骤列表}`
- `test_planner.py`：5 类任务（两篇对比、单篇深入、按主题、三篇对比、库里没有的论文），自动检查步数、禁用词、一步里出现几个论文简称

### 遇到的问题
1. **计划太粗**：第一版只拆出 2 步，每步都是「如何评估和处理……」，一步里有两件事，executor 一次检索很可能只覆盖一半。
   提示词加了两条：同一篇论文的不同方面要分开（举了「怎么判断」和「判断后怎么处理」做反例）；计划至少 3 步。
2. **安排了查不到的步骤**：三篇对比时出现「在 CoT、ToT 和 ReAct 之间查区别」。一步查三篇，而且论文里没有现成的对比段落，区别应该由写报告时对照各步结果得出。
   提示词改成：不要安排查区别的步骤，要对比局限就每篇分开查。测试脚本加了「一步里出现两个以上简称就报警」。
3. **测试脚本误报**：RAG 是 Self-RAG、CRAG 的一部分，被算成两篇。改成去掉被其他简称包含的匹配。
4. **代码错误**：
   - 调用 `async def` 函数没加 `await`，拿到的是还没执行的 coroutine 对象，解包时报 TypeError
   - 函数返回两样（列表和文字）时拿错了变量，字典列表被填进提示词。**不报错**，但模型看到的是一串乱的字典。改成函数只返回文字

### 结果
最后一轮 5 个任务都是 3–5 步，一步只查一篇，没有写报告、查区别的步骤，库里没有的 MemGPT 没被当成简称。

### 面试要点
- 为什么计划里不安排「查区别」：论文只讲自己的方法，区别要对照各步结果得出，交给 writer
- 为什么还要程序做硬检查：结构化输出只保证格式是列表，不保证步数合理

---

## 阶段 2：executor（2026-12-29）

### 做了什么
- 定义 State（task、plan、past_steps、replan_count、pending_papers、report）。`plan` 是还没做的步骤，`past_steps` 是做完的 `(步骤, 结果)`，用 `operator.add` 追加
- `format_past`：把 past_steps 拼成「第 X 步：…… / 结果：……」，空列表返回「还没有已完成的步骤」
- `executor_node`：取 `plan[0]` → 只绑三个只读工具（search_papers、list_papers、search_arxiv）→ 循环前用 `format_messages` 拼一次 messages → 最多 4 轮工具调用 → 没有 tool_calls 时的回答就是这一步的结果 → 返回 `past_steps` 追加一个、`plan` 去掉第一步
- 白名单：执行前检查工具名在不在只读名单里，不在就返回「错误：」，不执行
- 到上限：追加一句「不要再调工具，根据已查到的内容直接回答」再问一次，还是没文字才用兜底的话
- `test_executor.py`：planner 拟计划，executor 一步一步做到 plan 空；没连图，手动模拟 reducer（past_steps 用 + 接上，plan 直接覆盖）

### 遇到的问题
1. **模型看不到工具结果（不报错）**：第一版每一轮都重新 `format_messages` 拼一份新的消息，只有 system 和 human 两条；多传的 `history=messages` 因为提示词里没有这个空，被悄悄忽略。模型每轮都看不到上一轮的工具结果，只会重复调工具。改成循环前拼一次，之后回复和工具结果都 append 进同一个列表
2. **列表套列表**：`format_messages` 本身就返回列表，外面又包了一层 `[ ]`；`append([response])`、`append(results)` 也把列表当成一个元素放进去。改成直接 append 消息，多条工具结果用 `extend`
3. **返回值格式**：`past_steps` 返回二元组 `(step, answer)`，`operator.add` 做的是 `列表 + 返回值`，列表加二元组会报 TypeError。要返回 `[(step, answer)]`
4. 小错误：`ainvoke` 拼成 `ainovke`（AttributeError）；ToolMessage 的 `content` 写成 `context`（ValidationError）；f-string 里多写了一个 `f`；`state["past_steps"]` 改成 `.get`，防止第一次进来还没有这个键
5. **安全**：`mcp_conn.call_tool` 能调服务器上所有工具，包括会改动论文库的 add_paper。模型虽然只绑了三个工具，程序还是要再检查一遍名单
6. **到上限直接放弃会浪费已查到的内容**：改成再问模型一次

### 测试结果
- 简称写错（Generative Agents）：模型先调 list_papers 看简称，再用 GenerativeAgents 检索
- 两个任务共 9 步全部完成，每步都有出处，内容和原文对得上；很多步是第 1 轮全库检索，第 2、3 轮换关键词并限定论文

### 发现的问题（留给后面的阶段）
1. **需要 replanner 的真实例子**：按主题的任务里，第 1 步查出用到自我反思的是 Reflexion 和 Self-RAG，但后面三步（Reflexion、Self-RAG、GenerativeAgents）是 planner 一开始看标题定好的，第 1 步的结果没有影响后面。第 1 步如果查出 planner 没想到的论文，按死计划做就会漏查。→ 阶段 3 replanner
2. **出处格式不统一**：出现 `[Self-RAG, 第22页, 第28页]`。已在 executor 提示词第 7 条加反例；阶段 5 程序检查时还要再看
3. **出处是否真在工具结果里**：打印只显示前 100 个字，像 `[Self-RAG, 第1页]` 这种没法确认。→ 阶段 5 出处检查
4. planner 偶尔一步写两篇（「在 Self-RAG 和 CRAG 里查实验效果」），executor 也能处理，暂不改
5. 同一步里几次检索都拿到同一页（Self-RAG 第 5 页三次），不影响结果，暂不处理