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
   - 结论：「查没查清」本身是模糊判断，提示词写得再细模型也能找到理由说查清了。退回第一版，用例 7 留在测试里标成已知问题。改进方向是程序检查：原计划不空时，不许 replanner 把计划清空（finish 或 continue 给空步骤都换回原计划）（12-31 已按这个做，见阶段 6）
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
4. **replanner 提前收工**（用例 7）：提示词管不住 → **12-31 已解决**：改成程序检查，见阶段 6 开头
5. executor 一步用满 4 轮时最慢（67 秒），阶段 7 分析耗时时可以拿日志说明

---

## 阶段 6：用例 7 程序检查 + arXiv 扩展（2026-12-31）

### 做了什么

**开头：用例 7（replanner 提前收工）改成程序检查**
- 规则：原来的 plan 不空、新的 steps 却是空的（模型选 finish，或 continue 但没给步骤），程序把 steps 换回 plan，打印「剩下的计划还有步骤，不能直接收工，按原计划继续」
- 位置：`finish → steps = []` 之后、`continue` 那段之前。换回后 `steps == plan`，后面按「计划不变」处理，replan_count 不加 1；plan 本来就空时（用例 4）不受影响
- `print(action：reason)` 挪到所有检查前面，输出顺序变成：模型的决定 → 程序拦截 → 计划不变
- 理由：模型偶尔会提前收工，提示词管不住，而提前收工的代价（报告漏内容、发现不了）比多做一步大得多，所以由程序兜底。replanner 补、删、改步骤的权力都还在，只是不能一下子清空计划

**6.1 提示词**
- planner 不改：拟计划时还没检索过，判断不了库里资料够不够；也避免能在本地查到的任务去调慢的 arXiv
- replanner 第 4 条：查不到的是论文列表里没有的论文，或换过角度还是查不到，就安排「在 arXiv 搜索 XX 的论文，关键词：英文关键词」，放在 steps 第一步；同一个内容只在 arXiv 搜一次；第 6 条（现第 7 条）：只有这一步写 arXiv，其他步骤不能提（executor 靠步骤里有没有 arxiv 决定给不给 search_arxiv）
- executor 第 8 条：用了 search_arxiv 时逐篇列出编号、标题、年份、库里是否已有；arXiv 结果只是候选，不标页码出处，不拿摘要回答具体做法
- writer 第 2 条：arXiv 结果只能在「资料不足」里列成可以补充的论文，不能当成论文内容写

**6.2 入库提议 + 程序核对**
- 先用临时脚本看了 search_arxiv 的原始返回：JSON 列表，每篇有 arxiv_id、title、year、summary、in_library；编号格式不统一（有 `cs/0408054` 这种老格式），核对时直接比较字符串
- State 加 `arxiv_results: Annotated[list, operator.add]`：executor 每次 search_arxiv 成功，把每篇的 `(编号, 标题, in_library)` 记下来，两个 return 都带上。和 `sources` 同一个道理：核对的标准要用工具的原始结果，不能用模型写的 past_steps
- `Replan`：action 加 `add_papers`；加 `arxiv_ids: list[str]`（放在 steps 前面）；action、steps 的 description 跟着改
- replanner 提示词加第 5 条：有 arXiv 结果时，只挑直接相关、库里还没有的论文（最多 2 篇）；steps 第一步按主题写「在论文库里查 XX 的……」，不写简称（提议时还没入库，没有简称；用户还可能选 n）；已经有「入库 arXiv 论文」记录的不再提
- `replanner_node`：
  - `if result.action == "continue"` 改成 `!= "finish"`，add_papers 给的 steps 也受「到上限换回 plan」「超过 6 步截断」管
  - **只在 action 是 add_papers 时核对**（模型选 continue 却填了编号也不会触发入库），每个编号过三关：在 `can_add` 里（arxiv_results 中 in_library 为 False 的编号）、没出现在任何「入库 arXiv 论文」开头的记录里、不和前面重复；再截到 MAX_ADD_PAPERS 篇
  - 一篇都没通过时打印「没有能入库的论文，当作 continue」；return 每次都带 `pending_papers`

