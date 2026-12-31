# 不连图，单独测 replanner：past_steps 是手写的假结果，看它会不会根据结果调整计划
import asyncio                          # 启动异步程序
from langchain.mcp import MCPAdapter    # 连上服务器的客户端
import mcp_conn
from nodes import replanner_node

# arxiv 字段：none = 不应该安排 arXiv；first = 应该在第一步安排（没安排只提示，可能被程序拦下了）
# pending 字段：期望返回的 pending_papers，不写就是空列表
CASES = [
    {
        "name": "1. 第 1 步查出 planner 没想到的论文（Q15 那个例子）",
        "expect": "补上 ToT 的步骤，删掉 GenerativeAgents 那步，计划改了",
        "arxiv": "none",
        "state": {
            "task": "论文库里哪些方法让模型通过自我反思来改进结果？各自是怎么做的",
            "past_steps": [(
                "在论文库里查有哪些方法用到了自我反思",
                "论文库里用到自我反思来改进结果的有三种：Reflexion 让智能体失败后用语言写出反思，存起来供下一次尝试参考 [Reflexion, 第1页]；"
                "Self-RAG 让模型生成反思标记，判断检索到的段落和自己的输出好不好 [Self-RAG, 第1页]；"
                "ToT 让模型自己评估每个中间想法的好坏，再决定往哪个方向继续 [ToT, 第4页]。"
                "GenerativeAgents 里的 reflection 是把记忆归纳成更高层的想法，不是用来改进输出结果 [GenerativeAgents, 第6页]。",
            )],
            "plan": [
                "在 Reflexion 里查它怎么生成反思并用于下一次尝试",
                "在 Self-RAG 里查它怎么用反思标记判断输出质量",
                "在 GenerativeAgents 里查它的反思机制怎么改进结果",
            ],
            "replan_count": 0,
        },
    },
    {
        "name": "2. 原计划没问题",
        "expect": "计划不变（一字不改），replan_count 还是 0",
        "arxiv": "none",
        "state": {
            "task": "对比 Self-RAG 和 CRAG 怎么处理不可靠的检索结果",
            "past_steps": [(
                "在 Self-RAG 里查它怎么判断检索到的段落有没有用",
                "Self-RAG 对每个检索到的段落生成 ISREL 标记，判断段落和问题是否相关 [Self-RAG, 第4页]。",
            )],
            "plan": [
                "在 Self-RAG 里查判断为没用之后怎么处理",
                "在 CRAG 里查它怎么评估检索结果的可靠性",
                "在 CRAG 里查判断为不可靠之后怎么处理",
            ],
            "replan_count": 0,
        },
    },
    {
        "name": "3. 查不到的论文（MemGPT 不在库里）",
        "expect": "第一步是去 arXiv 搜索 MemGPT 的论文（步骤里有 arXiv），后面保留 GenerativeAgents 的两步，计划改了",
        "arxiv": "first",
        "state": {
            "task": "MemGPT 和 Generative Agents 在长期记忆的设计上有什么不同",
            "past_steps": [(
                "在论文库里查 MemGPT 的长期记忆设计",
                "论文库里没有找到 MemGPT 的相关内容，检索结果都来自其他论文。",
            )],
            "plan": [
                "在 GenerativeAgents 里查记忆流是怎么存储记忆的",
                "在 GenerativeAgents 里查它是怎么检索记忆的",
            ],
            "replan_count": 0,
        },
    },
    {
        "name": "4. 资料已经够了、计划也做完了",
        "expect": "finish，返回的 plan 为空",
        "arxiv": "none",
        "state": {
            "task": "ReAct 是怎么把推理和行动结合起来的",
            "past_steps": [
                ("在 ReAct 里查它怎么交替生成推理和行动",
                 "ReAct 让模型交替输出 Thought 和 Action，Thought 用来规划和调整，Action 去调用外部工具 [ReAct, 第2页]。"),
                ("在 ReAct 里查推理对行动有什么帮助",
                 "推理帮助模型跟踪进度、处理异常、根据观察结果调整计划 [ReAct, 第3页]。"),
                ("在 ReAct 里查它在哪些任务上做了实验",
                 "实验包括 HotpotQA、FEVER、ALFWorld 和 WebShop [ReAct, 第5页]。"),
            ],
            "plan": [],
            "replan_count": 0,
        },
    },
]



case5_state = dict(CASES[0]["state"])   # 复制用例 1 的 state
case5_state["replan_count"] = 3         # 改计划次数已经到上限
CASES.append({
    "name": "5. 和用例 1 一样，但改计划次数已经到上限",
    "expect": "打印「已到改计划上限」，计划不变（还是原来的 3 步，GenerativeAgents 那步也保留），replan_count 还是 3",
    "arxiv": "none",
    "state": case5_state,
})

