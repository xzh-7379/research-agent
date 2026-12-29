# 连续执行一整份计划：planner 拟计划，executor 一步一步做到 plan 空
import asyncio                          # 启动异步程序
from langchain.mcp import MCPAdapter    # 连上服务器的客户端
import mcp_conn
from nodes import planner_node, executor_node

TASKS = [
    "对比 Self-RAG 和 CRAG 怎么处理不可靠的检索结果",
    "论文库里哪些方法让模型通过自我反思来改进结果？各自是怎么做的",
]


async def run_one(task):
    print(f"\n#################### 任务：{task}")
    state = {"task": task, "past_steps": []}

    result = await planner_node(state)
    state["plan"] = result["plan"]

    while len(state["plan"]) > 0:
        print(f"\n----- 第 {len(state['past_steps']) + 1} 步，还剩 {len(state['plan'])} 步")
        result = await executor_node(state)
        state["past_steps"] = state["past_steps"] + result["past_steps"]   # 手动模拟 operator.add：接到后面
        state["plan"] = result["plan"]                                      # 没有 reducer：直接覆盖

    print("\n===== 全部做完，每一步的结果：")
    for i, (step, answer) in enumerate(state["past_steps"]):
        count = answer.count("页]")     # 粗略数一下有几个出处
        print(f"\n第 {i + 1} 步：{step}\n（{count} 个出处）\n{answer}")


async def main():
    async with MCPAdapter(mcp_conn.make_transport("backup_9papers")) as adapter:
        await mcp_conn.load_tools(adapter)
        for task in TASKS:
            await run_one(task)


asyncio.run(main())