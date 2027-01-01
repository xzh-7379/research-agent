# 核对评测要点：每个要点在评测库里检索一次，打印最相关的两条片段，确认库里查得到（不调模型）
# 用法：python eval_check.py 查全部；python eval_check.py 2 4 只查这几个任务
import json                             # 把 search_papers 返回的 JSON 文字变回列表
import sys                              # 读命令行里的任务编号
import asyncio                          # 启动异步程序
from langchain.mcp import MCPAdapter    # 连上服务器的客户端
import mcp_conn
from eval_tasks import TASKS


async def main():
    async with MCPAdapter(mcp_conn.make_transport("backup_9papers")) as adapter:
        await mcp_conn.load_tools(adapter)
        ids = sys.argv[1:]
        for t in TASKS:
            if ids and t["id"] not in ids:
                continue
            print(f"\n===== 任务 {t['id']}（{t['type']}）：{t['task']}")
            for i, p in enumerate(t["points"], start=1):
                print(f"\n  要点 {i}：{p['text']}")
                if not p["query"]:
                    print("    （不用查）")
                    continue
                text = await mcp_conn.call_tool("search_papers", {"query": p["query"], "k": 2, "paper": p["paper"]})
                if text.startswith("错误："):
                    print("    " + text)
                    continue
                for c in json.loads(text):
                    snippet = c["text"].replace("\n", " ")[:200]
                    print(f"    [{c['paper']}, 第{c['page']}页] {snippet}")


asyncio.run(main())