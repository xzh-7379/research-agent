# 命令行入口：输入研究问题 → 审批计划 → 执行（中途可能确认入库）→ 打印并保存报告
import os                               # 建 reports 文件夹、拼路径
import asyncio                          # 启动异步程序
from datetime import datetime           # 用当前时间给这次运行编号
from langchain.mcp import MCPAdapter    # 连上服务器的客户端
from langgraph.types import Command     # 恢复图时用，把用户的回答送回 interrupt
import mcp_conn                         # 连论文库服务器、装工具
from nodes import graph                 # nodes.py 末尾搭好的图

LIBRARY = "demo_library"   # 连哪个论文库：演示入库用复制出来的库，不动评测库 backup_9papers


# 把报告存成 reports/<run_id>.md，返回文件路径
def save_report(report, run_id):
    os.makedirs("reports", exist_ok=True)                        # 文件夹不存在就建一个，已存在不报错
    path = os.path.join("reports", run_id + ".md")
    with open(path, "w", encoding="utf-8") as f:                 # 中文要写 utf-8
        f.write(report)
    return path


async def main():
    async with MCPAdapter(mcp_conn.make_transport(LIBRARY)) as adapter:
        await mcp_conn.load_tools(adapter)

        task = input("请输入研究问题：")
        run_id = datetime.now().strftime("%Y%m%d_%H%M%S")   # 这次运行的编号：thread_id、日志名、报告名都用它
        inputs = {"task": task, "past_steps": [], "replan_count": 0, "sources": [],
                  "pending_papers": [], "arxiv_results": []}
        config = {"configurable": {"thread_id": run_id}}    # 每次暂停、恢复都用同一个 thread_id

        report = ""
        command = inputs          # 第一轮从头跑，之后每轮带着用户的回答接着跑
        while True:
            interrupt_text = None
            async for chunk in graph.astream(command, config, stream_mode="updates"):
                if "__interrupt__" in chunk:                     # 图停住了（approve 或 confirm_add）
                    interrupt_text = chunk["__interrupt__"][0].value
                    continue
                for node, update in chunk.items():               # 普通的一块：{节点名: 返回的字典}
                    print(f"----- {node} 结束，更新了：{list(update.keys())}\n")
                    if node == "writer":
                        report = update["report"]

            if interrupt_text is None:                           # 这一轮没停住，说明图已经跑完
                break

            # 停住了：把节点交出来的文字给用户看，问 y/n，输错了重新问
            print("\n" + interrupt_text)
            answer = input("y/n：")
            while answer.strip().lower() not in ["y", "n"]:
                answer = input("请输入 y 或 n：")
            command = Command(resume=answer)                     # 下一轮带着回答接着跑

        if report:
            print("\n===== 报告：\n" + report)
            path = save_report(report, run_id)
            print(f"\n报告已保存：{path}")
        print(f"运行日志：logs/{run_id}.jsonl")


asyncio.run(main())