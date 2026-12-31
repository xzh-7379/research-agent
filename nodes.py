from pydantic import BaseModel, Field   # BaseModel：定义结构化输出的格式；Field：给字段写说明，说明会发给模型
from typing import TypedDict, Annotated, Literal   # Literal：限定 action 只能是几个固定的字符串
import operator                           # operator.add：past_steps 追加用，不覆盖
from langchain_core.messages import ToolMessage, HumanMessage   # 工具结果；到上限时追加的那句话
from langgraph.graph import StateGraph, START, END   # 建图；START / END 是图的起点和终点
import json                             # 把 search_papers 返回的 JSON 文字变回列表

import mcp_conn                                          # 连论文库服务器、调工具
from config import llm, MAX_TOOL_ROUNDS, READ_TOOLS, LOCAL_TOOLS, MAX_REPLANS, MAX_TOTAL_STEPS   # 模型、工具名单和各种上限
from prompts import planner_prompt, executor_prompt, replanner_prompt, writer_prompt   # 四个节点的提示词
from langgraph.types import interrupt   # 暂停图，把东西交给用户，恢复时返回用户的回答
from langgraph.checkpoint.memory import InMemorySaver   # 把图的状态存在内存里，interrupt 暂停后恢复时从这里接着跑
from logger import logged   # 把节点包一层：前后计时，跑完写一行日志



class State(TypedDict):
    task: str                                  # 用户的研究问题
    plan: list[str]                            # 还没做的步骤，plan[0] 就是当前这一步
    past_steps: Annotated[list, operator.add]  # 做完的步骤：(步骤, 结果)，每次往后追加
    replan_count: int                          # 重新规划了几次
    pending_papers: list[str]                  # 等待确认入库的 arXiv 编号（阶段 6 用）
    report: str                                # 最终报告
    sources: Annotated[list, operator.add]     # search_papers 返回过的 (论文简称, 页码)，出处检查用

class Plan(BaseModel):
    steps:list[str] = Field(description="调研计划：3 到 6 个步骤，按执行顺序排列。每一步是一句具体的检索任务，写清楚要查哪篇论文或哪个主题的什么内容。不要包括写报告、总结全文这类步骤。")

planner_llm = llm.with_structured_output(Plan)

class Replan(BaseModel):
    reason:str = Field(description="用中文、一两句话说明为什么这样决定：已完成的步骤查到了什么、对照总任务还缺什么。")
    action:Literal["continue","finish"] = Field(description="下一步怎么走。continue：资料还不够回答总任务，按 steps 继续检索；finish：已完成的步骤已经足够回答总任务，可以去写报告。")
    steps:list[str] = Field(description="action 为 continue 时，接下来还要做的检索步骤，不包括已经做完的，按执行顺序排列，最多 6 步。可以保留原来剩下的步骤，也可以删掉不需要的、改写或补充新的。每一步是一句具体的检索任务，写清楚查哪篇论文的什么内容。action 为 finish 时返回空列表。")

replanner_llm = llm.with_structured_output(Replan)

async def get_paper_list_text():
    papers = await mcp_conn.list_papers()
    papers_text = []
    for paper in papers:
        papers_text.append(f"{paper['short']}：{paper['title']}")
    return "\n".join(papers_text)

def format_past(past_steps):
    if len(past_steps) < 1:
        return "还没有已完成的步骤"
    past = []
    for i in range(len(past_steps)):
        past.append(f"第 {i+1} 步：{past_steps[i][0]}\n结果：{past_steps[i][1]}")
    return "\n\n".join(past)

def format_plan(plan):
    if len(plan) < 1:
        return "没有剩下的步骤"
    else:
        text = []
        for i,p in enumerate(plan,start=1):
            text.append(f"{i}. {p}")
        return "\n".join(text)

def check_citations(report, sources):
    seen = set()
    for paper,page in sources:
        paper = paper.replace(" ","")
        seen.add((paper,page))
    start = 0
    valid = []
    invalid = []
    while True:
        left = report.find("[",start)  # 若找不到find会返回-1
        if left == -1:
            break
        right = report.find("]",left)
        if right == -1:
            break
        text = report[left+1:right]
        start = right + 1
        if "页" not in text:
            continue
        text = text.replace("，", ",")
        parts = text.split(",")
        paper = parts[0].strip().replace(" ","")
        pages = parts[1:]
        for page in pages:
            number_str = page.replace("第", "").replace("页", "").replace(" ", "")
            if number_str.isdigit():
                number = int(number_str)
                if (paper,number) in seen:
                    valid.append((paper,number))
                else:
                    invalid.append((paper,number))
            else:
                invalid.append((paper,number_str))
    return valid,invalid


