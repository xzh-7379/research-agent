# 不连图，单独测 writer：past_steps 用阶段 4 两次真实运行的结果
import asyncio                          # 启动异步程序
from langchain.mcp import MCPAdapter    # 连上服务器的客户端
import mcp_conn
from nodes import writer_node

TASK = "MemGPT 和 Generative Agents 在长期记忆的设计上有什么不同"

CASES = [
    {
        "name": "1. main.py 那次：MemGPT 查不到，[Reflexion, 第5页] 被拿来标注库里没有",
        "expect": "出处检查全部有效；资料不足一节没有出处",
        "state": {
            "task": TASK,
            "past_steps": [
                ("在论文库里查 MemGPT 的长期记忆架构与核心设计",
                 "论文库里没有 MemGPT 这一篇论文，因此无法获取其长期记忆架构与核心设计的相关内容 [Reflexion, 第5页]。"
                 "当前论文库中仅包含 ReAct、Reflexion、Toolformer、CoT、ToT、RAG、Self-RAG、CRAG 和 GenerativeAgents 等论文 [Reflexion, 第5页]。"
                 "如需查询 MemGPT，请先将其相关论文加入论文库。"),
                ("在 GenerativeAgents 里查它的记忆流设计与存储机制",
                 "Generative Agents 的核心是记忆流（memory stream），这是一个维护代理经历全面记录的数据库 [GenerativeAgents, 第8页]。"
                 "记忆流是一个记忆对象的列表，其中每个对象包含一个自然语言描述、创建时间戳以及最近访问时间戳 [GenerativeAgents, 第8页]。"
                 "记忆流最基础的元素是观察（observation），即代理直接感知到的事件 [GenerativeAgents, 第8页]。"
                 "此外，记忆流中的记录会被递归地综合成更高层次的反思，从而指导代理的行为 [GenerativeAgents, 第8页]。"),
                ("在 GenerativeAgents 里查它的记忆检索与反思机制",
                 "Generative Agents 的记忆检索通过综合三个分数来计算总评分：近期性（recency）、重要性（importance）和相关性（relevance） [GenerativeAgents, 第9页]。"
                 "近期性通过指数衰减函数对最近访问的记忆赋予更高权重 [GenerativeAgents, 第9页]，"
                 "重要性通过提示大语言模型为记忆对象打分来区分日常琐事与核心记忆 [GenerativeAgents, 第9页]，"
                 "相关性则通过计算查询与候选记忆的嵌入向量余弦相似度来确定 [GenerativeAgents, 第9页]。"
                 "在反思机制方面，代理会定期检查最近的记忆，找出最重要的几个高层问题 [GenerativeAgents, 第10页]，"
                 "再以这些问题为查询收集相关记忆，让大语言模型提取高层洞察，作为新的反思存回记忆流 [GenerativeAgents, 第10页]。"),
            ],
            "sources": [("Reflexion", 5), ("GenerativeAgents", 8), ("GenerativeAgents", 9),
                        ("GenerativeAgents", 9), ("GenerativeAgents", 10)],
        },
    },
    {
        "name": "2. test_graph 那次：出处简称带空格 [Generative Agents, 第2页]",
        "expect": "简称改成 GenerativeAgents；sources 里故意没给第 2 页，出处检查应该列出 [GenerativeAgents, 第2页] 无效",
        "state": {
            "task": TASK,
            "past_steps": [
                ("在论文库里查 MemGPT 的长期记忆设计",
                 "在当前的论文库中没有找到关于 MemGPT 长期记忆设计的详细资料（论文库中收录的是 Generative Agents 和其他模型，未收录 MemGPT 论文）。"
                 "因此，无法根据工具返回的内容描述 MemGPT 的长期记忆设计。"),
                ("在 Generative Agents 里查它长期记忆的设计方案",
                 "Generative Agents 采用了一个核心的长期记忆模块——记忆流（memory stream），它以自然语言的形式记录代理所有经历的综合列表 [Generative Agents, 第2页]。"
                 "为了从记忆流中筛选和检索出与当前情境最相关的记忆，该架构结合了三个主要维度：即时性（recency）、重要性（importance）和相关性（relevance） [Generative Agents, 第2页]。"
                 "此外，记忆记录会被递归地综合成更高层级的反思（reflections），从而指导代理的行为并维持长期的连贯性 [Generative Agents, 第8页]。"),
            ],
            "sources": [("GenerativeAgents", 8)],   # 故意少给第 2 页
        },
    },
]


async def main():
    async with MCPAdapter(mcp_conn.make_transport("backup_9papers")) as adapter:
        await mcp_conn.load_tools(adapter)
        for case in CASES:
            print(f"\n===== {case['name']}")
            print(f"期望：{case['expect']}")
            result = await writer_node(case["state"])
            report = result["report"]
            print(report)

            problems = []
            if "## 背景" not in report:
                problems.append("没有「背景」一节")
            if "## 资料不足" not in report:
                problems.append("没有「资料不足」一节（MemGPT 查不到，应该有）")
            if "[Generative Agents," in report:
                problems.append("出处简称带空格")
            if "页, 第" in report or "页，第" in report:
                problems.append("一个方括号里写了几页")
            if "[Reflexion" in report:
                problems.append("出现了 Reflexion 的出处（这两步里它只是被拿来标注库里没有 MemGPT）")
            if report.count("## 参考") > 1:
                problems.append("模型自己也写了参考文献列表（程序加的只有一个「## 参考出处」）")
            if "## 参考出处" not in report or "## 出处检查" not in report:
                problems.append("程序没有加上「参考出处」或「出处检查」")

            if problems:
                print("\n  ⚠ " + "；".join(problems))
            else:
                print("\n  ✓ 没发现问题")


asyncio.run(main())