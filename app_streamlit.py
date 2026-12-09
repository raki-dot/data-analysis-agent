"""数据分析 Agent 的 Streamlit 网页版（演示 / 原型）。

本地运行：streamlit run app_streamlit.py
在线部署：见 DEPLOY.md（Streamlit Community Cloud，免费）。

- 演示模式：不需要任何 Key，用内置规则规划器跑完整 ReAct 流程。
- 真 LLM 模式：需要 .env 或环境变量里配好 ODYFREE_API_KEY 等
  （见 .env.example），调用真模型做 Function Calling。
- 数据是 UCI Online Retail II 真实数据（data/sales.csv，见 data/README.md），业务规则文档是示例规则。
"""
import io
import json
import os
import time
from contextlib import redirect_stdout
from pathlib import Path

import streamlit as st

from agent import run as agent_run

BASE = Path(__file__).resolve().parent
TRACE_PATH = BASE / "output" / "trace.jsonl"
CHART_PATH = BASE / "output" / "chart.png"
DATA_PATH = BASE / "data" / "sales.csv"

KEY_VARS = ["ODYFREE_API_KEY", "APIHUB_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"]
EXAMPLE_QUESTIONS = [
    "哪个品类卖得最好？",
    "最近销售额趋势怎么样？",
    "帮我查一下退货规则",
]


def count_data_rows() -> int | None:
    """运行时数 data/sales.csv 的实际数据行数（跳过 # 注释行和表头）。"""
    try:
        rows = 0
        with DATA_PATH.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("date,"):  # 表头
                    continue
                rows += 1
        return rows
    except OSError:
        return None


def has_any_key() -> bool:
    """检查是否配了任意一家 LLM 的 Key（只看有没有，不读值、不显示值）。

    除了环境变量，也看项目根目录的 .env（llm.py 自己会加载 .env）。
    """
    if any(os.environ.get(k) for k in KEY_VARS):
        return True
    env_file = BASE / ".env"
    if env_file.exists():
        try:
            text = env_file.read_text(encoding="utf-8")
        except OSError:
            return False
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            if name.strip() in KEY_VARS and value.strip():
                return True
    return False


def load_trace() -> list[dict]:
    """读本次运行写出的 output/trace.jsonl。"""
    if not TRACE_PATH.exists():
        return []
    records = []
    with TRACE_PATH.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return records


st.set_page_config(page_title="数据分析 Agent", page_icon="📊", layout="centered")
st.title("📊 数据分析 Agent")
st.caption(
    "一个会查数、会分析、会画图、会查业务文档的 ReAct Agent 原型。"
    "在下面输入问题，Agent 会一步步调用工具（SQL 查数 / Pandas 分析 / "
    "RAG 查文档 / 画图），并把每一步的思考过程展示出来。"
)

n_rows = count_data_rows()
if n_rows is not None:
    st.info(f"⚠️ 数据说明：当前用的是 **UCI Online Retail II 真实数据（data/sales.csv，共 {n_rows} 行，金额为英镑 £）**，"
            "业务规则文档是示例规则，结果仅供演示。")
else:
    st.info("⚠️ 数据说明：当前用的是 UCI Online Retail II 真实数据，结果仅供演示，业务规则文档是示例规则。")

# ---------- 提问区 ----------
st.subheader("问一个问题")
if "question" not in st.session_state:
    st.session_state.question = EXAMPLE_QUESTIONS[0]

cols = st.columns(3)
for i, q in enumerate(EXAMPLE_QUESTIONS):
    if cols[i].button(q, use_container_width=True):
        st.session_state.question = q

question = st.text_input("问题", value=st.session_state.question, key="question_input")
demo_mode = st.checkbox("演示模式（无 Key 也能试）", value=True,
                        help="勾选：用内置规则规划器演示完整流程，不花钱、不用 Key。"
                             "取消勾选：用真 LLM 做 Function Calling，需要先配好 Key。")

