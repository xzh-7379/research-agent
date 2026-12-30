# 运行日志：每个节点跑完，往 logs/<thread_id>.jsonl 写一行（照搬 paper-agent 的 run_log.py）
import json                      # 把字典变成 JSON 文字
import os                        # 建 logs 文件夹、拼路径
import time                      # 计时：time.perf_counter() 返回秒数，前后一减就是耗时
import inspect                   # inspect.iscoroutinefunction(func)：func 是 async def 就返回 True
from datetime import datetime    # datetime.now().strftime(...) 得到「几点几分」

# 当前这个节点调用过的工具。wrapper 开始时清空，mcp_conn.call_tool 每调一次工具就往里加一条
current = {"tools": []}


# 改：多传一个 thread_id，一次运行写一个文件
def write_log(thread_id, record):
    os.makedirs("logs", exist_ok=True)                    # 建文件夹，已经有了也不报错
    path = os.path.join("logs", f"{thread_id}.jsonl")
    line = json.dumps(record, ensure_ascii=False)         # 字典 → 一行 JSON 文字，中文正常显示
    with open(path, "a", encoding="utf-8") as f:          # "a"：接在末尾写，不覆盖前面的
        f.write(line + "\n")                              # write 不会自动换行，要自己加


# 造一个新节点：调用原来的节点 func，前后计时，写一行日志
def logged(name, func):
    async def wrapper(state, config):          # state 和 config 都由 LangGraph 自动传进来
        # 1. 清空工具记录，记下开始时间
        current["tools"] = []
        start = time.perf_counter()

        # 2. 调原来的节点。approve 第一次运行到 interrupt 会抛异常停住，后面的代码不执行，这次不写日志
        if inspect.iscoroutinefunction(func):
            result = await func(state)
        else:
            result = func(state)

        # 3. 算耗时，保留 2 位小数
        seconds = round(time.perf_counter() - start, 2)

        # 4. 拼成字典，写一行日志
        record = {
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "node": name,
            "seconds": seconds,
            "tools": current["tools"],
        }
        if name == "executor":
            record["step"] = state["plan"][0]   # 改：记下这是哪一步（节点不改 state，plan[0] 还是这一步）
        write_log(config["configurable"]["thread_id"], record)

        # 5. 原来节点返回什么，就交回什么
        return result

    return wrapper


# ---------- 自检：两个假节点，不调模型 ----------
async def fake_executor(state):
    current["tools"].append({"name": "search_papers", "args": {"query": "test", "paper": "CRAG"}})
    return {"plan": state["plan"][1:]}


def fake_approve(state):
    return {"plan": state["plan"]}


async def check():
    config = {"configurable": {"thread_id": "selfcheck"}}
    state = {"plan": ["在 CRAG 里查评估器", "在 CRAG 里查纠正动作"]}
    await logged("executor", fake_executor)(state, config)   # 异步的节点
    await logged("approve", fake_approve)(state, config)     # 普通 def 的节点
    with open("logs/selfcheck.jsonl", encoding="utf-8") as f:
        print(f.read())


if __name__ == "__main__":
    import asyncio
    asyncio.run(check())
