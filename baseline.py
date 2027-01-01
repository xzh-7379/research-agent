# ReAct 基线（对照组）：同样的模型、同样的只读工具，不拟计划、不重新规划，
# 整个任务交给一个工具循环，最后一条回答就是报告。写法照搬 executor_node 的工具循环
import json                                                    # 把 search_papers 返回的 JSON 文字变回列表
from langchain_core.messages import ToolMessage, HumanMessage  # 工具结果；到上限时追加的那句话
import mcp_conn                                                # 调论文库服务器的工具
from config import llm, READ_TOOLS                             # 模型；三个只读工具的名单
from prompts import baseline_prompt                            # 基线的提示词

# 实验组一次任务一般 4–6 步 × 每步最多 4 轮，基线放宽到差不多的总轮数
BASELINE_MAX_ROUNDS = 20


# state 里要有 task（研究问题）和 papers（论文清单文字，评测脚本先取好）
async def baseline_node(state):
    tools = mcp_conn.get_tools(READ_TOOLS)
    llm_tools = llm.bind_tools(tools)
    messages = baseline_prompt.format_messages(papers=state["papers"], task=state["task"])
    sources = []   # search_papers 返回过的 (简称, 页码)，和实验组一样用来检查出处

    for i in range(BASELINE_MAX_ROUNDS):
        response = await llm_tools.ainvoke(messages)
        messages.append(response)
        if not response.tool_calls:                  # 不调工具了，这次的回答就是报告
            report = str(response.text).strip()
            print(f"[baseline] 第 {i + 1} 轮写出报告，共 {len(report)} 字")
            return {"report": report, "sources": sources}

        results = []
        for call in response.tool_calls:
            if call["name"] not in READ_TOOLS:       # 白名单，和 executor 一样
                output = f"错误：没有该工具，现有的工具有：{'、'.join(READ_TOOLS)}"
            else:
                output = await mcp_conn.call_tool(call["name"], call["args"])
            if call["name"] == "search_papers" and not output.startswith("错误："):
                for chunk in json.loads(output):
                    sources.append((chunk["paper"], chunk["page"]))
            print(f"[baseline] 第 {i + 1} 轮  {call['name']} {call['args']} → {output[:80]}")
            results.append(ToolMessage(content=output, tool_call_id=call["id"], name=call["name"]))
        messages.extend(results)

    # 到上限：不许再调工具，根据已经查到的内容写报告
    messages.append(HumanMessage(content="工具调用次数已经到上限，不要再调用工具，根据上面已经查到的内容按要求写报告，查不到的部分如实说明。"))
    response = await llm_tools.ainvoke(messages)
    report = str(response.text).strip()
    print(f"[baseline] 到上限，根据已查到的内容写报告，共 {len(report)} 字")
    return {"report": report, "sources": sources}
