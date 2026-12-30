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


---

## 阶段 3：replanner + 整张图 + 上限（2026-12-29）

### 做了什么
- `Replan` 结构化输出：`reason`（放第一个，先写理由再做决定）、`action: Literal["continue", "finish"]`、`steps`（剩下的步骤，直接覆盖 plan）
- `format_plan`：把剩余计划拼成「1. …」每步一行，空列表返回「没有剩下的步骤」
- `replanner_node`：取论文清单 → 拼输入（总任务、已完成步骤、剩余计划）→ 调模型 → 硬检查 → 返回 `plan` 和 `replan_count`
  - finish 时程序把 steps 清空，State 里不存 action，路由函数只看「plan 空了就去 writer」
  - 硬检查：continue 但没给步骤当作 finish；超过 6 步截断
  - `replan_count` 只在新 steps 和原 plan 不一样时 +1；提示词要求计划不改时一字不改地放回
  - 到 MAX_REPLANS 后不再改计划、按原计划做完（不是直接收工），模型选 finish 照样放行
- `route_after_replan`：plan 空 → writer；做满 MAX_TOTAL_STEPS → writer；否则 → executor。先判断 plan 空，避免正常收工时误打印「做满上限」
- `writer_node` 占位：把 past_steps 拼起来当报告，阶段 5 替换
- 在 nodes.py 末尾搭图：START → planner → executor → replanner →（executor / writer）→ END
- executor 按步骤决定给哪些工具：步骤里提到 arXiv 才给 search_arxiv，否则只给 `LOCAL_TOOLS`；白名单检查用同一份名单
- `test_replanner.py`：手写 past_steps 假结果直接喂给 replanner，6 个用例；`test_graph.py`：用 `astream` 跑整张图

### 遇到的问题
1. **提前收工**：按主题找论文的那一步，结果里每篇带一句概括，replanner 就认为「各自怎么做」已经查清，直接 finish。提示词加了：按主题找论文只说明有哪些论文，每篇都要有专门查它的步骤才算查清
2. **把没做的步骤当成做过的删掉**（偶发）：模型说「存储部分已完成」，删掉了还在剩余计划里的存储那步。提示词加了「剩下的计划都还没执行」。偶发问题改完连跑两遍测试
3. **查不到对比的一方就收工**（真实运行发现）：查不到 MemGPT，replanner 以「无法对比」为由 finish，Generative Agents 一步都没查。提示词加了「一部分查不到不影响其他部分」，并把这次的真实输出做成用例 6
4. **executor 乱用 search_arxiv**：步骤没要求，提示词也限制了，模型还是调了两次，用掉 2 轮。改成程序按步骤决定给哪些工具
5. **代码错误**（大多不报错）：
   - `"pase"` 拼错，模板缺 `past` 变量（报错）
   - past_steps、plan 直接把列表填进提示词，模型看到的是 Python 列表写法（不报错）
   - `plan` 存了格式化后的字符串，拿它和新步骤列表比较永远不相等（不报错）
   - 直接改 `state["replan_count"]`：LangGraph 只认返回值（不报错）
   - `steps = result.steps` 之后截断写成 `result.steps = result.steps[:6]`，返回的 steps 没截断（不报错，打印看起来还是对的）
   - 到上限时提前 `return`，跳过了后面的打印。改成把 steps 换回 plan，让后面的代码按「计划不变」处理
   - 少了 `compile()`；`add_conditional_edges` 少了去向列表（运行不报错，但画图看不出真实结构）

### 测试结果
- `test_replanner.py` 6 个用例全过（偶发问题修完后连跑两遍）
- 自我反思任务：planner 这次只安排了 Reflexion、Self-RAG，第 1 步查出的也是这两篇，replanner 判断计划不变，没有提前收工，3 步完成
- MemGPT 任务：第 1 次 replan 删掉「MemGPT 局限性」、保留 Generative Agents 的两步，是真实的计划调整；第 2 次在查完 Generative Agents 的设计后 finish，删掉了「局限性」那步。理由写的是「对比一方缺失」，但总任务问的是设计，结果可以接受，没再改提示词

### 留给后面的问题
1. 出处格式 `[Reflexion, 第4页, 第5页]` 仍然出现，提示词管不住 → 阶段 5 程序检查
2. 出处简称带空格 `[Generative Agents, 第8页]` → 阶段 5 出处检查要能处理
3. 出处被拿来标注「库里有这篇论文」（`[RAG, 第3页]`），跟页码内容无关 → 阶段 5
4. 步骤里简称写成 `Generative Agents`，executor 报错后按错误信息自己改正，暂不处理
5. 按主题检索的步骤容易用满 4 轮（重复调 list_papers），暂不处理
---

