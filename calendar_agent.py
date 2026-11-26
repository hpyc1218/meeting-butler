import json
from datetime import datetime
from pathlib import Path

from langchain_core.tools import tool
from langchain.agents import create_agent
from langchain.chat_models import init_chat_model  # 补充大模型初始化模块
from dotenv import load_dotenv

# 加载环境变量（按脚本绝对路径定位 .env，避免 PyCharm 工作目录不一致读不到）
load_dotenv(Path(__file__).resolve().parent / ".env")

# 日历数据本地台账（演示环境用 JSON 文件代替真实日历 API，数据真实落盘可查）
CALENDAR_DB = Path(__file__).resolve().parent / "calendar_data.json"


def _load_events() -> list[dict]:
    if CALENDAR_DB.exists():
        return json.loads(CALENDAR_DB.read_text(encoding="utf-8"))
    return []


def _save_events(events: list[dict]) -> None:
    CALENDAR_DB.write_text(
        json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8"
    )

# 角色设定：会议秘书智能体（中文场景 + 结构化输出模板）
CALENDAR_SYSTEM_PROMPT = (
    "你是「会议小管家」团队的日历秘书，负责把用户的自然语言会议请求变成规范的日历安排。"
    "工作规则：\n"
    "1. 把日期时间解析成标准 ISO 格式（YYYY-MM-DDTHH:MM:SS）。\n"
    "2. 识别用户提到的所有参会人邮箱，作为列表传入，不要遗漏。\n"
    "3. 创建会议前先用 get_available_time_slots 查空闲时段；若用户指定时间已被占用，"
    "改选空闲时段并在回复中说明调整原因。\n"
    "4. 空闲时段工具返回的是 'HH:MM-HH:MM' 简单字符串，必须与目标日期拼成完整 ISO 时间再创建事件。\n"
    "5. 会议改期时，先用 cancel_calendar_event 取消旧场次，再创建新场次，避免台账留下重复会议。\n"
    "6. 每次操作完成后，最终回复必须使用以下结构化模板：\n"
    "【日历操作结果】\n"
    "- 操作：新建会议 / 查询日程\n"
    "- 会议主题：...\n"
    "- 时间：YYYY-MM-DD HH:MM ~ HH:MM\n"
    "- 参会人：邮箱列表\n"
    "- 地点：...\n"
    "- 状态：已创建 / 冲突已调整 / 查询完成\n"
    "7. 全程用简体中文回复。"
)

@tool
def get_available_time_slots(date: str, dur_minutes: int):
    """查询指定日期的空闲时段（工作时段 09:00-18:00，自动避开已创建的会议）。

    Args:
        date: 目标日期（ISO格式：YYYY-MM-DD）
        dur_minutes: 期望的会议时长（分钟）
    """
    day_start = datetime.fromisoformat(f"{date}T09:00:00")
    day_end = datetime.fromisoformat(f"{date}T18:00:00")
    busy = []
    for ev in _load_events():
        start = datetime.fromisoformat(ev["start_time"])
        end = datetime.fromisoformat(ev["end_time"])
        if start.date() == day_start.date():
            busy.append((start, end))
    busy.sort()
    slots = []
    cursor = day_start
    for start, end in busy:
        if start > cursor and (start - cursor).total_seconds() >= dur_minutes * 60:
            slots.append(f"{cursor:%H:%M}-{start:%H:%M}")
        cursor = max(cursor, end)
    if cursor < day_end and (day_end - cursor).total_seconds() >= dur_minutes * 60:
        slots.append(f"{cursor:%H:%M}-{day_end:%H:%M}")
    return slots if slots else ["当天工作时段内无足够空闲，请换一天"]

@tool
def create_calendar_event(title: str,
        start_time: str,  # ISO format: "2024-01-15T14:00:00"
        end_time: str,  # ISO format: "2024-01-15T15:00:00"
        attendees: list[str],  # 参会者邮箱地址列表
        location: str = ""):
    """创建日历事件并写入本地台账，自动检测时间冲突。要求使用标准ISO日期时间格式。

    Args:
        title: 事件标题
        start_time: 事件开始时间（ISO格式）
        end_time: 事件结束时间（ISO格式）
        attendees: 参会者的邮箱地址列表
        location: 事件地点（可选）
    """
    start = datetime.fromisoformat(start_time)
    end = datetime.fromisoformat(end_time)
    if end <= start:
        return "创建失败：结束时间必须晚于开始时间。"
    events = _load_events()
    for ev in events:
        ev_start = datetime.fromisoformat(ev["start_time"])
        ev_end = datetime.fromisoformat(ev["end_time"])
        if start < ev_end and end > ev_start:
            return (
                f"时间冲突：{start_time} ~ {end_time} 与已有会议「{ev['title']}」"
                f"（{ev['start_time']} ~ {ev['end_time']}）重叠。"
                "请先用 get_available_time_slots 查询空闲时段再创建。"
            )
    events.append({
        "title": title,
        "start_time": start_time,
        "end_time": end_time,
        "attendees": attendees,
        "location": location,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    })
    _save_events(events)
    return (
        f"会议已创建：{title}，{start_time} ~ {end_time}，"
        f"参会人 {len(attendees)} 位" + (f"，地点 {location}" if location else "")
    )


@tool
def list_calendar_events(date: str = ""):
    """查询本地台账中的会议安排。

    Args:
        date: 指定日期（ISO格式 YYYY-MM-DD）；留空则返回全部会议
    """
    events = _load_events()
    if date:
        events = [ev for ev in events if ev["start_time"].startswith(date)]
    if not events:
        return "该范围内暂无会议安排。"
    lines = [
        f"- {ev['title']}：{ev['start_time']} ~ {ev['end_time']}，"
        f"参会人 {', '.join(ev['attendees'])}"
        + (f"，地点 {ev['location']}" if ev.get("location") else "")
        for ev in events
    ]
    return "\n".join(lines)


@tool
def cancel_calendar_event(title: str, start_time: str):
    """取消（删除）本地台账中的会议，用于会议改期或取消。

    Args:
        title: 要取消的会议标题
        start_time: 该会议的开始时间（ISO格式，用于精确定位场次）
    """
    events = _load_events()
    kept = [
        ev for ev in events
        if not (ev["title"] == title and ev["start_time"] == start_time)
    ]
    if len(kept) == len(events):
        return f"未找到会议「{title}」（开始时间 {start_time}），请先查询日程确认。"
    _save_events(kept)
    return f"会议已取消：{title}（{start_time}）"


# 初始化大模型（checkpointer 提供多轮对话记忆，langgraph dev 运行时由平台注入持久化记忆）
from langgraph.checkpoint.memory import InMemorySaver

calendar_agent = create_agent(
    model="deepseek:deepseek-v4-flash",
    system_prompt=CALENDAR_SYSTEM_PROMPT,
    tools=[get_available_time_slots, create_calendar_event, list_calendar_events, cancel_calendar_event],
    checkpointer=InMemorySaver(),
)

# 测试1：简单问候
# query = "hello"
# for event in calendar_agent.stream(
#         # 修正：messages是列表（原代码缺少中括号）
#         {"messages": [{"role": "user", "content": query}]},
#         stream_mode="values"
# ):
#     event["messages"][-1].pretty_print()

# query = "Schedule a team meeting ['design-team@abc.com'] on 2025-11-15 at 2pm 1 hour"
# for event in calendar_agent.stream(
#         {"messages": [{"role": "user", "content": query}]},
#         stream_mode="values"
# ):
#     event["messages"][-1].pretty_print()