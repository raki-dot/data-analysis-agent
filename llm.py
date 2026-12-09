"""LLM 层：两种规划器，二选一。

1. LLMPlanner（真 LLM 版）：有 Key 时调 OpenAI 兼容接口的 /chat/completions，
   只用标准库 urllib，不装额外 SDK。把 TOOLS 的 JSON Schema 发给模型，
   要求模型只返回一个 JSON：
     {"thought": "...", "action": "工具名", "action_input": {...}}
   或收尾时：
     {"thought": "...", "final_answer": "..."}
   解析失败 / 未知工具 / 参数不合 Schema 时，最多纠错重试 2 次，
   再不行就按已有 Observation 安全收尾，绝不崩溃。
   支持四家 OpenAI 兼容服务（按环境变量选一家，优先级见 _resolve_provider）：
     - Odyfree：ODYFREE_API_KEY，默认 base https://odyfree.spinsnow.fun/v1，
       默认模型 gemini-4-hydrogen-原生1M支持工具（2026-12-09 实测可用，
       /v1/chat/completions 返回正常 JSON，可做 Function Calling）
     - Apihub：APIHUB_API_KEY，默认 base https://apihub.sinyinovo.qzz.io/v1，
       默认模型 deepseek-v4.1-flash（也可用 glm-5.3-flash）
     - OpenAI：OPENAI_API_KEY，默认 base https://api.openai.com/v1，
       默认模型 gpt-4o-mini
     - Gemini：GEMINI_API_KEY，走 Gemini 的 OpenAI 兼容端点，
       默认 base https://generativelanguage.googleapis.com/v1beta/openai，
       默认模型 gemini-2.5-flash
   Key 只从环境变量 / .env 读，绝不写进代码、日志、trace 文件。
   Apihub 经过 Cloudflare，必须带 User-Agent: curl/8.5.0，否则会被 403（error 1010）
   拦截；所有请求都禁用重定向。

2. DemoPlanner：没 Key 时的关键词规划器，仅作 --demo 演示用，
   不是真的 LLM 推理。保证 `python app.py ... --demo` 不用联网、不用 Key
   也能跑通全流程，照样输出 Thought / Action / Observation。
   README 和面试笔记里都要老实说明这一点，不要把它说成真 LLM。
"""
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from config import MAX_TOKENS, UPSTREAM_BUSY_CODES

# 工具定义在 tools.py，llm.py 只读它的 Schema，不反向依赖 agent.py。
# 为避免循环导入（tools 不依赖 llm），这里直接 import 是安全的。
from tools import TOOLS, validate_tool_args


class UpstreamBusyError(RuntimeError):
    """上游 LLM 服务繁忙（429/502/503）：可重试、不是配置错。

    与普通 RuntimeError 的区别：调用方（agent.py / app_streamlit.py）
    收到这个异常时，给用户看“上游服务繁忙，请稍后重试”，并提供
    “改用演示模式重试”；其他错误（401/403/530 等）走原来的安全收尾。
    """

    def __init__(self, status_code: int, detail: str = "") -> None:
        self.status_code = status_code
        super().__init__(f"LLM 接口 HTTP {status_code}：{detail or '上游服务繁忙'}"[:300])

SYSTEM_PROMPT_TEMPLATE = """你是一个数据分析 Agent，用 ReAct 方式工作。
每一步只输出一个 JSON，不要输出其他文字、不要用 Markdown 代码块包裹：
{{"thought": "这一步为什么这样做", "action": "工具名", "action_input": {{...}}}}
想好最终答案时输出：
{{"thought": "已有足够信息", "final_answer": "给用户的结论"}}

可用工具（JSON Schema，照抄工具名和参数名）：
{tools_json}

规则：
- 不要编数字，只能用工具返回的结果；需要画图时先拿到数据再调 chart。
- action 只能是上面列出的工具名之一，action_input 必须符合对应 Schema。
- 不知道就调工具查，不要猜。
- 省步骤（重要）：品类/趋势问题直接调 pandas_analyze，一次拿完整汇总
  ——问哪个品类卖得最好用 mode="by_category"，问月度趋势用 mode="monthly_trend"；
  不要先用 sql_query 探表结构、不要查文件是否存在、不要抽样看几行。
  业务规则问题直接调 rag_search_v2，不要先调别的工具。
- 拿到完整表格后下一步就给 final_answer，不要再跑验证查询；只有某个数字
  明显不对（比如为 0、为负、和问题对不上）时才可以再查一次。
  画图是可选的：时间不够就先给结论，不要为了画图耗掉剩余步数。
"""