## 阶段 4：计划审批（2026-12-30）

### 做了什么
- `approve_node`：取出 plan → `format_plan` 拼成文字 → `answer = interrupt(计划文字)` 把计划交给用户 → 回答 `strip().lower()` 后是 y 就原样返回 `{"plan": plan}`，否则打印「用户取消」、返回 `{"plan": []}`
  - interrupt 之前只做取值、拼文字这种没有副作用的事，print 放在 interrupt 之后（恢复时节点会从头重跑）
- `route_after_approve`：plan 空 → END，否则 → executor。取消 = 返回空 plan，和阶段 3「finish = 返回空 plan」同一个思路，State 不加字段
- `builder.compile(checkpointer=InMemorySaver())`：暂停时存下 State，恢复时按 thread_id 接着跑
- 图改成：START → planner → approve →（executor / END），executor 之后不变
- `main.py`（新建）：输入问题 → 第一次 `astream(inputs, config)` 跑到 approve 停住 → 从 `chunk["__interrupt__"][0].value` 取出计划打印 → `input()` 问 y/n，输错重新问 → 第二次 `astream(Command(resume=answer), config)` → 打印报告。两次用同一个 config，全程包在同一个 `async with MCPAdapter(...)` 里（恢复后 executor 还要调工具）
- `test_graph.py`：审批自动选 y；每个任务用 task 本身作 thread_id

### 遇到的问题
1. **interrupt 交出去的是提示语，不是计划**（不报错）：第一版写成 `interrupt("这是将要执行的计划，如允许请按 y")`，算好的 `plan_text` 没用上，main.py 拿到的只有这句话，用户等于闭着眼审批。interrupt 括号里放什么，main.py 就拿到什么
2. **回答没去空格**（不报错）：只写了 `.lower()`，输入 `" y"` 会被当成取消。改成 `.strip().lower()`
3. **取消时没有打印**：取消后图安静结束，看起来和程序出错退出一样，自检时也没法确认是取消。加了 `[approve]` 打印
4. **旧边没删**（不报错，代码检查时发现）：加了 `planner → approve`，但 `planner → executor` 还在。planner 后面同时连着两个节点，executor 会不等审批直接跑，选 n 也拦不住。删掉后用「打印图里所有的边」自检确认
5. **test_graph.py 要跟着改**：有 checkpointer 后 astream 必须传 thread_id；图会停在 approve，要再用 `Command(resume="y")` 跑一次。多个任务不能共用一个 thread_id：后一个任务会接在前一个的存档上，past_steps 是 operator.add，传入的 `[]` 接在旧列表后面，前一个任务的步骤会混进来（不报错）

### 测试结果
- 选 n：打印取消，approve 之后直接结束，executor 一次都没运行（planner 前程序调的 list_papers 不算）
- 选 y：main.py 完整跑通 MemGPT 任务，3 步后 finish，打印占位报告
- test_graph.py 自动选 y 跑通 MemGPT 任务

### 留给后面的问题
1. **replanner 提前收工又出现一次**（test_graph 那次，偶发）：第 2 步结果里检索机制只有一句提到，replanner 认为「大部分已涵盖」，删掉了专门查检索和更新机制的第 3 步。和阶段 3 问题 1 是同一类（一两句提到当成查清）。阶段 6 改 replanner 提示词时一起处理，并把这次做成 test_replanner 用例 7
2. replanner 的 reason 偶尔写成英文，提示词没规定语言，只影响打印 → 阶段 5 改提示词时加「用中文」
3. 出处被拿来标注「库里没有 MemGPT」（`[Reflexion, 第5页]`）→ 阶段 5 出处检查
4. executor 查 MemGPT 的步骤用满 4 轮，最后一轮查的是 Generative Agents，暂不处理
5. 输错重新问（如输入 abc）还没实测，下次运行时顺手测

---

## 阶段 5：writer + 出处检查 + 运行日志 + 收尾（2026-12-30）