**6.3 confirm_add + 路由 + main.py**
- `confirm_add_node`（async）：interrupt 前只取值、拼文字（按编号从 arxiv_results 查标题，去重）；y → 程序逐篇 `call_tool("add_paper", ...)`；n → 「用户选择不入库」。两种情况都往 past_steps 追加**一条**记录 `("入库 arXiv 论文：编号、编号", 结果)`，并把 pending_papers 清空
- `route_after_replan`：plan 空 → writer；做满 MAX_TOTAL_STEPS → writer；pending 不空 → confirm_add；否则 → executor。入库排在前两条后面：没有剩下的步骤或步数用完时，入了库也用不上
- `route_after_confirm`：plan 空 → writer；做满 MAX_TOTAL_STEPS → writer（入库记录也算一步）；否则 → executor
- 搭图：confirm_add 用 `logged` 包好；replanner 的去向加 `"confirm_add"`；confirm_add 后接条件边。打印所有边确认是 11 条
- `main.py`（Claude 写）：两段 astream 改成 `while True` 循环，这一轮没出现 `__interrupt__` 就说明图跑完了；approve 和 confirm_add 共用一段问 y/n 的代码；初始输入加 `pending_papers`、`arxiv_results`；`LIBRARY = "demo_library"`
- 演示用的论文库 `~/Code/paper-agent/demo_library` 是从 backup_9papers 复制的：不动评测库和 paper-agent 的真库；选 y 以后 MemGPT 就进库了，删掉重新复制就能再演示一遍

**test_replanner.py**：10 个用例。每个用例加 `arxiv`（none / first）和 `pending` 字段，程序自动检查：原计划不空却返回空计划、arXiv 步骤超过一步或不在第一步、不该有 arXiv 却有、pending 和期望不一样，都打印 ⚠
- 用例 3、6、7 的期望改成：查不到 MemGPT 应该在第一步安排 arXiv（被程序拦下时没有也算正常）
- 用例 8：arXiv 已经搜过、没搜到 → 不能再安排
- 用例 9：arXiv 搜到 MemGPT 和 Zep → 只提 2310.08560
- 用例 10：和 9 一样，但已经有「用户选择不入库」的记录 → 不再提

### 遇到的问题
1. **用例 7 用程序检查解决了**：上午跑两遍，用例 6、7 四次都选了 finish，四次都被拦下，plan 原样保留。用例 6 第二遍的理由是「GenerativeAgents 的长期记忆设计已在第一步顺带查到」，正是提示词第 1 条明令禁止的说法，说明这件事确实只能交给程序
2. **程序只拦「清空」，拦不住「删掉其中一步」**：6.2 测试时用例 7 有一遍选了 continue，把查检索那步换成了 arXiv 搜索，计划不空，程序检查不管。这是有意的边界：删单个步骤是 replanner 的正常权力（用例 1 删 GenerativeAgents、用例 6 删 MemGPT 局限都是该删的），要分清该删和不该删又回到了那个模糊判断。今天用例 7 跑了 4 遍，1 遍删错 → 已知不足
3. **模型还没搜 arXiv 就选了 add_papers**（用例 6 第一遍）：arxiv_results 是空的，程序核对后 pending 为空，打印「没有能入库的论文，当作 continue」，steps 里的 arXiv 搜索照常执行。程序核对在测试里真的拦下了一次
4. **拒绝入库会死循环**：用户选 n、什么都不记的话，replanner 下一轮又看到那次 arXiv 结果，又提入库，又问用户。改成 confirm_add 不管 y / n 都记一条「入库 arXiv 论文」。而且选 y 以后 arxiv_results 里记的还是搜索那一刻的 in_library=False，光靠第一关拦不住，所以程序也要查入库记录
5. **写 replanner 核对时的坑**（多数不报错）：
   - 循环变量叫 `result`，把模型的返回值覆盖了：arxiv_results 不空时 `result.arxiv_ids` 报 AttributeError，为空时什么错都没有，没搜过 arXiv 的测试全会过
   - 函数里的 `past_steps` 是 `format_past` 拼好的字符串（和阶段 3 的 plan / plan_text 是同一个坑），遍历它报 ValueError；改成从 `state.get("past_steps", [])` 取原始列表
   - `set.add(x)` 不是往自己的集合里放，要写 `can_add.add(x)`
   - 判断「编号在不在某条记录里」不能直接 `in 列表`，要逐条看「编号 in 这句步骤名」
   - 截断写成了 `if 超过 / else 打印`，截断以后「等待确认入库」那句就不打印了；两件事是先后，不是二选一
