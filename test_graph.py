# 跑整张图：用 astream 一个节点一个节点地看输出（审批自动选 y）
import asyncio                          # 启动异步程序
from langchain.mcp import MCPAdapter    # 连上服务器的客户端
from langgraph.types import Command     # 恢复图：自动把 y 送回 approve
import mcp_conn
from nodes import graph

TASKS = [
    "论文库里哪些方法让模型通过自我反思来改进结果？各自是怎么做的",
    "MemGPT 和 Generative Agents 在长期记忆的设计上有什么不同",
]


async def run_one(task):
    print(f"\n#################### 任务：{task}")
    inputs = {"task": task, "past_steps": [], "replan_count": 0}
    config = {"configurable": {"thread_id": task}}   # 每个任务用自己的 thread_id，存档不会混在一起
    report = ""

    # 第一次：跑到 approve 停住
    async for chunk in graph.astream(inputs, config, stream_mode="updates"):
        if "__interrupt__" in chunk:
            print("----- approve 暂停，自动选 y\n")
            continue
        for node, update in chunk.items():
            print(f"----- {node} 结束，更新了：{list(update.keys())}\n")

    # 第二次：自动回答 y，接着跑完
    async for chunk in graph.astream(Command(resume="y"), config, stream_mode="updates"):
        for node, update in chunk.items():
            print(f"----- {node} 结束，更新了：{list(update.keys())}\n")
            if node == "writer":
                report = update["report"]

    print("\n===== 占位报告：\n" + report)


async def main():
    async with MCPAdapter(mcp_conn.make_transport("backup_9papers")) as adapter:
        await mcp_conn.load_tools(adapter)
        for task in TASKS[1:]:
            await run_one(task)


asyncio.run(main())