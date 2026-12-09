"""生产加固的纯函数 / 小类：鉴权、速率限制、会话配额、用量展示、上游错误识别。

全部是纯逻辑，不依赖 Streamlit（方便单测）；app_streamlit.py 只负责
把 st.secrets / 环境变量 / st.session_state 传进来。

安全边界（写在代码里，免得以后有人误会）：
- 这只是“一把共享密码”的简单门禁，不是 OAuth、不是多租户、不是账号体系；
  知道密码的人看到的是同一个演示数据，没有按用户隔离的数据库；
- 密码只从 Streamlit Secrets 或环境变量 APP_PASSWORD 读，绝不写进代码；
- 密码比较用 hmac.compare_digest（防时序攻击的常规做法）；
- trace / 历史只放在各会话自己的 st.session_state 里，不写共享文件。
"""
import hmac
import time

from config import RATE_LIMIT_SECONDS, get_max_questions_per_session

UPSTREAM_BUSY_MESSAGE = "上游服务繁忙，请稍后重试"


# ---------- 鉴权 ----------

def resolve_app_password(env: dict, secrets: dict | None) -> str | None:
    """决定本次运行的访问密码：Secrets 优先，其次环境变量，都没有返回 None。

    env/secrets 由调用方传入（app_streamlit 里 secrets 是 dict(st.secrets)，
    读不到时传 None）。这里不直接读 st.secrets，方便单测。
    """
    if secrets:
        value = secrets.get("APP_PASSWORD")
        if isinstance(value, str) and value.strip():
            return value.strip()
    value = env.get("APP_PASSWORD")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def check_password(candidate: str, expected: str) -> bool:
    """校验密码（常数时间比较）。任一为空直接返回 False。"""
    if not candidate or not expected:
        return False
    return hmac.compare_digest(candidate, expected)


# ---------- 速率限制（每会话 1 次 LLM 调用 / 5 秒）----------

class RateLimiter:
    """极简令牌桶（单间隔版）：两次允许调用之间至少间隔 interval 秒。

    状态由调用方存在 st.session_state 里（每会话一份，互不干扰）。
    """

    def __init__(self, interval_seconds: float = RATE_LIMIT_SECONDS) -> None:
        self.interval = float(interval_seconds)
        self.last_allowed_ts: float | None = None

    def allow(self, now: float | None = None) -> bool:
        """现在能不能调 LLM？能就记下时间并返回 True，否则返回 False。"""
        now = time.monotonic() if now is None else now
        if self.last_allowed_ts is None or now - self.last_allowed_ts >= self.interval:
            self.last_allowed_ts = now
            return True
        return False

    def wait_seconds(self, now: float | None = None) -> float:
        """还差几秒才能调（allow() 返回 False 时给用户看）。"""
        now = time.monotonic() if now is None else now
        if self.last_allowed_ts is None:
            return 0.0
        return max(0.0, self.interval - (now - self.last_allowed_ts))


# ---------- 每会话问题配额 ----------

class SessionQuota:
    """每会话最多问 N 个问题（默认 20，可配）。超了就提示，不再调用。"""

    def __init__(self, limit: int | None = None) -> None:
        self.limit = limit if limit else get_max_questions_per_session()
        self.used = 0

    def allow(self) -> bool:
        """还有额度就 +1 并返回 True，否则返回 False。"""
        if self.used >= self.limit:
            return False
        self.used += 1
        return True

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)


# ---------- 用量 / 费用展示 ----------

def format_usage(usage) -> str:
    """把 LLM 返回的 usage 字段翻成一句人话；没返回就老实说没返回。"""
    if not isinstance(usage, dict) or not usage:
        return "usage not returned（上游未返回用量）"
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    total = usage.get("total_tokens")
    parts = []
    if prompt is not None:
        parts.append(f"输入 {prompt}")
    if completion is not None:
        parts.append(f"输出 {completion}")
    if total is not None:
        parts.append(f"总计 {total}")
    if not parts:
        return "usage not returned（上游未返回用量）"
    return "Tokens：" + " / ".join(parts)


def estimate_cost_text(usage, price_per_1k_usd) -> str:
    """费用估算：只有配了单价（PRICE_PER_1K_TOKENS_USD）才算，否则明说算不了。

    不硬编码任何价格——不同服务商、不同模型的价目不一样，写死就是编数字。
    """
    if not isinstance(usage, dict):
        return "未配置单价，无法估算费用"
    total = usage.get("total_tokens")
    if not isinstance(total, int):
        return "usage not returned，无法估算费用"
    try:
        price = float(price_per_1k_usd) if price_per_1k_usd is not None else None
    except (TypeError, ValueError):
        price = None
    if price is None or price < 0:
        return "未配置单价，无法估算费用"
    return f"约 ${total / 1000 * price:.4f}（估算，按配置单价 ${price}/1k tokens）"


# ---------- 上游“繁忙”错误识别 ----------

def is_upstream_busy(exc: BaseException) -> bool:
    """判断一个异常是不是上游 429/502/503（可重试的繁忙，不是配置错）。"""
    # llm.UpstreamBusyError 是 RuntimeError 的子类，这里按类型判断最准；
    # 兜底再看一眼消息里的状态码，兼容手工构造的 RuntimeError。
    from llm import UpstreamBusyError

    if isinstance(exc, UpstreamBusyError):
        return True
    msg = str(exc)
    return any(code in msg for code in ("HTTP 429", "HTTP 502", "HTTP 503"))