### 做了什么
- `writer_prompt`（10 条）：只根据 past_steps 写，不用自己的知识；查不到的部分如实写、不放弃另一方；出处格式、简称以论文列表为准；「资料不足」一节不标出处；结构为背景 / 按子问题分节 / 对比小结（或小结）/ 资料不足；参考文献列表交给程序
- `writer_node`：取论文清单 → `writer_prompt | llm` → 报告为空时用各步结果拼接兜底 → `check_citations` → 末尾一次接上「## 参考出处」「## 出处检查」
- State 加 `sources: Annotated[list, operator.add]`：executor 每次 search_papers 成功（不是「错误：」开头）就 `json.loads`，把每条结果的 `(paper, page)` 记下来，两个 return 都返回
- `check_citations(report, sources)`：sources 去空格放进集合 → 用 `find` 一个个找方括号 → 没有「页」字的跳过 → 中文逗号换英文、`split(",")` → 简称去空格，页码去「第」「页」和空格 → `isdigit()` 后 `int()` → 在集合里算有效，否则无效；页码不是数字直接算无效。只用 find / split / replace，不用正则
- 参考出处：`sorted(set(valid))`；无效的按原顺序列（页码可能是文字，不能和数字一起排序）
- main.py：`save_report` 存到 `reports/年月日_时分秒.md`；inputs 加 `"sources": []`；`.gitignore` 加 `reports/`。存文件放在 main.py 而不是 writer 节点：测试脚本也会调 writer，放在节点里每跑一次测试就多一个文件
- `test_writer.py`：2 个用例，用阶段 4 真实运行的 past_steps，用例 2 故意少给一页；`test_citations.py`：12 个用例，不调模型
- `StateGraph(State)` 上一行加 `# noinspection PyTypeChecker`：PyCharm 对 TypedDict 的类型推断误报，运行没问题
- **5.4 运行日志**（照搬 paper-agent 的 run_log.py，改名 logger.py）：
  - `logged(name, func)` 造一个新函数 wrapper 交给图：前后计时，跑完往 `logs/<thread_id>.jsonl` 追加一行（time、node、seconds、tools）；executor 那行多记 `step`（`state["plan"][0]`，节点不改 state，wrapper 返回前 plan[0] 还是这一步）
  - `mcp_conn.call_tool` 第一行把 `{"name", "args"}` 加进全局的 `current["tools"]`，放在名字检查之前，写错名字的调用也算
  - nodes.py 搭图时 `add_node("planner", logged("planner", planner_node))`，节点函数不改；测试脚本直接调节点函数，不写日志
  - 和 paper-agent 不同的三处：一次运行一个文件（原来都追加到 run.jsonl）、工具多记参数、executor 多记步骤
  - main.py：开始运行时取时间作 `run_id`，同时当 thread_id、日志名、报告名（`save_report(report, run_id)`），报告和日志一一对应；最后不管 y / n 都打印日志路径
  - approve 的耗时不含人思考的时间，不用专门处理：第一次运行到 interrupt 时抛异常停住，wrapper 后面写日志的代码不执行；恢复后 approve 重跑，interrupt 直接返回，记的是 0.0 秒
- **5.5 收尾**：Replan 的 reason 加「用中文」；replanner 提示词加「只被一两句顺带提到不算查清」「逐字复制，简体字和标点也不能改」「即使没法对比也要把查得到的一方查完」（原计划阶段 6 做，提前到这里）；test_replanner 加用例 7

### 遇到的问题
1. **writer 把 `[Reflexion, 第5页]` 抄进「资料不足」**：阶段 4 真实运行时 executor 拿它标注「库里没有 MemGPT」，writer 照抄。这一页确实被检索到过，程序检查会判有效，只能靠提示词。第 7 条原来只说「这类说明不标出处」，太抽象；改成「结果里这类话后面带着出处也要去掉；资料不足一节不标任何出处」，连跑两遍通过
2. **核对出处必须用工具的原始结果**：past_steps 里只有模型写的回答，回答里的出处本身就可能是编的，拿它当标准等于让模型自己证明自己 → State 加 sources
3. **写 check_citations 的坑**（多数不报错）：
   - `while True` 没写 break：`find` 返回的 -1 被当成位置继续用（-1 表示倒数第一个字），start 每轮被挪回句尾，死循环
   - `continue` 会跳过后面的代码，`start = right + 1` 要放在切片后面、判断之前，否则遇到不是出处的括号又会死循环
   - 报告里拆出来的页码是字符串，sources 里是整数，`"8" == 8` 是 False，必须 `int()`
   - 不是数字的页码一开始什么都没做，被悄悄丢掉，有效率会被抬高 → 补 else 记进 invalid
   - 是数字的直接放进 valid，没和集合比对，等于没检查
