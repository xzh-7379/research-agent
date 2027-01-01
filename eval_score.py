# 给 eval/ 里的每份报告评分（要点覆盖），再整理成结果表 eval/results.md
# 用法：python eval_score.py    有几份结果就评几份（每份调一次模型）
import os                               # 拼路径、看文件在不在
import json                             # 读写结果
import asyncio                          # 启动异步程序
from pydantic import BaseModel, Field   # 评分的结构化输出
from config import llm
from prompts import judge_prompt
from eval_tasks import TASKS

RESULT_DIR = "eval"
GROUPS = [("plan", "Plan-and-Execute"), ("react", "ReAct 基线")]


class PointJudge(BaseModel):
    reason: str = Field(description="一句话理由：报告里哪句话对应这个要点，或者缺了什么")
    covered: bool = Field(description="报告覆盖了这个要点为 true，没覆盖为 false")


class Score(BaseModel):
    points: list[PointJudge] = Field(description="按要点的顺序逐条判断，条数和要点一样多")


judge_llm = llm.with_structured_output(Score)


# 评一份报告：返回每个要点 (是否覆盖, 理由)
async def judge(task, points, body):
    points_text = "\n".join(f"{i}. {p['text']}" for i, p in enumerate(points, start=1))
    chain = judge_prompt | judge_llm
    for attempt in range(2):                       # 条数对不上就重问一次
        result = await chain.ainvoke({"task": task, "points": points_text, "report": body})
        if len(result.points) == len(points):
            return [(j.covered, j.reason) for j in result.points]
        print(f"  条数不对（{len(result.points)} 条，应为 {len(points)} 条），重问一次")
    raise RuntimeError("评分模型两次给的条数都不对")


async def main():
    rows = []      # 表格每一行
    details = []   # 每个要点的判断，分析时看
    total = {}     # 每组的合计
    for g, _ in GROUPS:
        total[g] = {"runs": 0, "finished": 0, "covered": 0, "points": 0, "valid": 0, "cites": 0,
                    "model_calls": 0, "program_calls": 0, "seconds": 0}

    for t in TASKS:
        for g, g_name in GROUPS:
            path = os.path.join(RESULT_DIR, f"{t['id']}_{g}.json")
            if not os.path.exists(path):           # 这个任务还没跑
                continue
            with open(path, encoding="utf-8") as f:
                r = json.load(f)

            if r["finished"]:
                print(f"评分：任务 {t['id']} {g_name}")
                judged = await judge(t["task"], t["points"], r["body"])
            else:
                judged = [(False, "没有完成，不评分") for _ in t["points"]]
            covered = sum(1 for c, _ in judged if c)
            r["covered"] = [c for c, _ in judged]
            with open(path, "w", encoding="utf-8") as f:   # 评分结果也存回 json
                json.dump(r, f, ensure_ascii=False, indent=2)

            cites = r["valid"] + r["invalid"]
            rows.append(f"| {t['id']} | {t['type']} | {g_name} | {'✓' if r['finished'] else '✗'} | "
                        f"{covered}/{len(t['points'])} | {r['valid']}/{cites} | {r['model_calls']} | "
                        f"{r['program_calls']} | {r['seconds']} |")
            details.append(f"\n**任务 {t['id']} {g_name}**\n")
            for (c, reason), p in zip(judged, t["points"]):
                details.append(f"- {'✓' if c else '✗'} {p['text']}\n  - {reason}")

            s = total[g]
            s["runs"] += 1
            s["finished"] += 1 if r["finished"] else 0
            s["covered"] += covered
            s["points"] += len(t["points"])
            s["valid"] += r["valid"]
            s["cites"] += cites
            s["model_calls"] += r["model_calls"]
            s["program_calls"] += r["program_calls"]
            s["seconds"] += r["seconds"]

    lines = ["# 评测结果", "",
             "| 任务 | 类型 | 组 | 完成 | 要点覆盖 | 出处有效 | 模型工具调用 | 程序工具调用 | 耗时（秒） |",
             "|---|---|---|---|---|---|---|---|---|"]
    lines += rows
    lines += ["", "## 合计", "",
              "| 组 | 完成率 | 要点覆盖率 | 出处有效率 | 平均模型工具调用 | 平均程序工具调用 | 平均耗时（秒） |",
              "|---|---|---|---|---|---|---|"]
    for g, g_name in GROUPS:
        s = total[g]
        if s["runs"] == 0:
            continue
        n = s["runs"]
        cover_rate = s["covered"] / s["points"] * 100
        cite_rate = s["valid"] / s["cites"] * 100 if s["cites"] else 0
        lines.append(f"| {g_name} | {s['finished']}/{n} | {s['covered']}/{s['points']}（{cover_rate:.1f}%） | "
                     f"{s['valid']}/{s['cites']}（{cite_rate:.1f}%） | {s['model_calls'] / n:.1f} | "
                     f"{s['program_calls'] / n:.1f} | {s['seconds'] / n:.1f} |")
    lines += ["", "## 每个要点的判断"] + details

    text = "\n".join(lines)
    with open(os.path.join(RESULT_DIR, "results.md"), "w", encoding="utf-8") as f:
        f.write(text)
    print("\n" + text)
    print(f"\n已保存：{RESULT_DIR}/results.md")


asyncio.run(main())
