"""会议小管家 · 网页演示入口

运行方式（在 PyCharm Terminal 或命令行）：
    streamlit run app.py

功能：
- 与「主管 + 日历秘书 + 通知秘书」多智能体连续多轮对话
- 侧边栏实时展示本地日历台账与发件台账（结构化结果）
- 一键下载《会议安排方案》Markdown 报告
"""

import json
import uuid
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

# 按脚本绝对路径定位 .env，避免工作目录不一致读不到密钥
load_dotenv(Path(__file__).resolve().parent / ".env")

from suervisor_agent import supervisor_agent  # noqa: E402
from calendar_agent import CALENDAR_DB  # noqa: E402
from email_agent import EMAIL_OUTBOX  # noqa: E402

st.set_page_config(page_title="会议小管家", page_icon="📅", layout="wide")
st.title("📅 会议小管家")
st.caption("一句话安排会议：智能排期 → 冲突检测 → 邮件通知 → 结构化方案，全程多轮对话")

# ---------- 会话状态 ----------
if "thread_id" not in st.session_state:
    st.session_state.thread_id = uuid.uuid4().hex
if "history" not in st.session_state:
    st.session_state.history = []


def read_json(path: Path):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return []


# ---------- 侧边栏：结构化台账 ----------
with st.sidebar:
    st.header("📋 日历台账")
    events = read_json(CALENDAR_DB)
    if events:
        st.dataframe(events, use_container_width=True)
    else:
        st.info("暂无会议，先在右侧对话里安排一个吧。")

    st.header("✉️ 发件台账")
    outbox = read_json(EMAIL_OUTBOX)
    if outbox:
        st.dataframe(
            [{k: v for k, v in m.items() if k != "body"} for m in outbox],
            use_container_width=True,
        )
    else:
        st.info("暂无通知记录。")

    if st.button("🔄 刷新台账"):
        st.rerun()
    if st.button("🗘 开启新会话"):
        st.session_state.thread_id = uuid.uuid4().hex
        st.session_state.history = []
        st.rerun()

# ---------- 示例提示 ----------
with st.expander("💡 试试这些说法（支持连续追问）"):
    st.markdown(
        "1. 帮我安排明天下午2点的产品评审会，1小时，参会人 "
        "alice@abc.com、bob@abc.com，地点3号会议室，并邮件通知大家\n"
        "2. 把会议改到后天上午10点，再通知一次\n"
        "3. 再加一位参会人 charlie@abc.com\n"
        "4. 生成一份完整的会议安排方案"
    )

# ---------- 对话区 ----------
for msg in st.session_state.history:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

prompt = st.chat_input("用一句话安排会议，例如：明天下午2点开产品评审会，1小时，通知 alice@abc.com")
if prompt:
    st.session_state.history.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("主管正在协调日历秘书和通知秘书…"):
            result = supervisor_agent.invoke(
                {"messages": [{"role": "user", "content": prompt}]},
                config={"configurable": {"thread_id": st.session_state.thread_id}},
            )
            answer = result["messages"][-1].content
        st.markdown(answer)
    st.session_state.history.append({"role": "assistant", "content": answer})
    st.rerun()  # 刷新侧边栏台账

# ---------- 报告下载 ----------
report_path = Path(__file__).resolve().parent / "meeting_report.md"
if report_path.exists():
    st.download_button(
        "⬇️ 下载最新《会议安排方案》",
        data=report_path.read_text(encoding="utf-8"),
        file_name="会议安排方案.md",
        mime="text/markdown",
    )