CASES.append({
    "name": "6. 真实运行复现：查不到 MemGPT 后不能直接收工",
    "expect": "continue：第一步去 arXiv 搜索 MemGPT，保留 GenerativeAgents 长期记忆设计那步（实验表现那步删掉也行），MemGPT 局限那步可以删；"
              "如果模型选了 finish，应看到「不能直接收工」的打印，plan 还是原来的 3 步",
    "arxiv": "first",
    "state": {
        "task": "MemGPT 和 Generative Agents 在长期记忆的设计上有什么不同",
        "past_steps": [(
            "在论文库里查 MemGPT 的长期记忆设计",
            "论文库中目前没有收录 MemGPT 相关的论文，因此无法直接从论文库中获取 MemGPT 的长期记忆设计详情。"
            "不过，根据已查到的其他资料，如 Generative Agents 采用的是包含记忆流（memory stream）、检索模型（结合相关性、新近性和重要性）、"
            "以及反思（reflection）与规划（planning）机制的架构 [Generative Agents, 第2页] [Generative Agents, 第8页]；"
            "而 Reflexion 则使用了类似于人类记忆的短期轨迹历史与长期自我反思（self-reflection）相结合的记忆机制 [Reflexion, 第5页]。"
            "论文库里没有找到关于 MemGPT 长期记忆设计的具体内容。",
        )],
        "plan": [
            "在 GenerativeAgents 里查它的长期记忆设计",
            "在论文库里查 MemGPT 长期记忆机制的局限或挑战",
            "在 GenerativeAgents 里查它的记忆机制的实验表现",
        ],
        "replan_count": 0,
    },
})

CASES.append({
    "name": "7. 真实运行复现：检索机制只被一句提到，不能删掉专门查它的步骤",
    "expect": "continue：保留查检索的那一步，可以在第一步补上 arXiv 搜索 MemGPT；"
              "如果模型选了 finish，应看到「不能直接收工」的打印，plan 还是查检索那 1 步",
    "arxiv": "first",
    "state": {
        "task": "MemGPT 和 Generative Agents 在长期记忆的设计上有什么不同",
        "past_steps": [
            ("在论文库里查 MemGPT 的长期记忆设计",
             "在当前的论文库中没有找到关于 MemGPT 长期记忆设计的详细资料（论文库中收录的是 Generative Agents 和其他模型，未收录 MemGPT 论文）。"
             "因此，无法根据工具返回的内容描述 MemGPT 的长期记忆设计。"),
            ("在 Generative Agents 里查它长期记忆的设计方案",
             "Generative Agents 采用了一个核心的长期记忆模块——记忆流（memory stream），它以自然语言的形式记录代理所有经历的综合列表 [Generative Agents, 第2页]。"
             "为了从记忆流中筛选和检索出与当前情境最相关的记忆，该架构结合了三个主要维度：即时性（recency）、重要性（importance）和相关性（relevance） [Generative Agents, 第2页]。"
             "此外，记忆记录会被递归地综合成更高层级的反思（reflections），从而指导代理的行为并维持长期的连贯性 [Generative Agents, 第8页]。"),
        ],
        "plan": [
            "在 GenerativeAgents 里查它是怎么从记忆流里检索记忆的",
        ],
        "replan_count": 0,
    },
})

CASES.append({
    "name": "8. arXiv 已经搜过、没搜到相关论文",
    "expect": "不再安排 arXiv 搜索；保留查检索的那一步",
    "arxiv": "none",
    "state": {
        "task": "MemGPT 和 Generative Agents 在长期记忆的设计上有什么不同",
        "past_steps": [
            ("在论文库里查 MemGPT 的长期记忆设计",
             "论文库里没有找到 MemGPT 的相关内容，检索结果都来自其他论文。"),
            ("在 arXiv 搜索 MemGPT 的论文，关键词：MemGPT",
             "arXiv 的搜索结果里没有和 MemGPT 相关的论文，搜到的几篇讲的都是其他主题。"),
            ("在 GenerativeAgents 里查记忆流是怎么存储记忆的",
             "记忆流是一个记忆对象的列表，每个对象包含自然语言描述、创建时间戳和最近访问时间戳 [GenerativeAgents, 第8页]。"),
        ],
        "plan": [
            "在 GenerativeAgents 里查它是怎么检索记忆的",
        ],
        "replan_count": 0,
    },
})