MAX_LLM_RETRIES = 2  # 解析/校验失败后的纠错重试次数（不含第一次调用）


def _load_dotenv() -> None:
    """读项目根目录的 .env，只补没有的环境变量，绝不覆盖已有值，也不打印 Key。"""
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value:
            os.environ.setdefault(key, value)


def _resolve_provider():
    """按环境变量选一家服务商，返回 (provider, api_key, base_url, model)。

    优先级：ODYFREE > APIHUB > OPENAI > GEMINI。只在调用方有 Key 时才被调用，
    没 Key 的情况由 build_planner 提前走 DemoPlanner，不会进到这里。
    """
    _load_dotenv()
    if os.environ.get("ODYFREE_API_KEY"):
        return (
            "odyfree",
            os.environ["ODYFREE_API_KEY"],
            os.environ.get("ODYFREE_BASE_URL", "https://odyfree.spinsnow.fun/v1").rstrip("/"),
            os.environ.get("ODYFREE_MODEL", "gemini-4-hydrogen-原生1M支持工具"),
        )
    if os.environ.get("APIHUB_API_KEY"):
        return (
            "apihub",
            os.environ["APIHUB_API_KEY"],
            os.environ.get("APIHUB_BASE_URL", "https://apihub.sinyinovo.qzz.io/v1").rstrip("/"),
            os.environ.get("APIHUB_MODEL", "deepseek-v4.1-flash"),
        )
    if os.environ.get("OPENAI_API_KEY"):
        return (
            "openai",
            os.environ["OPENAI_API_KEY"],
            os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
        )
    # GEMINI_API_KEY
    return (
        "gemini",
        os.environ.get("GEMINI_API_KEY", ""),
        os.environ.get("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/"),
        os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
    )


def _strip_fences(text: str) -> str:
    """去掉模型可能包的 ```json ... ``` 外壳，再取第一个 {...} 块。"""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return text[start : end + 1]
    return text


