import json
import re
from datetime import datetime
from pathlib import Path

from langchain.agents import create_agent
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from dotenv import load_dotenv

# 加载环境变量（按脚本绝对路径定位 .env，避免 PyCharm 工作目录不一致读不到）
load_dotenv(Path(__file__).resolve().parent / ".env")

# 发件台账（演示环境：邮件正文真实落盘可查，不连接外部 SMTP，避免误发真实邮件）
EMAIL_OUTBOX = Path(__file__).resolve().parent / "email_outbox.json"


def _append_outbox(record: dict) -> None:
    outbox = []
    if EMAIL_OUTBOX.exists():
        outbox = json.loads(EMAIL_OUTBOX.read_text(encoding="utf-8"))
    outbox.append(record)
    EMAIL_OUTBOX.write_text(
        json.dumps(outbox, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# 角色设定：通知秘书智能体（中文场景 + 结构化输出模板）
EMAIL_AGENT_PROMPT = (
    "你是「会议小管家」团队的通知秘书，负责把会议安排写成专业的中文通知邮件。"
    "工作规则：\n"
    "1. 从请求中提取收件人邮箱列表，生成简洁明确的邮件主题和正文。\n"
    "2. 会议通知正文必须包含：会议主题、日期时间、地点（如有）、参会人，并提醒准时参加。\n"
    "3. 调用 send_email 工具完成发送。\n"
    "4. 最终回复必须使用以下结构化模板：\n"
    "【邮件发送结果】\n"
    "- 收件人：邮箱列表\n"
    "- 主题：...\n"
    "- 正文摘要：一两句话概括\n"
    "- 状态：已发送（演示环境记入发件台账）\n"
    "5. 全程用简体中文回复。"
)


@tool
def send_email(
        to: list[str],  # 收件人邮箱地址列表
        subject: str,  # 邮件主题
        body: str,  # 邮件正文内容
        cc: list[str] = []  # 抄送邮箱地址列表（可选，默认空）
) -> str:
    """发送邮件：校验邮箱格式后记入本地发件台账（演示环境不连接外部邮件服务）。

    Args:
        to: 收件人的邮箱地址列表
        subject: 邮件的主题
        body: 邮件的正文内容
        cc: 需要抄送的邮箱地址列表（可选）
    """
    pattern = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)+$")
    invalid = [addr for addr in list(to) + list(cc) if not pattern.match(addr)]
    if invalid:
        return f"发送失败：以下邮箱格式不正确：{', '.join(invalid)}"
    if not to:
        return "发送失败：收件人列表为空。"
    _append_outbox({
        "to": to,
        "cc": cc,
        "subject": subject,
        "body": body,
        "sent_at": datetime.now().isoformat(timespec="seconds"),
    })
    return f"邮件已发送并记入台账：收件人 {', '.join(to)}，主题「{subject}」"


email_agent = create_agent(
    model="deepseek:deepseek-v4-flash",
    system_prompt=EMAIL_AGENT_PROMPT,
    tools=[send_email],
    checkpointer=InMemorySaver(),  # 多轮对话记忆
)

# query = "hello"
# for event in email_agent.stream(
#     # 修正：messages是消息对象的列表（补充中括号）
#     {"messages": [{"role": "user", "content": query}]},
#     stream_mode="values"
# ):
#     event["messages"][-1].pretty_print()

# 测试2：发送团队邮件（修正语法错误：a email → an email）
# query = "Send an email to team ['design-team@abc.com'] about reviewing the design document"
# for event in email_agent.stream(
#         {"messages": [{"role": "user", "content": query}]},
#         stream_mode="values"
# ):
#     event["messages"][-1].pretty_print()