6. **executor 记 arxiv_results 时把列表当成了字典**：`json.loads` 返回的是列表，直接 `chunk["arxiv_id"]` 报 TypeError，要先 for 一篇一篇取
7. **写 confirm_add 时的坑**：
   - `state.get("pending")` 键名写错（应该是 pending_papers），`.get` 不报错，pending 永远是空的，用户选 y 也入不了任何论文
   - 入库调成了 `search_arxiv`：参数不对，call_tool 返回「错误：」字符串，选 y 却一篇都没入库，程序照样往下跑
   - 把 call_tool 返回的字符串当字典取 `["summary"]`（TypeError）
   - arxiv_results 里同一篇可能出现两次（一步里搜两轮），显示前要去重
   - 用户的回答和入库结果共用 `answer` 一个变量，能跑但容易糊涂
8. **写路由时的坑**（都不报错）：最后一个 return 写成 writer（永远回不到 executor）；步数上限写成 MAX_REPLANS（做到第 4 步就收工）；`>` 应为 `>=`；pending 判断放在最前面（没有步骤可做也会去入库）；route_after_confirm 一开始没检查步数
9. **demo_library 没复制就运行**：FileNotFoundError。长报错直接看最后一行
10. **arXiv 关键词太泛就搜不到**：第二次演示时 replanner 给的关键词带 architecture，搜出一堆硬件论文，executor 没换关键词就回答了，之后按「只搜一次」也不再安排。executor 第 4 条加了「没搜到要找的那篇就换关键词再搜一次，只用论文名或方法名」
11. **writer 把无关的论文列成「可以补充的论文」**（Dalorex、图神经网络之类）：writer 第 2 条加了「只列直接相关的；一篇都没有就写 arXiv 上也没搜到」，下一次运行只列了 MemGPT
12. git 提交漏了 prompts.py，用 `git commit --amend --no-edit` 补进上一次提交

### 测试结果# 开发记录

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
   - 结论：「查没查清」本身是模糊判断，提示词写得再细模型也能找到理由说查清了。退回第一版，用例 7 留在测试里标成已知问题。改进方向是程序检查：原计划不空时，不许 replanner 把计划清空（finish 或 continue 给空步骤都换回原计划）（12-31 已按这个做，见阶段 6）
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
4. **replanner 提前收工**（用例 7）：提示词管不住 → **12-31 已解决**：改成程序检查，见阶段 6 开头
5. executor 一步用满 4 轮时最慢（67 秒），阶段 7 分析耗时时可以拿日志说明

---

## 阶段 6：用例 7 程序检查 + arXiv 扩展（2026-12-31）

### 做了什么