4. **writer 拼接末尾的坑**：参考出处每行没加 `- `，Markdown 里单个换行会连成一行；拆二元组顺序反了（`for page, paper`）；join 拿错列表（`lines` 和 `lines_1` 名字太像）；缩进放在 if 外面 → 没有无效出处时也出现「无效的出处：」，放进 for 里面 → 每条都接一次、越来越长。最后改名 `ref_lines` / `bad_lines`，两块各自拼好、一次接到报告后面
5. 在终端直接粘 Python 代码报 `command not found: from`：要先进 `python`，或者用 `python -c "..."`
6. **`.gitignore` 其实没有 `reports/`**（不报错）：上次改了没保存。提交时 `git status` 里 reports/ 是 untracked，`.gitignore` 又不在改动列表里，才发现。用 `cat .gitignore` 和 `git check-ignore -v reports/` 确认后补上
7. **mcp_conn 照搬时只记了工具名**：`append(name)` 是 paper-agent 的写法，这边要 `append({"name": name, "args": args})`。只记名字不报错，但看不出每次查了什么；以后统计时混着字符串和字典，取 `t["name"]` 会报 TypeError
8. **replanner 提前收工，提示词改了三版都没完全管住**：
   - 跑回归测试时用例 6（查不到 MemGPT 就收工）又不过了，理由是「Generative Agents 已经顺带查到一部分」「没法对比」
   - 第一版：加「只被一两句顺带提到不算查清」+ 规则 4「即使没法对比也要查完」→ 用例 1–6 通过，新加的用例 7（检索机制只被一句提到）不过
   - 第二版：再加「剩下每一步都有三句以上的具体说明才能 finish」→ 用例 7 还是不过：第 2 步结果正好三句，模型把整步结果算成「详细说明」
   - 第三版：换成「看步骤本身，范围大的步骤不算做过范围小的步骤」+ 改 action 的 Field 说明 → 用例 7 一过一不过，用例 1（没补 ToT）、6（又 finish）反而坏了
   - 结论：「查没查清」本身是模糊判断，提示词写得再细模型也能找到理由说查清了。退回第一版，用例 7 留在测试里标成已知问题。改进方向是程序检查：原计划不空时，不许 replanner 把计划清空（finish 或 continue 给空步骤都换回原计划）
   - 模型输出波动大，同一版提示词两遍结果可能不同，单跑一遍说明不了问题

### 测试结果
- `test_citations.py`：11 个用例全过（用例 12 页码是范围，第四步时手动测过）
- `test_writer.py`：用例 1 出处 6/6 有效，Reflexion 没再出现；用例 2 故意少给的第 2 页被列为无效（1/3 有效）
- main.py 跑「对比 Self-RAG 和 CRAG 怎么处理不可靠的检索结果」：4 步完成，sources 跨步骤正常累加，出处检查 14/14 有效，报告保存到 reports/
- `python logger.py`：两个假节点（一个 async、一个普通 def）各写一行，executor 那行有 step 和工具参数
- 5.4 做完后 main.py 再跑同一个任务：输入 abc 会重新问（阶段 4 遗留的这一项测完了）；4 步完成，出处检查 19/19 有效，报告和日志同名
  - 日志 11 行：planner 1、approve 1、executor 4、replanner 4、writer 1；工具调用 17 次（executor 的 search_papers 11 次，程序调的 list_papers 6 次）
  - 各节点耗时合计 160.26 秒，墙钟 164 秒，差的约 4 秒正好在 planner 结束和 approve 结束之间，就是输入 abc、y 的时间；approve 记的是 0.0 秒
  - 第 2 步（Self-RAG 不可靠时怎么处理）用满 4 轮，67.69 秒，占总耗时四成多
- test_replanner：第一版提示词连跑两遍，用例 1–6 都过；用例 7 不过（已知问题）

### 发现的问题（留给后面）
1. writer 仍会写 `[Self-RAG, 第4页, 第6页]`，提示词第 5 条没完全管住。程序检查能正确拆开计数，不影响结果，暂不处理
2. **replanner 把「检索结果」原样放回时写成了繁体「检索結果」**：程序逐字比较，字符串不相等，`replan_count` 多算一次。5.5 已在提示词里加「逐字复制，简体字和标点也不能改」，没装简繁转换的库，程序没法统一转换。之后的运行里继续观察
3. 出处检查只能查「这一页有没有被检索到过」，查不了「内容和这一页对不对得上」 → README 已知不足
4. **replanner 提前收工**（用例 7）：提示词管不住，已知问题。改进方向是程序检查（见问题 8）→ README 已知不足
5. executor 一步用满 4 轮时最慢（67 秒），阶段 7 分析耗时时可以拿日志说明