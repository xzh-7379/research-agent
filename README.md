# research-agent：文献调研助手

一个用 Plan-and-Execute 架构做的文献调研 agent（命令行程序）。

给它一个研究问题，比如「对比 Self-RAG 和 CRAG 怎么处理不可靠的检索结果」，它会：

1. 先拟一份 3–6 步的检索计划，交给用户审批
2. 审批通过后一步一步在论文库里检索
3. 每做完一步，根据查到的内容决定继续、改计划还是收尾
4. 论文库里没有的论文，去 arXiv 搜候选；用户确认后由程序入库，再接着查
5. 最后写一份带出处（论文 + 页码）的调研报告，程序逐条核对出处是不是工具真正返回过的

论文库完全复用我的上一个项目 [paper-agent](https://github.com/xzh-7379/paper-agent) 的 MCP 服务器，这个项目没有写新工具。

我还拿它和同模型、同工具的 ReAct 基线做了对比评测。结果是**总体上基线覆盖更全、更便宜**，Plan-and-Execute 只在「先找出相关论文、再逐篇查清」的任务上更好。详见[评测](#评测)。

---

## 架构

LangGraph 手写图：6 个节点、11 条边。

```
研究问题
   │
   ▼
planner ───── 拟 3–6 步计划（Pydantic 结构化输出）
   │
   ▼
approve ───── interrupt：y 执行 / n 取消 ──n──▶ END
   │ y
   ▼
executor ◀──────────────────────────────────────┐
   │  只做计划的第一步：模型 + 只读工具，最多 4 轮        │
   ▼                                              │
replanner ─── 看结果，三选一                        │
   │  ├─ continue：保留或改写剩下的计划 ─────────────┤
   │  ├─ add_papers：程序核对 arXiv 编号             │
   │  │     ▼                                       │
   │  │  confirm_add ── interrupt：y 程序入库 / n 跳过 ┘
   │  └─ finish / 计划做完 / 步数用完
   ▼
writer ────── 只用已完成步骤的结果写报告，程序核对出处
   │
   ▼
reports/<运行编号>.md    logs/<运行编号>.jsonl
```

State：

```python
class State(TypedDict):
    task: str                                     # 研究问题
    plan: list[str]                               # 还没做的步骤，plan[0] 是当前这一步
    past_steps: Annotated[list, operator.add]     # 做完的 (步骤, 结果)，往后追加
    replan_count: int                             # 改了几次计划
    pending_papers: list[str]                     # 核对通过、等待确认入库的 arXiv 编号
    report: str                                   # 最终报告
    sources: Annotated[list, operator.add]        # search_papers 返回过的 (论文简称, 页码)
    arxiv_results: Annotated[list, operator.add]  # search_arxiv 返回过的 (编号, 标题, 是否已在库里)
```

防死循环的上限（`config.py`）：

| 名字 | 值 | 管什么 |
|---|---|---|
| MAX_REPLANS | 3 | 最多改几次计划，到了以后按剩下的计划做完 |
| MAX_TOTAL_STEPS | 8 | 总共最多几步（入库记录也算一步），到了直接去 writer |
| MAX_TOOL_ROUNDS | 4 | executor 做一步最多调几轮工具 |
| MAX_ADD_PAPERS | 2 | 一次最多入库几篇 |

---

## 和 paper-agent 的 MCP 服务器的关系

这个项目是 paper-agent 论文库服务器的另一个客户端，同一套工具同时服务两个 agent：

```
paper-agent（问答 agent）  ─┐
                           ├─ stdio ─▶ 论文库 MCP 服务器（paper-agent/library_server.py）
research-agent（调研 agent）┘            search_papers / list_papers / search_arxiv / add_paper ...
```

- 用 stdio 启动服务器，命令用 **paper-agent 自己 `.venv` 里的 python**：faiss、arxiv 这些依赖只装在那边，这个项目不用装
- 服务器按**工作目录**决定连哪个论文库，所以换库只要换一个文件夹名，代码不用改

用到的工具：

| 工具 | 谁用 |
|---|---|
| search_papers | executor 里的模型 |
| list_papers | executor 里的模型；planner、replanner、writer 前由程序取论文清单 |
| search_arxiv | executor 里的模型，**只在步骤里写了 arXiv 时才交给模型** |
| add_paper | **只由 confirm_add 节点里的程序调用**，模型拿不到 |

---

## 关键设计

1. **executor 一次只做一步**：只看总任务、已完成步骤的结果和当前这一步，看不到剩下的计划。每一步内部是一个小 ReAct 循环。
2. **replanner 只做决定，由程序把关**：用结构化输出给出 continue / add_papers / finish。finish 时程序把 plan 清空，路由函数只看「plan 空没空、步数满没满、有没有待入库的论文」，State 里不存 action。
3. **原计划没做完时，不许一下子清空计划**：replanner 偶尔会把「一句话顺带提到」当成「已经查清」，提前收工。提示词改了三版都管不住，最后改成程序检查：原计划不空、新计划却是空的，就换回原计划继续。
4. **会改动论文库的操作不交给模型**：模型只有只读工具。入库要过三关：replanner 提议 → 程序核对编号（必须在 `arxiv_results` 里、当时不在库里、没处理过，最多 2 篇）→ 用户确认后由程序调用 add_paper。不管用户选 y 还是 n 都记一条入库记录，防止反复提议。
5. **按步骤决定给哪些工具**：步骤里写了 arXiv 才给 search_arxiv；执行前的白名单检查用同一份名单。
6. **interrupt 放在单独的节点里**：节点恢复时会从头重新执行，所以 approve 和 confirm_add 在 interrupt 之前只取值、拼文字，入库放在 interrupt 之后，不会入库两次。
7. **出处由程序核对**：核对的标准是工具的原始返回（`sources`），不是模型写的步骤结果。报告末尾附「参考出处」和「出处检查：有效 x / 共 y 条」。
8. **运行日志**：`logged()` 把每个节点包一层，跑完往 `logs/<运行编号>.jsonl` 写一行（节点、耗时、工具名和参数），节点函数本身不用改。

---

## 环境和运行

### 1. 先准备好 paper-agent

这个项目依赖 paper-agent 的论文库服务器。先按 [paper-agent 的 README](https://github.com/xzh-7379/paper-agent) 把它 clone 下来、建好它的 `.venv`、建好论文库。

默认路径是 `~/Code/paper-agent`，两个项目放在同一个目录下：

```
~/Code/
├── paper-agent/      # 论文库服务器和它的 .venv
└── research-agent/   # 这个项目
```

放在别的地方的话，改 `mcp_conn.py` 里的 `PAPER_AGENT_DIR`。

### 2. 装这个项目的依赖

```bash
cd ~/Code/research-agent
uv venv --python 3.12
source .venv/bin/activate
uv pip install -r requirements.txt
```

在项目根目录建 `.env`：

```
GEMINI_API_KEY=你的 Key
```

模型在 `config.py` 里设置，用的是 Gemini（langchain-google-genai）。

### 3. 选论文库

`main.py` 里的 `LIBRARY` 决定连 paper-agent 下的哪个文件夹：

| LIBRARY | 是什么 |
|---|---|
| `"."` | paper-agent 的主论文库 |
| `"backup_9papers"` | 评测用的固定 9 篇库（`eval_run.py`、`mcp_conn.py` 自检用它，不要往里入库） |
| `"demo_library"` | 演示用的库（`main.py` 默认用它） |

后两个文件夹不在 paper-agent 的仓库里，要自己建。一个论文库就是三样东西：`papers.json`（论文清单）、`papers/`（PDF）、`index/`（向量索引）。按 paper-agent 的 README 建好主库（9 篇）以后，把这三样复制出两份：

```bash
cd ~/Code/paper-agent
mkdir backup_9papers
cp -r papers.json papers index backup_9papers/
cp -r backup_9papers demo_library
```

要在主库还是 9 篇、没有入库过别的论文时复制，评测库才和我评测时用的一样。

演示时选 y 入库以后，新论文就进了 demo_library。想重新演示「库里没有 → 去 arXiv 找」，删掉 demo_library 再从 backup_9papers 复制一份。

### 4. 运行

```bash
python main.py
```

输入研究问题，看到计划后输入 y 执行、n 取消。中途如果 replanner 提议入库 arXiv 论文，会再问一次 y / n。

可以试这个问题（demo_library 里没有 MemGPT，会走一遍 arXiv 搜索和入库确认）：

```
MemGPT 和 Generative Agents 在长期记忆的设计上有什么不同
```

跑完以后报告存在 `reports/<运行编号>.md`，每个节点的耗时和工具调用存在 `logs/<运行编号>.jsonl`，两个文件同名。

### 自检脚本

| 命令 | 测什么 | 调不调模型 |
|---|---|---|
| `python mcp_conn.py` | 连上服务器、列出工具、检索一次 | 不调 |
| `python logger.py` | 日志写法（两个假节点） | 不调 |
| `python test_citations.py` | 出处检查函数，12 个用例 | 不调 |
| `python test_planner.py` | planner，5 类任务 | 调 |
| `python test_executor.py` | planner + executor 手动连着跑 | 调 |
| `python test_replanner.py` | replanner，10 个手写用例（回归测试） | 调 |
| `python test_writer.py` | writer 和出处检查 | 调 |

---

## 评测

### 方法

- **对照组**：同样的模型、同样三个只读工具、同样的论文清单和报告要求，去掉 planner 和 replanner，整个任务交给一个 ReAct 工具循环（最多 20 轮），最后一条回答就是报告（`baseline.py`）
- **任务**：6 个多步任务，共 24 个「报告应该覆盖的要点」（`eval_tasks.py`），类型有两篇对比、单篇深入、按主题（没指定论文）、三篇对比、库里没有的论文、单篇·实验评估。都没在调提示词时用过；每个要点先在评测库里检索确认查得到（`eval_check.py`）
- **运行**：两组用同一个固定的 9 篇评测库；实验组审批自动选 y，入库确认自动选 n（`eval_run.py`）
- **评分**：模型逐条判断每个要点有没有覆盖，不告诉它是哪一组（`eval_score.py`）；之后我对照 12 份报告人工复核了全部 48 条判断，46 条一致，两组各改一条

### 结果

| 指标 | Plan-and-Execute | ReAct 基线 |
|---|---|---|
| 完成率 | 6/6 | 6/6 |
| 要点覆盖率（人工复核） | 17/24（70.8%） | 20/24（83.3%） |
| 要点覆盖率（模型评分） | 16/24（66.7%） | 19/24（79.2%） |
| 出处有效率 | 83/83（100%） | 98/98（100%） |
| 平均模型工具调用 | 8.3 | 5.3 |
| 平均程序工具调用（取论文清单） | 6.0 | 1.0 |
| 平均耗时（去掉任务 5） | 66.5 秒 | 25.1 秒 |

任务 5 那次 arXiv 接口多次返回 503、429，大部分时间在等接口，所以平均耗时去掉了它（算上是 147.6 秒对 41.0 秒）。

按任务（人工复核）：

| 任务 | 类型 | Plan-and-Execute | ReAct 基线 |
|---|---|---|---|
| 1 | 两篇对比 | 2/5 | 5/5 |
| 2 | 单篇深入 | 3/4 | 3/4 |
| 3 | 按主题 | 3/3 | 2/3 |
| 4 | 三篇对比 | 3/4 | 4/4 |
| 5 | 库里没有的论文 | 3/4 | 3/4 |
| 6 | 单篇·实验评估 | 3/4 | 3/4 |

原始报告、每条判断和复核说明都在 `eval/` 里：`results.md`（模型评分）、`人工复核.md`、`<任务>_plan.md` / `<任务>_react.md`（12 份报告原文）。

### 分析

- **按主题的任务更好（任务 3）**：题目没指定论文。基线查一轮就写报告，漏了一篇，还写进了一篇无关的；实验组第一步先找出三篇，再每篇查一步。需要先找出对象、再逐个查清的任务，全局计划能防止「查到一点就收工」。
- **单篇任务没区别（任务 2、6）**：两组漏的是同一个要点，实验组更贵。
- **计划拆偏时更差（任务 1）**：planner 加了两步题目没问的「实验效果」，每篇的做法只有一步，细节没查到。replanner 第二步后想收工（判断是对的），被「不许清空计划」拦下，又多做两步。基线能看到前面查到的全部内容，专门去补查了细节。
- **单步的局部结果误导结论（任务 4）**：「ReAct 需不需要训练」这一步只检索到讲微调实验的几页，报告写成「三者都需要微调」。executor 只看当前一步，没有别的步骤能纠正；基线在这篇上连查了近 10 轮，写对了。

**结论**：Plan-and-Execute 的质量上限由计划拆得好不好决定。在这个规模的任务上（一份报告、3–6 个方面），一个 ReAct 循环的上下文装得下，「每步上下文短」的优势没有体现出来。它的价值主要在可控性：计划能先给人审批、进度看得见、关键操作能插程序检查和人工确认。这些覆盖率量不出来，但也不能拿来掩盖覆盖率更低这件事。

我没有改提示词在这 6 个任务上重跑。拿评测任务的结果去改 planner，再用同样的任务评，等于看了考题再改答案。

### 评测的局限

- 规模小：6 个任务，每组每个任务只跑一次，模型输出波动大，只能看出趋势
- 评分模型和被评的是同一个模型；人工复核减轻了这个问题，但要点也是我自己定的
- 出处有效率只能说明页码真的被检索到过，查不了内容对不对得上（复核时发现基线有一条出处张冠李戴，程序判了有效）
- 没统计 token 和模型调用次数，实验组还有 planner、replanner、writer 的额外调用，实际代价差距比工具调用次数显示的更大
- 报告长度没控制：两组都要求 1000 字以内，基线平均约 1340 字、实验组约 1090 字，写得长更容易覆盖要点

---

## 已知不足

1. 总体要点覆盖率低于 ReAct 基线：计划拆偏时后面补不回来，单步的局部结果可能误导结论
2. 程序只拦「一下子清空计划」，replanner 偶尔删掉不该删的单个步骤还是拦不住（回归用例里 4 次出现 1 次）
3. 出处检查只能查页码有没有被检索到过，查不了这一页和那句话对不对得上
4. 入库前被删掉的步骤，入库后没有补回来，报告里那部分写得比较单薄
5. executor 查库里没有的内容时容易把 4 轮用满，是最慢的一步
6. 存档用 InMemorySaver，程序关掉以后不能接着审批
7. 「原计划不空不许清空」也有代价：评测任务 1 里拦下了一次其实正确的收工，多做了两步

## 改进方向

- planner 只拆题目问到的方面，不自己加步骤；replanner 除了判断「够不够」，也检查某一步结果是不是太浅、要不要补查（这两条要用一批新任务验证）
- 出处核对加一步：把出处对应的原文片段和那句话一起交给模型判断
- 存档换成 SqliteSaver 之类的数据库，支持跨进程续跑
- 审批时允许用户增删步骤，用 `Command(resume=...)` 把改过的计划送回图里
- executor 查不到时提前结束，不把轮数用满
- 记录 token 和模型调用次数；评测扩大规模、每个任务多跑几次、换更强的模型评分

---

## 文件

| 文件 | 内容 |
|---|---|
| `config.py` | 模型、上限、工具名单 |
| `mcp_conn.py` | 启动并连接 paper-agent 的服务器、调用工具 |
| `prompts.py` | 所有提示词（四个节点 + 评测用的基线和评分） |
| `nodes.py` | State、各个节点、路由函数、出处检查，末尾搭图 |
| `main.py` | 命令行入口，循环处理 approve 和 confirm_add 两种 interrupt |
| `logger.py` | 运行日志 |
| `baseline.py` | 评测的 ReAct 基线 |
| `eval_tasks.py` / `eval_check.py` / `eval_run.py` / `eval_score.py` | 评测任务、要点核对、跑评测、评分出表 |
| `eval/` | 评测结果、12 份报告原文、人工复核 |
| `test_*.py` | 各节点的自检脚本 |
| `DEVLOG.md` | 每个阶段的开发记录（做了什么、遇到的问题、测试结果） |