async def planner_node(state):
    papers_text = await get_paper_list_text()
    chain = planner_prompt|planner_llm
    result = await chain.ainvoke({"papers":papers_text,"task":state["task"]})
    if len(result.steps) < 1:
        raise ValueError("planner 没有给出计划")
    if len(result.steps) > 6:
        print("只留前六个步骤")
        result.steps = result.steps[:6]
    for i, step in enumerate(result.steps):          # 把计划一步一步打印出来
        print(f"[planner] {i + 1}. {step}")          # enumerate 的序号从 0 开始，所以 +1
    return {"plan":result.steps}


def approve_node(state):
    plan = state["plan"]
    plan_text = format_plan(plan)
    answer = interrupt(f"这是将要执行的计划：\n{plan_text}\n确认执行请输入 y ")
    if answer.strip().lower() == "y":
        return {"plan":plan}
    else:
        print("[approve] 用户取消，计划已终止")
        return {"plan":[]}


async def executor_node(state):
    step = state["plan"][0]
    if "arxiv" in step.lower():      # 步骤明确要求去 arXiv 搜，才把 search_arxiv 交给模型
        names = READ_TOOLS
    else:
        names = LOCAL_TOOLS
    tools = mcp_conn.get_tools(names)
    llm_tools = llm.bind_tools(tools)
    sources = []
    messages = executor_prompt.format_messages(  # format_messages已经是列表
        task=state["task"],
        past=format_past(state.get("past_steps",[])),
        step=step,
    )
    for i in range(MAX_TOOL_ROUNDS):
        response = await llm_tools.ainvoke(messages)
        messages.append(response)
        if response.tool_calls:
            results = []
            for call in response.tool_calls:
                if call["name"] not in names:      # 和交给模型的是同一份名单
                    output =  f"错误：没有该工具，现有的工具有：{'、'.join(names)}"
                else:
                    output = await mcp_conn.call_tool(call["name"],call["args"])
                if call["name"] == "search_papers":
                    if not output.startswith("错误："):
                        chunks = json.loads(output)
                        for chunk in chunks:
                            sources.append((chunk["paper"],chunk["page"]))
                print(f"[executor] 第 {i + 1} 轮  {call['name']} {call['args']} → {output[:100]}")   # 打印
                results.append(ToolMessage(content=output,tool_call_id=call["id"],name=call["name"]))
            messages.extend(results)
            continue
        else:
            answer = str(response.text).strip()
            print(f"[executor] 完成：{step}")   # 打印
            return {"past_steps":[(step,answer)],"plan":state["plan"][1:],"sources":sources}
    messages.append(HumanMessage(content="工具调用次数已经到上限，不要再调用工具，根据上面已经查到的内容直接回答这一步，查不到的部分如实说明。"))
    response = await llm_tools.ainvoke(messages)
    answer = str(response.text).strip()
    if answer == "":
        answer = "工具调用次数已经达到上限，仍未得到答案"
    print(f"[executor] 到上限，根据已查到的内容回答：{step}")   # 打印
    return {"past_steps":[(step,answer)],"plan":state["plan"][1:],"sources":sources}


async def replanner_node(state):
    papers_text = await get_paper_list_text()
    count = state.get("replan_count", 0)
    task = state["task"]
    plan = state.get("plan",[])
    plan_text = format_plan(plan)
    past_steps = format_past(state.get("past_steps",[]))
    chain = replanner_prompt|replanner_llm
    result = await chain.ainvoke({"papers":papers_text,"task":task,"past":past_steps,"plan":plan_text})
    steps = result.steps
    print(f"[replanner] {result.action}：{result.reason}")

    if result.action == "finish":
        steps = []
    if plan and not steps:
        steps = plan
        print("[replanner] 剩下的计划还有步骤，不能直接收工，按原计划继续")
    if result.action == "continue":
        if steps == []:
            print("[replanner] 选了 continue 但没给步骤，当作 finish")
        if count >= MAX_REPLANS:
            if steps != plan:
                steps = plan
                print(f"[replanner] 已到改计划上限（{MAX_REPLANS} 次），不再改计划，按原计划继续")
        if len(steps) > 6:
            print("[replanner] 超过 6 步，只留前 6 步")
            steps = steps[:6]

    if steps != plan:
        count += 1
        print(f"[replanner] 计划改了（第 {count} 次），新的剩余计划：")
    else:
        print("[replanner] 计划不变")
    for i, step in enumerate(steps, start=1):   # 打印新的剩余计划
        print(f"[replanner]   {i}. {step}")
    return {"plan":steps,"replan_count":count}


