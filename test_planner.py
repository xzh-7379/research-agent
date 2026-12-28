# 用 5 个不同类型的任务测 planner，自动检查步数、用词、一步查几篇
import asyncio                          # 启动异步程序
from langchain.mcp import MCPAdapter    # 连上服务器的客户端
import mcp_conn
from nodes import planner_node

TASKS = [
    "对比 Self-RAG 和 CRAG 怎么处理不可靠的检索结果",            # 两篇对比
    "ReAct 是怎么把推理和行动结合起来的，在哪些任务上做了实验",     # 单篇深入
    "论文库里哪些方法让模型通过自我反思来改进结果？各自是怎么做的",   # 没指定论文，按主题
    "比较 CoT、ToT 和 ReAct 在推理方式上的区别",                   # 三篇对比
    "MemGPT 和 Generative Agents 在长期记忆的设计上有什么不同",     # MemGPT 不在库里
]
BAD_WORDS = ["报告", "总结全文", "区别"]


async def main():
    async with MCPAdapter(mcp_conn.make_transport("backup_9papers")) as adapter:
        await mcp_conn.load_tools(adapter)
        papers = await mcp_conn.list_papers()
        names = [p["short"] for p in papers]

        for i, task in enumerate(TASKS):
            print(f"\n===== 任务 {i + 1}：{task}")
            result = await planner_node({"task": task})
            steps = result["plan"]

            problems = []
            if len(steps) < 3:
                problems.append(f"只有 {len(steps)} 步")
            for step in steps:
                for word in BAD_WORDS:
                    if word in step:
                        problems.append(f"出现「{word}」：{step}")
                found = [name for name in names if name in step]   # 这一步里出现了哪些简称
                found = [n for n in found if not any(n != m and n in m for m in found)]   # 新加：RAG 在 Self-RAG 里，去掉 RAG
                if len(found) >= 2:
                    problems.append(f"一步查了 {len(found)} 篇 {found}：{step}")

            if len(problems) > 0:
                print("  ⚠ " + "；".join(problems))
            else:
                print("  ✓ 没发现问题")


asyncio.run(main())