**开头：用例 7（replanner 提前收工）改成程序检查**
- 规则：原来的 plan 不空、新的 steps 却是空的（模型选 finish，或 continue 但没给步骤），程序把 steps 换回 plan，打印「剩下的计划还有步骤，不能直接收工，按原计划继续」
- 位置：`finish → steps = []` 之后、`continue` 那段之前。换回后 `steps == plan`，后面按「计划不变」处理，replan_count 不加 1；plan 本来就空时（用例 4）不受影响
- `print(action：reason)` 挪到所有检查前面，输出顺序变成：模型的决定 → 程序拦截 → 计划不变
- 理由：模型偶尔会提前收工，提示词管不住，而提前收工的代价（报告漏内容、发现不了）比多做一步大得多，所以由程序兜底。replanner 补、删、改步骤的权力都还在，只是不能一下子清空计划

**6.1 提示词**
- planner 不改：拟计划时还没检索过，判断不了库里资料够不够；也避免能在本地查到的任务去调慢的 arXiv
- replanner 第 4 条：查不到的是论文列表里没有的论文，或换过角度还是查不到，就安排「在 arXiv 搜索 XX 的论文，关键词：英文关键词」，放在 steps 第一步；同一个内容只在 arXiv 搜一次；第 6 条（现第 7 条）：只有这一步写 arXiv，其他步骤不能提（executor 靠步骤里有没有 arxiv 决定给不给 search_arxiv）
- executor 第 8 条：用了 search_arxiv 时逐篇列出编号、标题、年份、库里是否已有；arXiv 结果只是候选，不标页码出处，不拿摘要回答具体做法
- writer 第 2 条：arXiv 结果只能在「资料不足」里列成可以补充的论文，不能当成论文内容写

**6.2 入库提议 + 程序核对**
- 先用临时脚本看了 search_arxiv 的原始返回：JSON 列表，每篇有 arxiv_id、title、year、summary、in_library；编号格式不统一（有 `cs/0408054` 这种老格式），核对时直接比较字符串
- State 加 `arxiv_results: Annotated[list, operator.add]`：executor 每次 search_arxiv 成功，把每篇的 `(编号, 标题, in_library)` 记下来，两个 return 都带上。和 `sources` 同一个道理：核对的标准要用工具的原始结果，不能用模型写的 past_steps
- `Replan`：action 加 `add_papers`；加 `arxiv_ids: list[str]`（放在 steps 前面）；action、steps 的 description 跟着改
- replanner 提示词加第 5 条：有 arXiv 结果时，只挑直接相关、库里还没有的论文（最多 2 篇）；steps 第一步按主题写「在论文库里查 XX 的……」，不写简称（提议时还没入库，没有简称；用户还可能选 n）；已经有「入库 arXiv 论文」记录的不再提
- `replanner_node`：
  - `if result.action == "continue"` 改成 `!= "finish"`，add_papers 给的 steps 也受「到上限换回 plan」「超过 6 步截断」管
  - **只在 action 是 add_papers 时核对**（模型选 continue 却填了编号也不会触发入库），每个编号过三关：在 `can_add` 里（arxiv_results 中 in_library 为 False 的编号）、没出现在任何「入库 arXiv 论文」开头的记录里、不和前面重复；再截到 MAX_ADD_PAPERS 篇
  - 一篇都没通过时打印「没有能入库的论文，当作 continue」；return 每次都带 `pending_papers`

**6.3 confirm_add + 路由 + main.py**
- `confirm_add_node`（async）：interrupt 前只取值、拼文字（按编号从 arxiv_results 查标题，去重）；y → 程序逐篇 `call_tool("add_paper", ...)`；n → 「用户选择不入库」。两种情况都往 past_steps 追加**一条**记录 `("入库 arXiv 论文：编号、编号", 结果)`，并把 pending_papers 清空
- `route_after_replan`：plan 空 → writer；做满 MAX_TOTAL_STEPS → writer；pending 不空 → confirm_add；否则 → executor。入库排在前两条后面：没有剩下的步骤或步数用完时，入了库也用不上
- `route_after_confirm`：plan 空 → writer；做满 MAX_TOTAL_STEPS → writer（入库记录也算一步）；否则 → executor
- 搭图：confirm_add 用 `logged` 包好；replanner 的去向加 `"confirm_add"`；confirm_add 后接条件边。打印所有边确认是 11 条
- `main.py`（Claude 写）：两段 astream 改成 `while True` 循环，这一轮没出现 `__interrupt__` 就说明图跑完了；approve 和 confirm_add 共用一段问 y/n 的代码；初始输入加 `pending_papers`、`arxiv_results`；`LIBRARY = "demo_library"`
- 演示用的论文库 `~/Code/paper-agent/demo_library` 是从 backup_9papers 复制的：不动评测库和 paper-agent 的真库；选 y 以后 MemGPT 就进库了，删掉重新复制就能再演示一遍

