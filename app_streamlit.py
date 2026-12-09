"""数据分析 Agent 的 Streamlit 网页版（演示 / 原型，已做轻量生产加固）。

本地运行：streamlit run app_streamlit.py
在线部署：见 DEPLOY.md（Streamlit Community Cloud，免费）。

- 演示模式：不需要任何 Key，用内置规则规划器跑完整 ReAct 流程。
- 真 LLM 模式：需要 .env 或环境变量里配好 ODYFREE_API_KEY 等
  （见 .env.example），调用真模型做 Function Calling。
- 数据是 UCI Online Retail II 真实数据（data/sales.csv，见 data/README.md），业务规则文档是示例规则。

生产加固（2026-12-09，Item 4，轻量、可解释，适合演示）：
- 可选简单登录：Streamlit Secrets 或环境变量 APP_PASSWORD；没配时
  正常跑演示模式，但页面顶部明确提示“未设置访问密码”。
  注意：这只是“一把共享密码”的门禁，不是 OAuth、不是多租户、不是
  账号体系；知道密码的人看到的是同一个演示数据。
- 用户隔离：问题历史、trace、图表都只放在各会话自己的
  st.session_state 里；Streamlit 模式下不写共享的 output/trace.jsonl
  （trace 只在会话内展示 + 提供下载），trace.jsonl 只留在 CLI 模式本地用。
- 日志 / 监控：每次运行写一条结构化 JSON 到 logs/app.log（见 logging_utils.py），
  侧边栏显示本会话小结。
- 成本控制：单次调用 MAX_TOKENS 上限、每步 MAX_STEPS=8、每会话最多
  20 个问题（可配）、LLM 调用每会话至少间隔 5 秒；每次 LLM 运行后
  显示 token 用量（上游没返回就明说 "usage not returned"）。
- 容错：上游 429/502/503 显示“上游服务繁忙，请稍后重试”，并提供
  “改用演示模式重试”按钮，不让页面崩掉。
"""
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path

import streamlit as st

from agent import run_with_meta
from config import RATE_LIMIT_SECONDS, get_max_questions_per_session
from hardening import (
    UPSTREAM_BUSY_MESSAGE,
    RateLimiter,
    SessionQuota,
    check_password,
    estimate_cost_text,
    format_usage,
    resolve_app_password,
)
from llm import UpstreamBusyError
from logging_utils import build_record, session_summary

BASE = Path(__file__).resolve().parent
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


def _read_secrets() -> dict | None:
    """读 Streamlit Secrets（读不到就返回 None，不崩）。只读 APP_PASSWORD
    和 PRICE_PER_1K_TOKENS_USD 这两个键，不把整个 Secrets 打出来。"""
    try:
        secrets = dict(st.secrets)
    except Exception:
        return None
    return {k: secrets[k] for k in ("APP_PASSWORD", "PRICE_PER_1K_TOKENS_USD")
            if k in secrets}


