# 跑评测：每个任务各跑一次实验组（Plan-and-Execute）和基线（ReAct），结果存到 eval/
# 用法：python eval_run.py          跑全部 6 个任务
#       python eval_run.py 1 2 3    只跑这几个任务（分批跑）
import os                               # 建文件夹、拼路径
import sys                              # 读命令行里的任务编号
import json                             # 读日志、存结果
import time                             # 计时
import asyncio                          # 启动异步程序
from datetime import datetime           # 给这次运行打时间戳
from langchain.mcp import MCPAdapter    # 连上服务器的客户端
from langgraph.types import Command     # 恢复图时把回答送回 interrupt
import mcp_conn
from nodes import graph, check_citations, get_paper_list_text
from logger import logged
from baseline import baseline_node
from eval_tasks import TASKS

LIBRARY = "backup_9papers"   # 评测库，两组用同一个，不能被改动
RESULT_DIR = "eval"


# writer 会在报告后面接上「参考出处」「出处检查」，统计和评分只用正文（基线没有这两节，原样返回）
def get_body(report):
    pos = report.find("\n\n## 参考出处")
    if pos == -1:
        return report
    return report[:pos]


# 实验组：照 main.py 循环处理 interrupt。approve 自动 y，confirm_add 自动 n（评测不入库）
async def run_plan(task, thread_id):
    inputs = {"task": task, "past_steps": [], "replan_count": 0, "sources": [],
              "pending_papers": [], "arxiv_results": []}
    config = {"configurable": {"thread_id": thread_id}}
    command = inputs
    while True:
        interrupt_text = None
        async for chunk in graph.astream(command, config, stream_mode="updates"):
            if "__interrupt__" in chunk:
                interrupt_text = chunk["__interrupt__"][0].value
        if interrupt_text is None:          # 没停住，图跑完了
            break
        if interrupt_text.startswith("这是将要执行的计划"):
            answer = "y"
        else:
            answer = "n"                    # confirm_add：评测不入库，保证两组用同一个库
        print(f"[评测] 自动回答 {answer}")
        command = Command(resume=answer)

    snapshot = await graph.aget_state(config)   # 图跑完后的 State
    return snapshot.values.get("report", ""), snapshot.values.get("sources", [])


# 基线：用 logged 包一层，和实验组一样写日志
async def run_baseline(task, thread_id, papers_text):
    state = {"task": task, "papers": papers_text}
    config = {"configurable": {"thread_id": thread_id}}
    result = await logged("baseline", baseline_node)(state, config)
    return result["report"], result["sources"]


# 从日志统计工具调用：executor / baseline 行里的是模型发起的，其他节点里的是程序调的 list_papers
def count_tools(thread_id):
    model_calls = 0
    program_calls = 0
    names = {}
    path = os.path.join("logs", f"{thread_id}.jsonl")
    if not os.path.exists(path):            # 第一个节点就出错了，没有日志
        return model_calls, program_calls, names
    with open(path, encoding="utf-8") as f:
        for line in f:
            record = json.loads(line)
            for t in record["tools"]:
                if record["node"] in ["executor", "baseline"]:
                    model_calls += 1
                    names[t["name"]] = names.get(t["name"], 0) + 1
                else:
                    program_calls += 1
    return model_calls, program_calls, names


async def main():
    ids = sys.argv[1:]
    os.makedirs(RESULT_DIR, exist_ok=True)
    tag = datetime.now().strftime("%m%d_%H%M%S")   # 放进 thread_id，重跑时日志不会接在旧文件后面

    async with MCPAdapter(mcp_conn.make_transport(LIBRARY)) as adapter:
        await mcp_conn.load_tools(adapter)
        papers_text = await get_paper_list_text()   # 基线要的论文清单，在日志外面先取好

        for t in TASKS:
            if ids and t["id"] not in ids:
                continue
            for group in ["plan", "react"]:
                thread_id = f"eval_{t['id']}_{group}_{tag}"
                print(f"\n########## 任务 {t['id']}（{t['type']}）{group}：{t['task']}")
                start = time.perf_counter()
                report, sources, error = "", [], ""
                try:
                    if group == "plan":
                        report, sources = await run_plan(t["task"], thread_id)
                    else:
                        report, sources = await run_baseline(t["task"], thread_id, papers_text)
                except Exception as e:
                    error = repr(e)
                    print(f"[评测] 出错：{error}")
                seconds = round(time.perf_counter() - start, 1)

                body = get_body(report)
                valid, invalid = check_citations(body, sources)
                model_calls, program_calls, names = count_tools(thread_id)
                if group == "react":
                    program_calls += 1               # 基线的论文清单也是程序调 list_papers 取的，只是在日志外面
                finished = error == "" and "## " in body   # 正常结束、写出了分节的报告（writer 兜底拼接的没有「## 」）

                result = {
                    "id": t["id"], "type": t["type"], "task": t["task"], "group": group,
                    "thread_id": thread_id, "finished": finished, "error": error,
                    "seconds": seconds, "model_calls": model_calls, "program_calls": program_calls,
                    "tool_names": names, "valid": len(valid), "invalid": len(invalid),
                    "invalid_list": [f"{p}, 第{n}页" for p, n in invalid],
                    "body": body,
                }
                name = f"{t['id']}_{group}"
                with open(os.path.join(RESULT_DIR, name + ".json"), "w", encoding="utf-8") as f:
                    json.dump(result, f, ensure_ascii=False, indent=2)
                with open(os.path.join(RESULT_DIR, name + ".md"), "w", encoding="utf-8") as f:
                    f.write(report)
                print(f"[评测] 完成={finished}  出处 {len(valid)}/{len(valid) + len(invalid)}  "
                      f"模型工具调用 {model_calls}  耗时 {seconds} 秒")


asyncio.run(main())