**test_replanner.py**：10 个用例。每个用例加 `arxiv`（none / first）和 `pending` 字段，程序自动检查：原计划不空却返回空计划、arXiv 步骤超过一步或不在第一步、不该有 arXiv 却有、pending 和期望不一样，都打印 ⚠
- 用例 3、6、7 的期望改成：查不到 MemGPT 应该在第一步安排 arXiv（被程序拦下时没有也算正常）
- 用例 8：arXiv 已经搜过、没搜到 → 不能再安排
- 用例 9：arXiv 搜到 MemGPT 和 Zep → 只提 2310.08560
- 用例 10：和 9 一样，但已经有「用户选择不入库」的记录 → 不再提

### 遇到的问题
1. **用例 7 用程序检查解决了**：上午跑两遍，用例 6、7 四次都选了 finish，四次都被拦下，plan 原样保留。用例 6 第二遍的理由是「GenerativeAgents 的长期记忆设计已在第一步顺带查到」，正是提示词第 1 条明令禁止的说法，说明这件事确实只能交给程序
2. **程序只拦「清空」，拦不住「删掉其中一步」**：6.2 测试时用例 7 有一遍选了 continue，把查检索那步换成了 arXiv 搜索，计划不空，程序检查不管。这是有意的边界：删单个步骤是 replanner 的正常权力（用例 1 删 GenerativeAgents、用例 6 删 MemGPT 局限都是该删的），要分清该删和不该删又回到了那个模糊判断。今天用例 7 跑了 4 遍，1 遍删错 → 已知不足
3. **模型还没搜 arXiv 就选了 add_papers**（用例 6 第一遍）：arxiv_results 是空的，程序核对后 pending 为空，打印「没有能入库的论文，当作 continue」，steps 里的 arXiv 搜索照常执行。程序核对在测试里真的拦下了一次
4. **拒绝入库会死循环**：用户选 n、什么都不记的话，replanner 下一轮又看到那次 arXiv 结果，又提入库，又问用户。改成 confirm_add 不管 y / n 都记一条「入库 arXiv 论文」。而且选 y 以后 arxiv_results 里记的还是搜索那一刻的 in_library=False，光靠第一关拦不住，所以程序也要查入库记录
5. **写 replanner 核对时的坑**（多数不报错）：
   - 循环变量叫 `result`，把模型的返回值覆盖了：arxiv_results 不空时 `result.arxiv_ids` 报 AttributeError，为空时什么错都没有，没搜过 arXiv 的测试全会过
   - 函数里的 `past_steps` 是 `format_past` 拼好的字符串（和阶段 3 的 plan / plan_text 是同一个坑），遍历它报 ValueError；改成从 `state.get("past_steps", [])` 取原始列表
   - `set.add(x)` 不是往自己的集合里放，要写 `can_add.add(x)`
   - 判断「编号在不在某条记录里」不能直接 `in 列表`，要逐条看「编号 in 这句步骤名」
   - 截断写成了 `if 超过 / else 打印`，截断以后「等待确认入库」那句就不打印了；两件事是先后，不是二选一
