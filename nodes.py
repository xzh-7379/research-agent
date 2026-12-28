from pydantic import BaseModel, Field   # BaseModel：定义结构化输出的格式；Field：给字段写说明，说明会发给模型
from config import llm
import mcp_conn                      # 连论文库服务器、调工具（list_papers 就在这里）
from prompts import planner_prompt   # planner 的提示词

class Plan(BaseModel):
    steps:list[str] = Field(description="调研计划：3 到 6 个步骤，按执行顺序排列。每一步是一句具体的检索任务，写清楚要查哪篇论文或哪个主题的什么内容。不要包括写报告、总结全文这类步骤。")

planner_llm = llm.with_structured_output(Plan)

async def get_paper_list_text():
    papers = await mcp_conn.list_papers()
    papers_text = []
    for paper in papers:
        papers_text.append(f"{paper['short']}：{paper['title']}")
    return "\n".join(papers_text)

async def planner_node(state):
    papers_text = await get_paper_list_text()
    chain = planner_prompt|planner_llm
    result = await chain.ainvoke({"papers":papers_text,"task":state["task"]})
    if len(result.steps) < 1:
        raise ValueError("planner 没有给出计划")
    if len(result.steps) > 6:
        print("只留前六个步骤")
        result.steps = result.steps[:6]
    for i, step in enumerate(result.steps):          # 新加：把计划一步一步打印出来
        print(f"[planner] {i + 1}. {step}")          # 新加：enumerate 的序号从 0 开始，所以 +1
    return {"plan":result.steps}


# ---------- 自检 ----------
import asyncio                          # 启动异步程序
from langchain.mcp import MCPAdapter    # 连上服务器的客户端

async def check():
    async with MCPAdapter(mcp_conn.make_transport("backup_9papers")) as adapter:
        await mcp_conn.load_tools(adapter)
        print(await get_paper_list_text())
        print()
        result = await planner_node({"task": "对比 Self-RAG 和 CRAG 怎么处理不可靠的检索结果"})
        print()
        print(result)

if __name__ == "__main__":
    asyncio.run(check())