import json
from datetime import datetime
from pathlib import Path

from langchain_core.tools import tool
from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver
from dotenv import load_dotenv

# 导入2个智能体
from calendar_agent import calendar_agent
from email_agent import email_agent

# 加载环境变量（按脚本绝对路径定位 .env，避免 PyCharm 工作目录不一致读不到）
load_dotenv(Path(__file__).resolve().parent / ".env")

# 角色设定：会议小管家·智能调度主管（协调日历秘书 + 通知秘书，输出结构化结果）
SUPERVISOR_PROMPT = (
    "你是「会议小管家」的智能调度主管，带领日历秘书和通知秘书两位下属，"
    "帮用户用一句话完成会议安排与通知。工作规则：\n"
    "1. 涉及日程的请求交给 schedule_calendar_events，涉及邮件通知的请求交给 send_email；"
    "一个请求包含多个动作时按顺序依次调用。\n"
    "2. 传给下属的请求要自包含：把日期、时间、时长、参会人邮箱、会议主题等关键信息写全，"
    "不要依赖下属看不到的对话历史。\n"
    "3. 多轮对话中用户说「改到明天」「再加一个人」等省略表达时，结合上文补全完整信息再调用工具；"
    "会议改期时务必让日历秘书先取消旧场次再创建新场次，避免台账出现重复会议。\n"
    "4. 下属返回结果后，向用户汇报必须使用结构化模板：\n"
    "【会议安排方案】\n"
    "- 会议主题：...\n"
    "- 时间：YYYY-MM-DD HH:MM ~ HH:MM\n"
    "- 参会人：邮箱列表\n"
    "- 地点：...\n"
    "- 日历状态：已创建 / 冲突已调整\n"
    "- 邮件通知：已发送 / 未要求\n"
    "- 待办提醒：需要用户确认或补充的事项（没有则写「无」）\n"
    "5. 用户要求总结或导出方案时，调用 generate_meeting_report 生成完整会议方案。\n"
    "6. 全程用简体中文回复，语气专业简洁。"
)

# 把智能体变成我的工具
@tool
def schedule_calendar_events(request:str):
    """ Schedule calendar events using natural language.

    Use this when the user wants to create, modify, or check calendar appointments.
    Handles date/time parsing, availability checking, and event creation.

    Input: Natural language scheduling request (e.g., 'meeting with design team next Tuesday at 2pm')"""
    response = calendar_agent.invoke(
        {"messages": [{"role": "user", "content": request}]},
        config={"configurable": {"thread_id": "calendar-main"}},
    )
    return response["messages"][-1].content

@tool
def send_email(request:str):
    """Send emails using natural language.

       Use this when the user wants to send notifications, reminders, or any email
       communication. Handles recipient extraction, subject generation, and email
       composition.

       Input: Natural language email request (e.g., 'send them a reminder about the meeting')
       """
    response = email_agent.invoke(
        {"messages": [{"role": "user", "content": request}]},
        config={"configurable": {"thread_id": "email-main"}},
    )
    return response["messages"][-1].content

@tool
def generate_meeting_report(title: str = ""):
    """汇总本地日历台账与发件台账，生成结构化的《会议安排方案》Markdown 报告并保存为文件。

    Args:
        title: 报告标题（可选，默认「会议安排方案」）
    """
    from calendar_agent import CALENDAR_DB
    from email_agent import EMAIL_OUTBOX

    events = (
        json.loads(CALENDAR_DB.read_text(encoding="utf-8"))
        if CALENDAR_DB.exists() else []
    )
    outbox = (
        json.loads(EMAIL_OUTBOX.read_text(encoding="utf-8"))
        if EMAIL_OUTBOX.exists() else []
    )
    report_title = title or "会议安排方案"
    lines = [
        f"# {report_title}",
        "",
        f"生成时间：{datetime.now():%Y-%m-%d %H:%M}",
        "",
        "## 一、会议日程",
        "",
    ]
    if events:
        lines += [
            "| 会议主题 | 开始时间 | 结束时间 | 参会人 | 地点 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for ev in events:
            lines.append(
                f"| {ev['title']} | {ev['start_time']} | {ev['end_time']} "
                f"| {', '.join(ev['attendees'])} | {ev.get('location') or '未指定'} |"
            )
    else:
        lines.append("暂无会议安排。")
    lines += ["", "## 二、邮件通知记录", ""]
    if outbox:
        for mail in outbox:
            lines.append(
                f"- {mail['sent_at']} 发送至 {', '.join(mail['to'])}，主题「{mail['subject']}」"
            )
    else:
        lines.append("暂无通知记录。")
    lines += [
        "",
        "## 三、待办提醒",
        "",
        "- 请各参会人确认时间，如有冲突请在会前 24 小时反馈。",
        "- 演示环境说明：日历与邮件均记入本地台账，未连接外部日历/邮件服务。",
        "",
    ]
    report_path = Path(__file__).resolve().parent / "meeting_report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return f"报告已生成：{report_path}\n\n" + "\n".join(lines)


supervisor_agent = create_agent(
    model="deepseek:deepseek-v4-flash",
    system_prompt=SUPERVISOR_PROMPT,
    tools=[schedule_calendar_events, send_email, generate_meeting_report],
    checkpointer=InMemorySaver(),  # 多轮对话记忆；langgraph dev 运行时由平台注入持久化记忆
)

# response = supervisor_agent.invoke(
#     {
#         "messages": [{"role": "user", "content": "你好"}]
#     }
# )
# print(response)

if __name__ == "__main__":
    # 手动演示入口：直接运行本文件才执行；langgraph dev 导入时不会触发，
    # 避免服务每次启动自动跑一遍多智能体对话、消耗 API 额度
    query = "Schedule a team meeting [alice@abc.com, bob@abc.com,charlie@abc.com] on 2025-11-15 at 2pm 1 hour,then send email to notify the team"
    for event in supervisor_agent.stream(
            {"messages": [{"role": "user", "content": query}]},  # 修正：messages 必须是列表
            stream_mode="values"
        ):
            event["messages"][-1].pretty_print()