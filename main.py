# 命令行入口：输入研究问题 → 审批计划 → 执行 → 打印报告
import asyncio                          # 启动异步程序
from langchain.mcp import MCPAdapter    # 连上服务器的客户端
from langgraph.types import Command     # 恢复图时用，把用户的回答送回 interrupt
import mcp_conn                         # 连论文库服务器、装工具
from nodes import graph                 # nodes.py 末尾搭好的图


async def main():
    async with MCPAdapter(mcp_conn.make_transport("backup_9papers")) as adapter:
        await mcp_conn.load_tools(adapter)

        task = input("请输入研究问题：")
        inputs = {"task": task, "past_steps": [], "replan_count": 0}
        config = {"configurable": {"thread_id": "1"}}   # 暂停前和恢复时要用同一个 thread_id

        # 第一次运行：planner 拟计划，到 approve 停住
        async for chunk in graph.astream(inputs, config, stream_mode="updates"):
            if "__interrupt__" in chunk:                     # 图在 approve 停住了
                text = chunk["__interrupt__"][0].value       # interrupt 交出来的计划
                print("\n" + text)
                continue
            for node, update in chunk.items():               # 普通的一块：{节点名: 返回的字典}
                print(f"----- {node} 结束，更新了：{list(update.keys())}\n")

        # 问用户，输错了就重新问
        answer = input("y/n：")
        while answer.strip().lower() not in ["y", "n"]:
            answer = input("请输入 y 或 n：")

        # 第二次运行：把回答送回去，approve 从头重跑，这次 interrupt 直接返回 answer
        report = ""
        async for chunk in graph.astream(Command(resume=answer), config, stream_mode="updates"):
            for node, update in chunk.items():
                print(f"----- {node} 结束，更新了：{list(update.keys())}\n")
                if node == "writer":
                    report = update["report"]

        if report:
            print("\n===== 报告：\n" + report)


asyncio.run(main())