def _get_price_per_1k() -> float | None:
    """费用估算用的单价（美元 / 1000 tokens）：Secrets 或环境变量
    PRICE_PER_1K_TOKENS_USD，没配返回 None（不编价格）。"""
    raw = None
    secrets = st.session_state.get("_secrets_cache")
    if secrets:
        raw = secrets.get("PRICE_PER_1K_TOKENS_USD")
    if raw is None:
        raw = os.environ.get("PRICE_PER_1K_TOKENS_USD")
    try:
        return float(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _init_session_state() -> None:
    """初始化每会话的状态（每个浏览器标签页一份，互不干扰）。"""
    if "history" not in st.session_state:
        st.session_state.history = []  # 每条：{record, question, mode, answer, trace, chart_bytes}
    if "quota" not in st.session_state:
        st.session_state.quota = SessionQuota()
    if "rate_limiter" not in st.session_state:
        st.session_state.rate_limiter = RateLimiter()
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if "question" not in st.session_state:
        st.session_state.question = EXAMPLE_QUESTIONS[0]


def _do_run(question: str, use_demo: bool, count_quota: bool = True) -> None:
    """跑一次 Agent，把结果（答案 + trace + 图表字节 + 用量）只存进本会话。

    Streamlit 模式下不写共享的 output/trace.jsonl（write_trace=False），
    也不让别的会话看到本次的 trace / 图表。
    """
    mode_label = "演示模式" if use_demo else "真 LLM 模式"
    chart_mtime_before = CHART_PATH.stat().st_mtime if CHART_PATH.exists() else 0.0

    # 速率限制只管真 LLM 调用（演示模式不花钱、不调上游，不管）。
    if not use_demo:
        limiter = st.session_state.rate_limiter
        if not limiter.allow():
            wait = limiter.wait_seconds()
            st.warning(f"⏳ 调用太频繁了，请等 {wait:.0f} 秒后再试"
                       f"（每会话每 {RATE_LIMIT_SECONDS:.0f} 秒最多 1 次 LLM 调用）。")
            return
    if count_quota and not st.session_state.quota.allow():
        st.warning(f"⛔ 本会话已问满 {st.session_state.quota.limit} 个问题"
                   "（每会话上限，防刷额度）。刷新页面开始一个新会话即可继续。")
        return

    with st.spinner(f"Agent 运行中（{mode_label}）…"):
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                final_answer, meta = run_with_meta(
                    question.strip(), demo=use_demo, write_trace=False)
        except UpstreamBusyError as e:
            # 上游 429/502/503：友好提示 + 留一个“改用演示模式重试”的口子。
            st.session_state.busy_question = question.strip()
            st.error(f"⚠️ {UPSTREAM_BUSY_MESSAGE}（上游 HTTP {e.status_code}）。")
            st.info("可以等几秒再试一次真 LLM，或者先用演示模式跑同一个问题"
                    "（演示模式不调上游，流程完全一样）。")
            return
        except Exception as e:  # noqa: BLE001 - 展示错误，不让页面崩掉
            st.error(f"运行出错：{e}")
            return
        console_log = buf.getvalue()

    # 图表：只读本次运行新生成的字节进会话，不直接展示共享文件，
    # 避免 A 用户看到 B 用户上次跑出来的旧图。
    chart_bytes = None
    chart_new = False
    if CHART_PATH.exists() and CHART_PATH.stat().st_mtime > chart_mtime_before:
        chart_new = True
        try:
            chart_bytes = CHART_PATH.read_bytes()
        except OSError:
            chart_bytes = None

    record = build_record(
        question.strip(), meta["tools_used"], meta["steps"], meta["latency_ms"],
        meta["provider"], meta["model"], meta["usage"], meta["success"], meta["error"])
    result = {
        "question": question.strip(),
        "mode": mode_label,
        "answer": final_answer,
        "trace": meta["trace"],
        "console": console_log,
        "chart_new": chart_new,
        "chart_bytes": chart_bytes,
        "record": record,
        "usage": meta["usage"],
        "provider": meta["provider"],
        "model": meta["model"],
    }
    st.session_state.last_result = result
    st.session_state.history.append(result)
    # 会话历史只留最近 10 条，防 session_state 越长越大。
    st.session_state.history = st.session_state.history[-10:]


# ================= 页面 =================
st.set_page_config(page_title="数据分析 Agent", page_icon="📊", layout="centered")
_init_session_state()
if "_secrets_cache" not in st.session_state:
    st.session_state._secrets_cache = _read_secrets()

# ---------- 可选简单登录 ----------
app_password = resolve_app_password(os.environ, st.session_state._secrets_cache)
if app_password is None:
    st.warning("⚠️ 未设置访问密码，演示模式：任何人打开链接都能使用。"
               "如需限制访问，请在 Streamlit Secrets 或环境变量里设置 APP_PASSWORD"
               "（见 DEPLOY.md），不要把密码写进代码。")
elif not st.session_state.authenticated:
    st.title("📊 数据分析 Agent")
    st.info("这个演示需要访问密码（管理员在 Streamlit Secrets 里设置 APP_PASSWORD）。")
    password_input = st.text_input("访问密码", type="password", key="password_input")
    if st.button("登录", type="primary"):
        if check_password(password_input, app_password):
            st.session_state.authenticated = True
            st.rerun()
        else:
            st.error("密码不对，请再试一次。")
    st.stop()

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
        _do_run(question.strip(), use_demo)

# 上游繁忙后的回退按钮：点一下，用演示模式重跑同一个问题（不重复计配额）。
if st.session_state.get("busy_question"):
    busy_q = st.session_state.pop("busy_question")
    if st.button("🔄 改用演示模式重试这个问题", type="secondary",
                 use_container_width=True):
        _do_run(busy_q, use_demo=True, count_quota=False)
        st.rerun()
    else:
        # 按钮还没点时，把问题放回去，下次 rerun 还能看到按钮。
        st.session_state.busy_question = busy_q

# ---------- 侧边栏：本会话小结 ----------
# 放在运行逻辑之后写（侧边栏位置不变），这样刚跑完的那次会计入小结，
# 不会永远慢一次。
with st.sidebar:
    st.subheader("📋 本会话")
    quota = st.session_state.quota
    st.markdown(f"已问 **{quota.used} / {quota.limit}** 个问题"
                f"（还剩 {quota.remaining} 个）")
    summary = session_summary([h["record"] for h in st.session_state.history])
    st.markdown(f"运行 {summary['runs']} 次 · 成功 {summary['success']} 次"
                f" · 失败 {summary['failed']} 次")
    if summary["total_tokens"]:
        st.markdown(f"累计 Tokens：{summary['total_tokens']}")
    if summary["avg_latency_ms"]:
        st.markdown(f"平均耗时：{summary['avg_latency_ms']:.0f} ms")
    if st.session_state.history:
        with st.expander("历史问题", expanded=False):
            for h in reversed(st.session_state.history):
                st.markdown(f"- {h['question']}（{h['mode']}，"
                            f"{h['record']['latency_ms']:.0f} ms）")
    st.divider()
    st.caption("日志写在服务器 logs/app.log（JSON 行，不含 Key、不含完整问题）。"
               "每会话最多 "
               f"{get_max_questions_per_session()} 问、LLM 调用间隔 ≥ "
               f"{RATE_LIMIT_SECONDS:.0f} 秒。")

# ---------- 结果展示（只展示本会话的结果） ----------
result = st.session_state.get("last_result")
if result:
    st.divider()
    st.subheader(f"✅ 最终答案（{result['mode']}）")
    st.markdown(f"**问题：**{result['question']}")
    st.markdown(result["answer"] or "（没有拿到答案）")

    # 用量 / 费用（只在真 LLM 模式显示；上游没返回用量就明说）。
    if result["mode"] == "真 LLM 模式":
        st.caption(f"🔢 {format_usage(result['usage'])} · "
                   f"{estimate_cost_text(result['usage'], _get_price_per_1k())} · "
                   f"提供方 {result['provider']} / 模型 {result['model']} · "
                   f"耗时 {result['record']['latency_ms']:.0f} ms · "
                   f"工具：{'、'.join(result['record']['tools']) or '无'}")
    else:
        st.caption(f"耗时 {result['record']['latency_ms']:.0f} ms · "
                   f"工具：{'、'.join(result['record']['tools']) or '无'}"
                   "（演示模式不调 LLM，不花钱）")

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

    if result["chart_new"] and result.get("chart_bytes"):
        st.subheader("📈 图表")
        st.image(result["chart_bytes"], caption="本次运行生成的图表")
    elif CHART_PATH.exists():
        st.caption("本次运行没有生成新图表（例如 RAG 类问题不需要画图）。")

    if trace:
        trace_bytes = ("\n".join(
            json.dumps(r, ensure_ascii=False) for r in trace
        ) + "\n").encode("utf-8")
        st.download_button(
            "⬇️ 下载 trace.jsonl（本次运行的完整推理记录，仅本会话可见）",
            data=trace_bytes,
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
    "Streamlit Secrets，绝不提交到 GitHub。加固说明：可选密码登录 "
    "（APP_PASSWORD，未设置时公开演示）、每会话问题上限与 LLM 调用间隔、"
    "结构化日志 logs/app.log。项目主页见 README.md。"
)
