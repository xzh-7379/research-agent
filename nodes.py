from pydantic import BaseModel, Field   # BaseModel：定义结构化输出的格式；Field：给字段写说明，说明会发给模型
from typing import TypedDict, Annotated   # 定义 State 有哪些字段、各是什么类型
import operator                           # operator.add：past_steps 追加用，不覆盖
from langchain_core.messages import ToolMessage, HumanMessage   # 工具结果；到上限时追加的那句话

import mcp_conn                                          # 连论文库服务器、调工具
from config import llm, MAX_TOOL_ROUNDS, READ_TOOLS      # 模型、工具轮数上限、只读工具名单
from prompts import planner_prompt, executor_prompt      # 两个节点的提示词


class State(TypedDict):
    task: str                                  # 用户的研究问题
    plan: list[str]                            # 还没做的步骤，plan[0] 就是当前这一步
    past_steps: Annotated[list, operator.add]  # 做完的步骤：(步骤, 结果)，每次往后追加
    replan_count: int                          # 重新规划了几次
    pending_papers: list[str]                  # 等待确认入库的 arXiv 编号（阶段 6 用）
    report: str                                # 最终报告

class Plan(BaseModel):
    steps:list[str] = Field(description="调研计划：3 到 6 个步骤，按执行顺序排列。每一步是一句具体的检索任务，写清楚要查哪篇论文或哪个主题的什么内容。不要包括写报告、总结全文这类步骤。")

planner_llm = llm.with_structured_output(Plan)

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

async def executor_node(state):
    step = state["plan"][0]
    tools = mcp_conn.get_tools(READ_TOOLS)
    llm_tools = llm.bind_tools(tools)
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
                if call["name"] not in READ_TOOLS:
                    output =  f"错误：没有该工具，现有的工具有：{'、'.join(READ_TOOLS)}"
                else:
                    output = await mcp_conn.call_tool(call["name"],call["args"])
                print(f"[executor] 第 {i + 1} 轮  {call['name']} {call['args']} → {output[:100]}")   # 打印
                results.append(ToolMessage(content=output,tool_call_id=call["id"],name=call["name"]))
            messages.extend(results)
            continue
        else:
            answer = str(response.text).strip()
            print(f"[executor] 完成：{step}")   # 打印
            return {"past_steps":[(step,answer)],"plan":state["plan"][1:]}
    messages.append(HumanMessage(content="工具调用次数已经到上限，不要再调用工具，根据上面已经查到的内容直接回答这一步，查不到的部分如实说明。"))
    response = await llm_tools.ainvoke(messages)
    answer = str(response.text).strip()
    if answer == "":
        answer = "工具调用次数已经达到上限，仍未得到答案"
    print(f"[executor] 到上限，根据已查到的内容回答：{step}")   # 打印
    return {"past_steps":[(step,answer)],"plan":state["plan"][1:]}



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