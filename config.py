"""生产加固用的集中配置（轻量、可解释，适合 Streamlit 演示）。

所有值都可以在这里改，或通过环境变量 / Streamlit Secrets 覆盖。
这里不放任何真实 Key 或密码。
"""
import os

# --- Agent 步数上限（agent.py 也用这个值，保持一致）---
MAX_STEPS = 8
MAX_REPLANS = 3

# --- 单次 LLM 调用的 token 上限（发给 /chat/completions 的 max_tokens）---
# 规划器每步只返回一个小 JSON，1024 绰绰有余；设上限是防止模型
# 失控输出长文本烧掉额度。
MAX_TOKENS = 1024

# --- 每个会话（浏览器标签页）最多能问多少个问题 ---
# 默认 20，可用环境变量 MAX_QUESTIONS_PER_SESSION 或 Streamlit Secrets
# 同名项覆盖。演示用的小上限，防一个人刷爆上游额度。
DEFAULT_MAX_QUESTIONS_PER_SESSION = 20


def get_max_questions_per_session() -> int:
    """读每会话最大问题数：环境变量优先，读不到或非法时用默认值。"""
    raw = os.environ.get("MAX_QUESTIONS_PER_SESSION", "")
    try:
        value = int(raw)
        return value if value > 0 else DEFAULT_MAX_QUESTIONS_PER_SESSION
    except (TypeError, ValueError):
        return DEFAULT_MAX_QUESTIONS_PER_SESSION


# --- 速率限制：每个会话两次 LLM 调用之间至少间隔这么多秒 ---
RATE_LIMIT_SECONDS = 5.0

# --- 上游“繁忙”状态码：遇到这些码，给用户友好提示 + 可回退演示模式 ---
UPSTREAM_BUSY_CODES = (429, 502, 503)

# --- 日志里问题原文最多保留多少字符（防日志被超长输入撑爆）---
QUESTION_LOG_TRUNCATE = 100

# --- 结构化日志文件位置（logs/ 已加入 .gitignore，不提交）---
LOG_DIRNAME = "logs"
LOG_FILENAME = "app.log"

# --- 费用估算：上游不返回单价，这里不硬编码任何价格 ---
# 想显示费用估算时，在环境变量 / Streamlit Secrets 里配
# PRICE_PER_1K_TOKENS_USD（美元 / 1000 tokens），否则只显示 token 数，
# 费用一栏写“未配置单价”。不编造价格。