6. **executor 记 arxiv_results 时把列表当成了字典**：`json.loads` 返回的是列表，直接 `chunk["arxiv_id"]` 报 TypeError，要先 for 一篇一篇取
7. **写 confirm_add 时的坑**：
   - `state.get("pending")` 键名写错（应该是 pending_papers），`.get` 不报错，pending 永远是空的，用户选 y 也入不了任何论文
   - 入库调成了 `search_arxiv`：参数不对，call_tool 返回「错误：」字符串，选 y 却一篇都没入库，程序照样往下跑
   - 把 call_tool 返回的字符串当字典取 `["summary"]`（TypeError）
   - arxiv_results 里同一篇可能出现两次（一步里搜两轮），显示前要去重
   - 用户的回答和入库结果共用 `answer` 一个变量，能跑但容易糊涂
8. **写路由时的坑**（都不报错）：最后一个 return 写成 writer（永远回不到 executor）；步数上限写成 MAX_REPLANS（做到第 4 步就收工）；`>` 应为 `>=`；pending 判断放在最前面（没有步骤可做也会去入库）；route_after_confirm 一开始没检查步数
9. **demo_library 没复制就运行**：FileNotFoundError。长报错直接看最后一行
10. **arXiv 关键词太泛就搜不到**：第二次演示时 replanner 给的关键词带 architecture，搜出一堆硬件论文，executor 没换关键词就回答了，之后按「只搜一次」也不再安排。executor 第 4 条加了「没搜到要找的那篇就换关键词再搜一次，只用论文名或方法名」
11. **writer 把无关的论文列成「可以补充的论文」**（Dalorex、图神经网络之类）：writer 第 2 条加了「只列直接相关的；一篇都没有就写 arXiv 上也没搜到」，下一次运行只列了 MemGPT
12. git 提交漏了 prompts.py，用 `git commit --amend --no-edit` 补进上一次提交

### 测试结果
- `test_replanner.py`：用例 7 程序检查做完后 7 个用例连跑两遍、6.1 后 8 个用例连跑两遍、6.2 后 10 个用例连跑两遍，都没有 ⚠。用例 1 在 6.2 第一遍没补 ToT（第二遍补了），偶发
- `python nodes.py`（executor 做 arXiv 那一步）：第 1 轮关键词太泛，第 2 轮换成论文标题搜到 2310.08560；arxiv_results 记下了两轮共 10 篇；回答里有编号、没有页码出处，sources 为空
- **main.py 选 y**（「MemGPT 和 Generative Agents 在长期记忆的设计上有什么不同」）：本地没找到 → arXiv 搜到 2310.08560 → 只提这一篇 → 确认 → `已下载并加入论文库：MemGPT（…），共 56 个片段` → 下一步 `search_papers(paper="MemGPT")` 直接搜到第 6 页。**同一个服务器进程里入库后马上就能检索到**。报告里 MemGPT 一节有第 2、3、6 页出处，出处检查 18/18 有效。日志里 confirm_add 一行 71.28 秒，tools 里有程序调的 add_paper
- main.py 第二次：arXiv 没搜到 MemGPT，没有入库确认，流程照常走完；第 3 次 replan 选 finish 被拦下，最后一步「检索与反思机制」照常执行，出处 9/9
- **main.py 选 n**：`用户选择不入库` → 之后不再提入库、不再搜 arXiv → GenerativeAgents 查完（又拦下一次 finish）→ 「资料不足」只列了 2310.08560、没有出处，出处 6/6

### 留给后面
1. replanner 偶尔删掉不该删的单个步骤（用例 7 今天 1/4）：程序只拦清空 → README 已知不足
2. 入库前 replanner 按「查不到就删」删了 planner 原本的「MemGPT 记忆管理与检索策略」，入库后没有补回来，报告里 MemGPT 的检索策略只有一句带过
3. 选 n 以后「在论文库里查 MemGPT」那一步 executor 一个工具都没调就回答了没有。结果对，还省了调用，但没按「先检索再回答」
4. 报告里「资料不足」偶尔排在「对比小结」前面，不影响内容
5. **test_graph.py 还只处理 approve 一次 interrupt**：现在可能停在 confirm_add。阶段 7 的评测脚本要照 main.py 改成循环，approve 自动 y、confirm_add 自动 n，保证两组用同一个论文库
6. 用例 1 偶尔不补 ToT，阶段 7 前再跑一次回归看看
7. 查库里没有的论文那一步 executor 还是容易用满 4 轮
8. executor 一步用满 4 轮时最慢（67 秒），阶段 7 分析耗时时可以拿日志说明