key_ok = has_any_key()
if not demo_mode and not key_ok:
    st.warning("⚠️ 没检测到任何 LLM 的 Key（ODYFREE / APIHUB / OPENAI / GEMINI），"
               "本次将自动回退到演示模式。想用真 LLM，请按 .env.example 配好 .env 后重启。")

run_clicked = st.button("▶ 运行 Agent", type="primary", use_container_width=True)

# ---------- 运行 ----------
if run_clicked:
    if not question.strip():
        st.warning("请先输入一个问题。")
    else:
        use_demo = demo_mode or not key_ok
        mode_label = "演示模式" if use_demo else "真 LLM 模式"
        chart_mtime_before = CHART_PATH.stat().st_mtime if CHART_PATH.exists() else 0.0

        with st.spinner(f"Agent 运行中（{mode_label}）…"):
            buf = io.StringIO()
            try:
                with redirect_stdout(buf):
                    final_answer = agent_run(question.strip(), demo=use_demo)
            except Exception as e:  # noqa: BLE001 - 展示错误，不让页面崩掉
                st.error(f"运行出错：{e}")
                final_answer = ""
            console_log = buf.getvalue()

        st.session_state.last_result = {
            "question": question.strip(),
            "mode": mode_label,
            "answer": final_answer,
            "trace": load_trace(),
            "console": console_log,
            "chart_new": CHART_PATH.exists()
                         and CHART_PATH.stat().st_mtime > chart_mtime_before,
        }

# ---------- 结果展示 ----------
result = st.session_state.get("last_result")
if result:
    st.divider()
    st.subheader(f"✅ 最终答案（{result['mode']}）")
    st.markdown(f"**问题：**{result['question']}")
    st.markdown(result["answer"] or "（没有拿到答案）")

    trace = result["trace"]
    if trace:
        st.subheader("🧠 推理过程（Thought → Action → Observation）")
        for rec in trace:
            step = rec.get("step", "?")
            title = f"第 {step} 步"
            if "final_answer" in rec and "action" not in rec:
                title += " · 给出最终答案"
            elif rec.get("action"):
                title += f" · {rec['action']}"
            with st.expander(title, expanded=False):
                if rec.get("thought"):
                    st.markdown(f"**Thought：**{rec['thought']}")
                if rec.get("action"):
                    st.markdown(f"**Action：**`{rec['action']}`")
                    st.json(rec.get("action_input", {}))
                if rec.get("observation"):
                    st.markdown("**Observation：**")
                    st.text(rec["observation"])
                if rec.get("final_answer"):
                    st.markdown(f"**Final Answer：**{rec['final_answer']}")
                if rec.get("error"):
                    st.error(rec["error"])

        # RAG 来源：单独拎出来，方便核对“答案是不是文档里写的”
        rag_obs = [r["observation"] for r in trace
                   if r.get("action") == "rag_search" and r.get("observation")]
        if rag_obs:
            with st.expander("📚 RAG 来源（业务文档检索结果）", expanded=False):
                st.markdown("以下内容来自 `docs/business.md` 的检索结果，"
                            "不是模型现编的：")
                for obs in rag_obs:
                    st.text(obs)

    if result["chart_new"]:
        st.subheader("📈 图表")
        st.image(str(CHART_PATH), caption="output/chart.png（本次运行生成）")
    elif CHART_PATH.exists():
        st.caption("本次运行没有生成新图表（例如 RAG 类问题不需要画图）。"
                   "output/chart.png 是之前某次运行留下的旧图。")

    if TRACE_PATH.exists():
        st.download_button(
            "⬇️ 下载 trace.jsonl（完整推理记录）",
            data=TRACE_PATH.read_bytes(),
            file_name="trace.jsonl",
            mime="application/jsonl",
        )

    if result.get("console"):
        with st.expander("🖥️ 控制台原始输出", expanded=False):
            st.code(result["console"])

st.divider()
st.caption(
    "原型说明：演示模式用规则规划器走流程，不是真 LLM 推理；"
    "真 LLM 模式需要自行配置 Key（见 .env.example），Key 只放 .env 或 "
    "Streamlit Secrets，绝不提交到 GitHub。项目主页见 README.md。"
)