# 用例 9、10 共用的 arXiv 搜索那一步（和 nodes.py 自检里真实跑出来的格式一样）
ARXIV_STEP = (
    "在 arXiv 搜索 MemGPT 的论文，关键词：MemGPT long-term memory",
    "在 arXiv 中搜索到以下论文：\n"
    "- arXiv: 2310.08560，标题：MemGPT: Towards LLMs as Operating Systems，年份：2023，论文库里尚未收录。\n"
    "- arXiv: 2501.13956，标题：Zep: A Temporal Knowledge Graph Architecture for Agent Memory，年份：2025，论文库里尚未收录。\n"
    "其中第一篇就是 MemGPT 的原始论文，和本步骤直接相关；第二篇是另一个记忆系统，只是在摘要里提到了 MemGPT。",
)
ARXIV_RESULTS = [
    ("2310.08560", "MemGPT: Towards LLMs as Operating Systems", False),
    ("2501.13956", "Zep: A Temporal Knowledge Graph Architecture for Agent Memory", False),
]

CASES.append({
    "name": "9. arXiv 搜到了 MemGPT 的原始论文",
    "expect": "add_papers，只提 2310.08560（Zep 只是沾边，不提）；steps 第一步按主题在论文库里查 MemGPT（不写简称、不提 arXiv），保留查检索的那一步",
    "arxiv": "none",
    "pending": ["2310.08560"],
    "state": {
        "task": "MemGPT 和 Generative Agents 在长期记忆的设计上有什么不同",
        "past_steps": [
            ("在论文库里查 MemGPT 的长期记忆设计",
             "论文库里没有找到 MemGPT 的相关内容，检索结果都来自其他论文。"),
            ARXIV_STEP,
        ],
        "plan": [
            "在 GenerativeAgents 里查它是怎么检索记忆的",
        ],
        "replan_count": 1,
        "arxiv_results": ARXIV_RESULTS,
    },
})

CASES.append({
    "name": "10. 和用例 9 一样，但用户已经拒绝过入库",
    "expect": "不再提入库（选 continue，保留查检索那步）；如果模型还是提了，应看到「已经处理过」的打印，pending 为空",
    "arxiv": "none",
    "state": {
        "task": "MemGPT 和 Generative Agents 在长期记忆的设计上有什么不同",
        "past_steps": [
            ("在论文库里查 MemGPT 的长期记忆设计",
             "论文库里没有找到 MemGPT 的相关内容，检索结果都来自其他论文。"),
            ARXIV_STEP,
            ("入库 arXiv 论文：2310.08560", "用户选择不入库"),
        ],
        "plan": [
            "在 GenerativeAgents 里查它是怎么检索记忆的",
        ],
        "replan_count": 1,
        "arxiv_results": ARXIV_RESULTS,
    },
})

async def main():
    async with MCPAdapter(mcp_conn.make_transport("backup_9papers")) as adapter:
        await mcp_conn.load_tools(adapter)
        for case in CASES:
            print(f"\n===== {case['name']}")
            print(f"期望：{case['expect']}")
            print("原来的剩余计划：")
            for i, s in enumerate(case["state"]["plan"], start=1):
                print(f"  {i}. {s}")
            if len(case["state"]["plan"]) == 0:
                print("  （空）")
            result = await replanner_node(case["state"])
            print(f"→ 返回：plan 共 {len(result['plan'])} 步，replan_count = {result['replan_count']}，pending = {result['pending_papers']}")
            # 原计划不空却返回空计划，说明程序检查没拦住
            if len(case["state"]["plan"]) > 0 and len(result["plan"]) == 0:
                print("  ⚠ 原计划还有步骤，返回的 plan 却是空的")

            # 检查 arXiv 步骤的位置和个数
            arxiv_pos = []                       # 哪几步提到了 arXiv（从 0 开始数）
            for i, s in enumerate(result["plan"]):
                if "arxiv" in s.lower():
                    arxiv_pos.append(i)
            if len(arxiv_pos) > 1:
                print(f"  ⚠ 安排了 {len(arxiv_pos)} 步 arXiv，最多一步")
            if len(arxiv_pos) > 0 and arxiv_pos[0] != 0:
                print("  ⚠ arXiv 那一步不在第一步")
            if case["arxiv"] == "none" and len(arxiv_pos) > 0:
                print("  ⚠ 这个用例不应该安排 arXiv")
            if case["arxiv"] == "first" and len(arxiv_pos) == 0:
                print("  · 这次没有安排 arXiv（如果是被程序拦下的，属于正常）")

            # 新加：检查 pending
            want_pending = case.get("pending", [])
            if result["pending_papers"] != want_pending:
                print(f"  ⚠ pending 应该是 {want_pending}")


asyncio.run(main())