---

## 阶段 7：对比评测（2027-01-01）

### 做了什么
这一阶段的代码全部由 Claude 写，我负责运行、核对结果。

- **ReAct 基线**（`baseline.py`）：同样的模型、同样三个只读工具、同样的论文清单，不拟计划、不重新规划，整个任务交给一个工具循环，最多 20 轮，最后一条回答就是报告。写法照搬 executor 的工具循环（白名单、记 sources、到上限再问一次）。基线提示词（`prompts.py` 的 `baseline_prompt`）= executor 的工具规则 + writer 的报告要求，两组报告的格式和出处规则一样
- **评测任务**（`eval_tasks.py`）：6 个任务（两篇对比、单篇深入、按主题、三篇对比、库里没有的论文、单篇·实验评估），共 24 个要点。没用调提示词时用过的任务。要点主体写在括号外，例子和数字放在括号里
- **要点核对**（`eval_check.py`）：每个要点在评测库里检索一次，打印最相关的片段，确认库里查得到（不调模型）。第一遍有 4 个要点的片段不够有力，改了查询词和要点写法后重查
- **评测脚本**（`eval_run.py`）：实验组照 main.py 循环处理 interrupt，按文字开头判断（「这是将要执行的计划」→ y，其他 → n，评测不入库）；基线用 `logged("baseline", ...)` 包一层，日志格式一致；thread_id 带时间戳；每个任务每组存一个 json 和 md；writer 接在后面的「参考出处」在统计前去掉，两组都只查正文
- **评分和结果表**（`eval_score.py`）：每份报告调一次模型，结构化输出逐条判断要点（先理由后结论，条数不对重问），不告诉模型是哪一组；生成 `eval/results.md`
- **人工复核**（`eval/人工复核.md`）：对照 12 份报告逐条复核 48 条判断

### 结果

| 指标 | Plan-and-Execute | ReAct 基线 |
|---|---|---|
| 完成率 | 6/6 | 6/6 |
| 要点覆盖率（模型评分） | 16/24（66.7%） | 19/24（79.2%） |
| 要点覆盖率（人工复核） | 17/24（70.8%） | 20/24（83.3%） |
| 出处有效率 | 83/83 | 98/98 |
| 平均模型工具调用 | 8.3 | 5.3 |
| 平均程序工具调用 | 6.0 | 1.0 |
| 平均耗时（去掉任务 5） | 66.5 秒 | 25.1 秒 |

按任务（人工复核）：任务 1 两篇对比 2/5 对 5/5；任务 2 单篇 3/4 对 3/4；任务 3 按主题 3/3 对 2/3；任务 4 三篇对比 3/4 对 4/4；任务 5 库里没有的论文 3/4 对 3/4；任务 6 单篇·实验评估 3/4 对 3/4。

### 分析
1. **按主题的任务 P&E 更好**：基线查一轮就写报告，漏了 GenerativeAgents、还写进了无关的 Toolformer；P&E 先找出三篇，再每篇查一步
2. **单篇任务没区别**：两组漏同一个要点，P&E 更贵
3. **计划拆偏时 P&E 更差**（任务 1）：planner 加了题目没问的两步「实验效果」，每篇做法只有一步，细节没查到；replanner 第 2 步后判断对了想收工，被「不许清空」拦下，多做了两步。基线能看到全部结果，专门查了 RAG-Sequence / RAG-Token
4. **单步隔离导致错误结论**（任务 4）：「ReAct 要不要训练」这一步只检索到微调的几页，报告写成「三者都需要微调」；基线在 ReAct 上连查近 10 轮，写对了
5. 结论：P&E 的质量上限由计划拆分决定；这种规模的任务一个 ReAct 循环装得下，「上下文短」的优势没体现；P&E 的价值主要在可控性（审批、进度可见、程序检查）