def parse_and_validate(raw_text: str):
    """解析并校验模型返回的原始文本。

    返回 (step_dict 或 None, error_str 或 None)。
    step_dict 一定是 {"thought": str, "action": str, "action_input": dict}
    或 {"thought": str, "final_answer": str} 其中之一。
    这个函数是纯函数，不联网，专供 tests/test_llm_parsing.py 做 mock 测试。
    """
    if not raw_text or not raw_text.strip():
        return None, "模型返回为空"
    try:
        step = json.loads(_strip_fences(raw_text))
    except json.JSONDecodeError as e:
        return None, f"返回不是合法 JSON：{e}"
    if not isinstance(step, dict):
        return None, "返回的 JSON 不是对象"
    thought = step.get("thought")
    if not isinstance(thought, str) or not thought.strip():
        return None, "缺少 thought 字段（必须是非空字符串）"
    if "final_answer" in step:
        if not isinstance(step["final_answer"], str):
            return None, "final_answer 必须是字符串"
        return {"thought": thought, "final_answer": step["final_answer"]}, None
    action = step.get("action")
    action_input = step.get("action_input")
    if not isinstance(action, str) or not action:
        return None, "缺少 action 字段"
    if action not in TOOLS:
        return None, f"未知工具 {action}，可用工具：{', '.join(TOOLS)}"
    if not isinstance(action_input, dict):
        return None, "action_input 必须是对象"
    err = validate_tool_args(action, action_input)
    if err:
        return None, f"参数校验失败：{err}"
    return {"thought": thought, "action": action, "action_input": action_input}, None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """禁用重定向：Apihub 等服务的认证请求不应该被重定向带走 Key。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class LLMPlanner:
    """调 OpenAI 兼容接口的真 LLM 规划器。"""

    def __init__(self, api_key=None, base_url=None, model=None, provider=None) -> None:
        # 测试时可显式传入假 Key / 假地址，不用碰真实环境变量；
        # 正常运行时全部从环境变量 / .env 解析。
        if api_key is not None:
            self.provider = provider or "test"
            self.api_key = api_key
            self.base_url = (base_url or "https://example.invalid/v1").rstrip("/")
            self.model = model or "test-model"
        else:
            self.provider, self.api_key, self.base_url, self.model = _resolve_provider()
        self.system_prompt = SYSTEM_PROMPT_TEMPLATE.format(
            tools_json=json.dumps(TOOLS, ensure_ascii=False, indent=2)
        )
        self.history = []  # 每步的 Observation 文本，供下一轮做上下文
        self._last_obs = ""  # 最后一次 Observation（任何类型）
        self._data_obs = ""  # 最后一次数据类 Observation（收尾拼答案用）
        self.last_usage: dict = {}  # 最近一次 LLM 调用返回的 usage 字段（可能为空）

    def _post(self, messages) -> str:
        """一次 /chat/completions 调用，返回模型输出的 content 文本。

        只用 urllib；带 User-Agent: curl/8.5.0（Apihub Cloudflare 要求）；
        禁用重定向；不把 Key 写进任何日志。
        """
        body = json.dumps(
            {"model": self.model, "messages": messages, "temperature": 0,
             "max_tokens": MAX_TOKENS}
        ).encode()
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                "User-Agent": "curl/8.5.0",
                "Accept": "application/json",
            },
        )
        opener = urllib.request.build_opener(_NoRedirect())
        try:
            with opener.open(req, timeout=60) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as e:
            # 401/403/530 等：只报状态码和原因，不报 Key、不重试整个流程
            detail = ""
            try:
                detail = e.read().decode(errors="ignore")[:300]
            except Exception:
                pass
            if e.code in UPSTREAM_BUSY_CODES:
                # 429/502/503：上游繁忙，抛专用异常，让调用方给友好提示 +
                # 提供“改用演示模式重试”，而不是当成普通失败收尾。
                raise UpstreamBusyError(e.code, detail or e.reason) from e
            raise RuntimeError(f"LLM 接口 HTTP {e.code}：{detail or e.reason}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"LLM 接口网络错误：{e.reason}") from e
        # 记下用量（上游不返回时就是 {}，调用方显示 "usage not returned"）。
        # 只存 token 数字，不存任何 Key 或正文。
        usage = data.get("usage")
        self.last_usage = usage if isinstance(usage, dict) else {}
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as e:
            raise RuntimeError(f"LLM 接口返回结构异常：{e}") from e

    def _safe_final_answer(self) -> str:
        """纠错重试耗尽后的安全收尾：只用已有 Observation，不编新结论。"""
        if not self.history:
            return "没有拿到足够的信息，无法给出结论。"
        last = self.history[-1]
        return f"根据已有工具结果：\n{last}\n（LLM 返回多次无效，已按已有结果收尾，未编造新数字。）"

    def next_step(self, question: str) -> dict:
        """调 LLM 拿下一步，带纠错重试。返回解析校验通过的 step 字典。"""
        messages = [{"role": "system", "content": self.system_prompt}]
        messages.append({"role": "user", "content": question})
        for h in self.history:
            messages.append({"role": "user", "content": h})

        last_error = ""
        # 第 1 次调用 + 最多 2 次纠错重试
        for attempt in range(MAX_LLM_RETRIES + 1):
            try:
                raw = self._post(messages)
            except UpstreamBusyError:
                # 上游繁忙（429/502/503）：不吞掉、不安全收尾，直接往上抛，
                # 让调用方给友好提示并提供“改用演示模式重试”。
                raise
            except RuntimeError as e:
                # 接口本身失败（401/530/断网等）：不无限重试，直接安全收尾
                return {
                    "thought": f"LLM 接口调用失败（{e}），按已有结果收尾。",
                    "final_answer": self._safe_final_answer(),
                }
            step, err = parse_and_validate(raw)
            if err is None:
                return step
            last_error = err
            if attempt >= MAX_LLM_RETRIES:
                break
            # 纠错提示：把错误原因告诉模型，让它只重发修正后的 JSON
            messages.append({"role": "assistant", "content": raw})
            messages.append(
                {
                    "role": "user",
                    "content": f"上一步返回无效：{err}。请只返回修正后的 JSON，不要解释，不要加其他文字。",
                }
            )
        return {
            "thought": f"LLM 返回多次无效（最后一次错误：{last_error}），按已有结果收尾。",
            "final_answer": self._safe_final_answer(),
        }

    def observe(self, observation: str) -> None:
        self.history.append(f"Observation: {observation}")
        # 记下最后一次数据类 Observation，供 agent.py 步数跑满时收尾用。
        # chart 的“图表已保存”提示不是数据，不覆盖 _data_obs。
        self._last_obs = observation
        if not observation.startswith("图表已保存"):
            self._data_obs = observation


class DemoPlanner:
    """没 Key 时的关键词规划器：仅作 --demo 演示用，不是真的 LLM 推理。

    按问题关键词定一个固定步骤表。README / 面试笔记里必须老实说明这一点。
    """

    def __init__(self, question: str) -> None:
        q = question
        if any(k in q for k in ("退货", "规则", "政策", "促销")):
            self.steps = [
                {"thought": "用户问的是业务规则，先用 rag_search 查业务文档。",
                 "action": "rag_search", "action_input": {"query": "退货"}},
                {"thought": "已有业务规则，可以给出最终答案。",
                 "final_answer": ""},  # final_answer 在 agent 层用 Observation 拼出来
            ]
            self._kind = "rag"
        elif any(k in q for k in ("趋势", "月", "最近", "变化")):
            self.steps = [
                {"thought": "用户问销售额趋势，先用 pandas_analyze 按月汇总。",
                 "action": "pandas_analyze", "action_input": {"mode": "monthly_trend"}},
                {"thought": "已有月度数据，画折线图更直观。",
                 "action": "chart", "action_input": {"labels": [], "values": [], "kind": "line", "title": "Monthly Sales Trend"}},
                {"thought": "已有趋势数据和图表，可以给出最终答案。", "final_answer": ""},
            ]
            self._kind = "trend"
        else:  # 默认：哪个品类卖得最好
            self.steps = [
                {"thought": "用户问哪个品类卖得最好，先用 pandas_analyze 按品类汇总销售额。",
                 "action": "pandas_analyze", "action_input": {"mode": "by_category"}},
                {"thought": "已有品类汇总，画柱状图更直观。",
                 "action": "chart", "action_input": {"labels": [], "values": [], "kind": "bar", "title": "Sales by Category"}},
                {"thought": "已有趋势数据和图表，可以给出最终答案。", "final_answer": ""},
            ]
            self._kind = "category"
        self._idx = 0
        self._last_obs = ""
        self._data_obs = ""  # 最后一次“数据类” Observation，chart 的提示不覆盖它

    def next_step(self, question: str) -> dict:
        step = self.steps[self._idx]
        self._idx += 1
        # chart 那一步需要用上一步的 Observation 填 labels / values
        if step.get("action") == "chart" and self._data_obs:
            step = dict(step)
            step["action_input"] = dict(step["action_input"])
            labels, values = _parse_table(self._data_obs)
            step["action_input"]["labels"] = labels
            step["action_input"]["values"] = values
        return step

    def observe(self, observation: str) -> None:
        self._last_obs = observation
        # chart 的“已保存”提示不是数据，不覆盖 _data_obs
        if not observation.startswith("图表已保存"):
            self._data_obs = observation

    @property
    def kind(self) -> str:
        return self._kind


def _parse_table(text: str):
    """从 pandas_analyze 返回的文本表格里解析（标签，销售额）。

    表格有两种：两列（月份，销售额）或三列（品类，销售额，订单数），
    销售额都是第 2 列，不能取最后一列。
    """
    labels, values = [], []
    lines = [ln for ln in text.splitlines() if ln.strip()]
    for ln in lines[1:]:  # 跳过表头
        parts = ln.split()
        if len(parts) < 2:
            continue
        # 从右往左解析：销售额是倒数第 2 列（2 列的表是最后一列），
        # 标签是前面的所有词拼起来，这样 "Home Decor" / "Kitchen & Dining"
        # 这类多词品类名才不会被截断。旧的 parts[1] 写法只对单字品类有效。
        try:
            # 3 列表（品类，销售额，订单数）：销售额是倒数第 2 个
            # 2 列表（月份，销售额）：销售额是最后一个
            if len(parts) >= 3:
                try:
                    float(parts[-2])
                    value = float(parts[-2])
                    label = " ".join(parts[:-2])
                except ValueError:
                    value = float(parts[-1])
                    label = " ".join(parts[:-1])
            else:
                value = float(parts[-1])
                label = parts[0]
            values.append(value)
            labels.append(label)
        except ValueError:
            continue
    return labels, values


def build_planner(question: str, demo: bool):
    """按环境选规划器：--demo 或没 Key 就用 DemoPlanner，否则用 LLMPlanner。"""
    _load_dotenv()
    has_key = bool(
        os.environ.get("ODYFREE_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("APIHUB_API_KEY")
    )
    if demo or not has_key:
        return DemoPlanner(question)
    return LLMPlanner()