def route_after_replan(state):
    if not state["plan"]:
        return "writer"
    if len(state["past_steps"]) >= MAX_TOTAL_STEPS:
        print("[路由] 已做满 MAX_TOTAL_STEPS 步，去写报告")
        return "writer"
    return "executor"


def route_after_approve(state):
    if not state["plan"]:
        return END
    else:
        return "executor"


# 根据已完成步骤的结果写报告，末尾附上参考出处和出处检查
async def writer_node(state):
    papers_text = await get_paper_list_text()
    past_steps = format_past(state["past_steps"])
    chain = writer_prompt | llm
    response = await chain.ainvoke({"papers":papers_text,"task":state["task"],"past":past_steps})
    report = str(response.text).strip()
    if report == "":
        report = f"# {state['task']}\n\n" + format_past(state["past_steps"])
        print("[writer] 模型没写出报告，改用各步结果拼接")
    else:
        print(f"[writer] 报告完成，共 {len(report)} 字")

    # 出处检查：报告里的出处和 search_papers 真正返回过的比对
    valid, invalid = check_citations(report, state.get("sources", []))
    total = len(valid) + len(invalid)

    # 参考出处：有效的去重（set）、排序（sorted 先按简称、再按页码排）
    refs = sorted(set(valid))
    ref_lines = []
    for paper,page in refs:
        ref_lines.append(f"- [{paper}, 第{page}页]")
    if ref_lines:
        ref_text = "\n".join(ref_lines)
    else:
        ref_text = "（没有有效的出处）"

    # 出处检查结果：无效的页码可能是文字（如 4-5），不能排序，按原顺序列
    bad_lines = []
    for paper,page in invalid:
        bad_lines.append(f"- [{paper}, 第{page}页]")
    check_text = f"有效 {len(valid)} / 共 {total} 条"
    if bad_lines:
        check_text = check_text + "\n\n无效的出处：\n" + "\n".join(bad_lines)

    report = report + "\n\n## 参考出处\n" + ref_text + "\n\n## 出处检查\n" + check_text   # 一次接到报告后面
    print(f"[writer] 出处检查：{len(valid)}/{total} 条有效")
    return {"report":report}


# noinspection PyTypeChecker
builder = StateGraph(State)
builder.add_node("planner",logged("planner",planner_node))
builder.add_node("approve",logged("approve",approve_node))
builder.add_node("replanner",logged("replanner",replanner_node))
builder.add_node("writer",logged("writer",writer_node))
builder.add_node("executor",logged("executor",executor_node))
builder.add_edge(START,"planner")
builder.add_edge("planner","approve")
builder.add_conditional_edges("approve",route_after_approve,["executor",END])
builder.add_edge("executor","replanner")
builder.add_conditional_edges("replanner",route_after_replan,["executor", "writer"])
builder.add_edge("writer",END)
graph = builder.compile(checkpointer=InMemorySaver())


# ---------- 自检 ----------
import asyncio                          # 启动异步程序
from langchain.mcp import MCPAdapter    # 连上服务器的客户端

async def check():
    async with MCPAdapter(mcp_conn.make_transport("backup_9papers")) as adapter:
        await mcp_conn.load_tools(adapter)

        print("===== 正常的一步")
        state = {
            "task": "对比 Self-RAG 和 CRAG 怎么处理不可靠的检索结果",
            "plan": ["在 Self-RAG 里查它是怎么判断检索到的段落不可靠的",
                     "在 CRAG 里查它是怎么评估检索结果的可靠性的"],
            "past_steps": [],
        }
        result = await executor_node(state)
        print("\n结果：", result)

        print("\n===== 简称写错的一步（应该能自己改成 GenerativeAgents）")
        state2 = {
            "task": "MemGPT 和 Generative Agents 在长期记忆的设计上有什么不同",
            "plan": ["在 Generative Agents 里查它的记忆流是怎么存储记忆的"],
            "past_steps": [],
        }
        result2 = await executor_node(state2)
        print("\n结果：", result2)

if __name__ == "__main__":
    asyncio.run(check())