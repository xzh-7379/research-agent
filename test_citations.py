# 不调模型、不连服务器，单独测出处检查函数
from nodes import check_citations

# 假装这些是 search_papers 真正返回过的
SOURCES = [("Self-RAG", 4), ("Self-RAG", 22), ("Self-RAG", 28), ("GenerativeAgents", 8), ("CRAG", 4)]

# (名字, 报告片段, 应该有几条有效, 应该有几条无效)
CASES = [
    ("1. 正常的一条", "Self-RAG 用 ISREL 判断相关性 [Self-RAG, 第4页]。", 1, 0),
    ("2. 页码是编的", "Self-RAG 的实验结果 [Self-RAG, 第99页]。", 0, 1),
    ("3. 论文是编的", "MemGPT 用分层记忆 [MemGPT, 第3页]。", 0, 1),
    ("4. 一个括号里写了几页", "判断为不相关时生成标记 [Self-RAG, 第22页, 第28页]。", 2, 0),
    ("5. 简称带空格", "记忆流是一个数据库 [Generative Agents, 第8页]。", 1, 0),
    ("6. 中文逗号", "CRAG 用评估器打分 [CRAG，第4页]。", 1, 0),
    ("7. 页码里有空格", "Self-RAG 用 ISREL [Self-RAG, 第 4 页]。", 1, 0),
    ("8. 不是出处的方括号", "模型会生成 [ISREL=Irrelevant] 标记 [Self-RAG, 第28页]。", 1, 0),
    ("9. 同一条出现两次，各算一次", "评估器 [CRAG, 第4页]。打分 [CRAG, 第4页]。", 2, 0),
    ("10. 几种混在一起", "A [Self-RAG, 第4页] B [Self-RAG, 第4页, 第99页] C [Generative Agents, 第2页]", 2, 2),
    ("11. 没有出处", "论文库里没有找到 MemGPT 的资料。", 0, 0),
]

all_ok = True
for name, report, want_valid, want_invalid in CASES:
    valid, invalid = check_citations(report, SOURCES)
    ok = len(valid) == want_valid and len(invalid) == want_invalid
    if not ok:
        all_ok = False
    mark = "✓" if ok else "⚠"
    print(f"{mark} {name}：有效 {len(valid)}（应为 {want_valid}），无效 {len(invalid)}（应为 {want_invalid}）  无效的：{invalid}")

print("\n全部通过" if all_ok else "\n有用例没通过")