# 连接 paper-agent 的论文库 MCP 服务器，调用它的工具
import os                                              # 拼路径、把 ~ 换成家目录
import json                                            # 把工具返回的 JSON 文字变回列表
import asyncio                                         # 自检时启动异步程序
from fastmcp.client.transports import StdioTransport   # 启动服务器程序，和它通信
from langchain.mcp import MCPAdapter                   # 连上服务器的客户端
from logger import current   # 当前节点的工具记录，logger 里的 wrapper 会在节点开始时清空它

PAPER_AGENT_DIR = os.path.expanduser("~/Code/paper-agent")              # ~ 要换成 /Users/xzh，Python 不认识 ~
PAPER_PYTHON = os.path.join(PAPER_AGENT_DIR, ".venv", "bin", "python")  # paper-agent 环境里的 python
SERVER_FILE = os.path.join(PAPER_AGENT_DIR, "library_server.py")        # 服务器文件

TOOLS_BY_NAME = {}   # 工具名 → 工具，连上以后才装进来


# 怎么启动服务器。library_dir："." 是真正的论文库，"backup_9papers" 是评测库
def make_transport(library_dir):
    return StdioTransport(
        command=PAPER_PYTHON,      # 用 paper-agent 的 python：这边的环境没装 faiss、arxiv
        args=[SERVER_FILE],
        cwd=os.path.join(PAPER_AGENT_DIR, library_dir),   # 服务器在这个文件夹里找 papers.json 和 index
    )


# 连上以后调用一次：问服务器有哪些工具，装进 TOOLS_BY_NAME
async def load_tools(adapter):
    TOOLS_BY_NAME.clear()
    tools = await adapter.list_tools()
    for t in tools:
        TOOLS_BY_NAME[t.name] = t


# 按名字取出几个工具，交给模型 bind_tools 用
def get_tools(names):
    tools = []
    for name in names:
        tools.append(TOOLS_BY_NAME[name])
    return tools


# 把工具的结果转成字符串（和 paper-agent 一样）
def to_text(result):
    if isinstance(result, str):
        return result
    if isinstance(result, list):
        parts = []
        for block in result:
            if isinstance(block, dict) and "text" in block:
                parts.append(block["text"])
            else:
                parts.append(str(block))
        return "\n".join(parts)
    return str(result)


# 调用一个工具。不管成功还是出错，都返回字符串
async def call_tool(name, args):
    current["tools"].append({"name": name, "args": args})
    if name not in TOOLS_BY_NAME:
        return f"错误：没有 {name} 这个工具，可用的工具有：{'、'.join(TOOLS_BY_NAME)}"
    try:
        result = await TOOLS_BY_NAME[name].ainvoke(args)
    except Exception as e:
        return f"错误：工具执行出错，{e}"
    return to_text(result)


# 给程序用：取论文清单，返回列表；出错就抛异常
async def list_papers():
    text = await call_tool("list_papers", {})
    if text.startswith("错误："):
        raise RuntimeError(text)
    return json.loads(text)


# ---------- 自检 ----------
async def check():
    transport = make_transport("backup_9papers")
    async with MCPAdapter(transport) as adapter:
        await load_tools(adapter)

        print("1. 服务器的工具：")
        for name, t in TOOLS_BY_NAME.items():
            print(f"   {name}：{t.description[:40]}")

        papers = await list_papers()
        print(f"\n2. 论文库里有 {len(papers)} 篇：{[p['short'] for p in papers]}")

        text = await call_tool("search_papers", {"query": "retrieval augmented generation", "k": 2})
        print("\n3. 检索结果：")
        if text.startswith("错误："):
            print("  ", text)
        else:
            for c in json.loads(text):
                print(f"   [{c['paper']}, 第{c['page']}页] 距离 {c['score']:.3f}  {c['text'][:60]}")

        print("\n4. 调一个不存在的工具：")
        print("  ", await call_tool("no_such_tool", {}))


        print("\n5. 记下的工具调用：")          # ← 从这里开始是新加的
        for t in current["tools"]:
            print("  ", t)


if __name__ == "__main__":
    asyncio.run(check())