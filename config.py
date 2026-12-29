# 模型和各种上限，别的文件都从这里 import
import os                                                 # 读环境变量里的 Key
from dotenv import load_dotenv                            # 读 .env
from langchain_google_genai import ChatGoogleGenerativeAI # Gemini 对话模型

load_dotenv()

llm = ChatGoogleGenerativeAI(
    model="gemini-3.5-flash-lite",
    api_key=os.getenv("GEMINI_API_KEY"),
    reasoning_effort="medium",
    timeout=60,
    max_retries=6,        # 遇到 429 会自动等一会儿再试
)

MAX_REPLANS = 3        # replanner 最多改几次计划
MAX_TOTAL_STEPS = 8    # 总共最多执行几步
MAX_TOOL_ROUNDS = 4    # executor 做一步最多调几轮工具
MAX_ADD_PAPERS = 2     # 一次最多入库几篇

READ_TOOLS = ["search_papers", "list_papers", "search_arxiv"]   # 交给模型的只读工具
LOCAL_TOOLS = ["search_papers", "list_papers"]                  # 只查本地论文库的工具（步骤没提 arXiv 时只给这两个）