### 遇到的问题
1. **要点要先确认库里查得到**：第一遍核对有 4 个要点的检索片段对不上，其中「ReAct 靠少样本提示」那条改了查询词还是被附录里的轨迹片段挤掉。两组查它难度一样，保留
2. **评分模型有误判**：48 条里 2 条判得太严（两组各一条）；还有几条结论对、理由是编的。所以做了人工复核，两组写法相同的地方按同一标准处理
3. **arXiv 接口限流**：任务 5 的 search_arxiv 多次返回 503、429，实验组一次运行 553 秒。耗时对比去掉任务 5。实验组报告把「搜索出错」写成了「arXiv 上没搜到」
4. **报告长度没控制**：基线平均约 1340 字，实验组约 1090 字，两边提示词都要求 1000 字以内
5. **程序兜底的代价**：任务 1 里「原计划不空不许清空」拦下了一次其实正确的 finish，多做了两步
6. **不在评测任务上调提示词重跑**：那样等于看了考题改答案。改进方向写进面试问答，要用一批新任务验证
7. 出处检查真实漏网一例：基线在 Toolformer 的句子后面标了 `[RAG, 第2页]`，页码被检索过，程序判有效

### 留给后面
1. README 写评测结果要照实写：覆盖率低于基线，写清楚原因和适用边界
2. test_graph.py 还是阶段 4 的写法，推 GitHub 前删掉或注明被 eval_run.py 取代
3. eval/ 整个文件夹提交进仓库：12 份报告原文、results.md、人工复核.md 都是评测的证据，里面没有密钥10.08560 → 只提这一篇 → 确认 → `已下载并加入论文库：MemGPT（…），共 56 个片段` → 下一步 `search_papers(paper="MemGPT")` 直接搜到第 6 页。**同一个服务器进程里入库后马上就能检索到**。报告里 MemGPT 一节有第 2、3、6 页出处，出处检查 18/18 有效。日志里 confirm_add 一行 71.28 秒，tools 里有程序调的 add_paper
- main.py 第二次：arXiv 没搜到 MemGPT，没有入库确认，流程照常走完；第 3 次 replan 选 finish 被拦下，最后一步「检索与反思机制」照常执行，出处 9/9
- **main.py 选 n**：`用户选择不入库` → 之后不再提入库、不再搜 arXiv → GenerativeAgents 查完（又拦下一次 finish）→ 「资料不足」只列了 2310.08560、没有出处，出处 6/6

### 留给后面
1. replanner 偶尔删掉不该删的单个步骤（用例 7 今天 1/4）：程序只拦清空 → README 已知不足
2. 入库前 replanner 按「查不到就删」删了 planner 原本的「MemGPT 记忆管理与检索策略」，入库后没有补回来，报告里 MemGPT 的检索策略只有一句带过
3. 选 n 以后「在论文库里查 MemGPT」那一步 executor 一个工具都没调就回答了没有。结果对，还省了调用，但没按「先检索再回答」
4. 报告里「资料不足」偶尔排在「对比小结」前面，不影响内容
5. **test_graph.py 还只处理 approve 一次 interrupt**：现在可能停在 confirm_add。阶段 7 的评测脚本要照 main.py 改成循环，approve 自动 y、confirm_add 自动 n，保证两组用同一个论文库
6. 用例 1 偶尔不补 ToT，阶段 7 前再跑一次回归看看
7. 查库里没有的论文那一步 executor 还是容易用满 4 轮
5. executor 一步用满 4 轮时最慢（67 秒），阶段 7 分析耗时时可以拿日志说明