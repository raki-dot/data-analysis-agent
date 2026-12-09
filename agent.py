"""ReAct 主循环：手写，不用 LangChain 黑盒，面试时能逐行讲清。

流程（每一步）：
  Thought -> Action -> Action Input -> Observation
  拿到 Observation 后进入下一步，直到规划器给出 final_answer。

防死循环（面试常问的点）：
  1. 最多跑 MAX_STEPS = 8 步，超了就停（2026-12-09 从 5 改到 8：
     真 LLM 有时会先探一次表结构再汇总，5 步不够走到 final_answer）；
  2. 同一个（工具，入参）重复出现算一次“卡住”，触发重规划，最多重规划 3 次；
  3. 超过重规划次数就直接按已有 Observation 给结论，不再循环。

收尾规则（2026-12-09 加深）：步数跑满还没收尾时，不直接说“没有拿到足够
的信息”——先看最后一次数据类 Observation 里有没有已拿到的数字/表格，
有就用它拼最终答案并注明是按已有结果收尾；只有确实一次有效数据都没拿到
时才说无法给出结论。chart 的“图表已保存”提示不算数据。

Trace：每一步的 Thought / Action / Action Input / Observation 都以 JSON
写进 output/trace.jsonl（每行一个 JSON，不含任何 Key），方便复盘和面试时
拿出来证明“Agent 是这样一步步跑的”。每次运行覆盖写一个新文件。

Human-in-the-loop：导出报告属于写操作，在 app.py 里导出前先问用户确认，
agent.py 本身不写文件（除了 trace 日志和 chart 工具的出图）。
"""
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from config import MAX_REPLANS, MAX_STEPS
from llm import DemoPlanner, UpstreamBusyError, build_planner
from logging_utils import build_record, log_run
from tools import TOOL_FUNCS, TOOLS, validate_tool_args

BASE = Path(__file__).resolve().parent
TRACE_PATH = BASE / "output" / "trace.jsonl"

_MAX_OBS_CHARS = 4000  # trace 里单条 Observation 最多保留这么多字符


def _final_from_obs(planner, question: str) -> str:
    """Demo 模式收尾：按问题类型，用最后一次数据 Observation 拼最终答案。"""
    # 优先用数据类 Observation（chart 的“已保存”提示不算数据）。
    # LLMPlanner.observe 也会维护 _data_obs / _last_obs（见 llm.py），
    # 拿不到时再从 history 里取最后一条 Observation。
    obs = getattr(planner, "_data_obs", "") or getattr(planner, "_last_obs", "")
    if not obs:
        history = getattr(planner, "history", []) or []
        if history:
            obs = history[-1].removeprefix("Observation: ")
    if isinstance(planner, DemoPlanner) and planner.kind == "rag":
        return f"根据业务文档：\n{obs}\n\n（以上结论来自 docs/business.md 的检索结果，未编造。）"
    if isinstance(planner, DemoPlanner) and planner.kind == "trend":
        return f"月度销售额趋势如下（UCI Online Retail II 真实数据，金额为英镑 £）：\n{obs}\n图表已保存到 output/chart.png。"
    if isinstance(planner, DemoPlanner):
        return f"按品类汇总的销售额如下（UCI Online Retail II 真实数据，金额为英镑 £）：\n{obs}\n图表已保存到 output/chart.png。"
    # 真 LLM 模式：LLM 自己给了 final_answer，一般走不到这里；走到这里说明
    # 循环被防死循环机制打断，按已有 Observation 收尾。只要最后一次数据
    # Observation 里有内容（比如月度汇总表），就用它给结论，不要说“没有信息”；
    # 只有确实一次有效数据都没拿到时，才说无法给出结论。
    if obs and not obs.startswith("参数校验失败") and not obs.startswith("工具执行失败"):
        return f"根据已有工具结果：\n{obs}\n（已达步数 / 重规划上限，按已有结果收尾，未编造新数字。）"
    return "没有拿到足够的信息，无法给出结论。"


def _is_data_obs(obs: str) -> bool:
    """判断一条 Observation 是不是“数据类”结果（可用来拼最终答案）。

    chart 的“图表已保存”提示、参数校验失败、工具执行失败都不算数据。
    """
    if not obs:
        return False
    return not (
        obs.startswith("图表已保存")
        or obs.startswith("参数校验失败")
        or obs.startswith("工具执行失败")
        or obs.startswith("重复步骤")
    )


def _write_trace(records) -> None:
    """把 trace 记录写进 output/trace.jsonl（覆盖写，不含 Key）。"""
    TRACE_PATH.parent.mkdir(exist_ok=True)
    with TRACE_PATH.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def run(question: str, demo: bool = False, write_trace: bool = True) -> str:
    """跑一次 ReAct，返回最终答案。中间过程直接打印，并写 trace.jsonl。

    write_trace=False 时不写共享的 output/trace.jsonl（Streamlit 模式用，
    trace 只留在调用方自己的会话里，见 run_with_meta 返回的 meta["trace"]）。
    上游繁忙（429/502/503）时抛 UpstreamBusyError，调用方给友好提示并
    提供“改用演示模式重试”，而不是悄悄收尾。
    """
    answer, _meta = run_with_meta(question, demo=demo, write_trace=write_trace)
    return answer


def run_with_meta(question: str, demo: bool = False,
                  write_trace: bool = True) -> tuple[str, dict]:
    """跑一次 ReAct，返回 (最终答案, meta)。

    meta 字段：steps（跑了几步）、tools_used（按顺序去重的工具名）、
    latency_ms、provider、model、usage（LLM 返回的 usage 字段，可能为空）、
    success、error、trace（内存里的 trace 记录列表，与写文件的内
    容一致）。每次运行都会往 logs/app.log 写一条结构化 JSON 日志
    （写失败也不影响主流程）。
    """
    planner = build_planner(question, demo)
    is_demo = isinstance(planner, DemoPlanner)
    provider = getattr(planner, "provider", "demo")
    model = getattr(planner, "model", "rule-planner")
    print(f"问题：{question}")
    print(f"规划器：{'DemoPlanner（无 Key 演示，不是真 LLM 推理）' if is_demo else 'LLMPlanner（真 LLM Function Calling）'}")
    print("-" * 40)

    trace = []
    tools_used: list[str] = []
    seen = set()       # 已执行过的（工具，入参），用于发现重复
    replans = 0
    last_obs = ""
    final_answer = ""
    error: str | None = None
    busy_exc: UpstreamBusyError | None = None
    steps_run = 0
    started = time.monotonic()

    for step_no in range(1, MAX_STEPS + 1):
        steps_run = step_no
        try:
            step = planner.next_step(question)
        except UpstreamBusyError as e:
            # 上游繁忙：记一条 trace，循环外写日志，然后把原始异常往上抛
            # （调用方给友好提示 + 提供“改用演示模式重试”）。
            error = f"上游服务繁忙（HTTP {e.status_code}）"
            busy_exc = e
            trace.append({"step": step_no, "error": error,
                          "timestamp": datetime.now(timezone.utc).isoformat()})
            break
        except Exception as e:  # noqa: BLE001 - 规划器出错也按 Observation 处理，不崩
            print(f"Step {step_no} 规划失败：{e}")
            trace.append({"step": step_no, "error": f"规划失败：{e}",
                          "timestamp": datetime.now(timezone.utc).isoformat()})
            break

        thought = step.get("thought", "")
        print(f"Thought：{thought}")
        if "final_answer" in step:
            # DemoPlanner 的 final_answer 是空占位，用 Observation 拼答案；
            # LLMPlanner 的 final_answer 是模型自己写的结论，直接用。
            final_answer = step["final_answer"] or _final_from_obs(planner, question)
            print(f"Final Answer：{final_answer}")
            trace.append({"step": step_no, "thought": thought, "final_answer": final_answer,
                          "timestamp": datetime.now(timezone.utc).isoformat()})
            break

        action = step.get("action", "")
        args = step.get("action_input", {}) if isinstance(step.get("action_input"), dict) else {}
        print(f"Action：{action}")
        print(f"Action Input：{args}")

        # 参数校验失败 -> 当作 Observation 反馈给规划器，让 LLM 纠错重试，
        # 不直接执行工具，也不算一次成功的工具调用。
        err = validate_tool_args(action, args) if action in TOOLS else f"未知工具 {action}，可用工具：{', '.join(TOOLS)}"
        if err:
            last_obs = f"参数校验失败：{err}，请按 JSON Schema 修正后重试。"
            print(f"Observation：\n{last_obs}")
            print("-" * 40)
            trace.append({"step": step_no, "thought": thought, "action": action,
                          "action_input": args, "observation": last_obs,
                          "timestamp": datetime.now(timezone.utc).isoformat()})
            planner.observe(last_obs)
            continue

        # 防死循环：重复步骤 -> 记一次重规划
        key = (action, json.dumps(args, ensure_ascii=False, sort_keys=True))
        if key in seen:
            replans += 1
            print(f"提示：检测到重复步骤，重规划第 {replans} 次（最多 {MAX_REPLANS} 次）。")
            trace.append({"step": step_no, "thought": thought, "action": action,
                          "action_input": args, "observation": "重复步骤，触发重规划",
                          "replan": replans,
                          "timestamp": datetime.now(timezone.utc).isoformat()})
            if replans > MAX_REPLANS:
                print("已超过重规划上限，停止循环，按已有结果给结论。")
                break
            planner.observe("提示：上一步与之前某步重复，请换一个工具或换一个入参，不要重复。")
            continue
        seen.add(key)

        try:
            last_obs = TOOL_FUNCS[action](args)
            if action not in tools_used:
                tools_used.append(action)
        except Exception as e:  # noqa: BLE001
            last_obs = f"工具执行失败：{e}"
        print(f"Observation：\n{last_obs}")
        print("-" * 40)
        trace.append({"step": step_no, "thought": thought, "action": action,
                      "action_input": args,
                      "observation": last_obs[:_MAX_OBS_CHARS],
                      "timestamp": datetime.now(timezone.utc).isoformat()})
        planner.observe(last_obs)
        # 给收尾留一条数据：不管规划器是哪种，agent 层都记下最后一次
        # 数据类 Observation，步数跑满时 _final_from_obs 能用它拼答案。
        if _is_data_obs(last_obs):
            planner._data_obs = last_obs
        planner._last_obs = last_obs
    else:
        # for 循环跑满 8 步还没收尾
        print(f"提示：已达最大步数 {MAX_STEPS} 步，停止循环。")

    if not final_answer and error is None:
        final_answer = _final_from_obs(planner, question) if last_obs else "没有拿到足够的信息，无法给出结论。"
        print(f"Final Answer：{final_answer}")
        trace.append({"step": "final", "final_answer": final_answer,
                      "timestamp": datetime.now(timezone.utc).isoformat()})

    latency_ms = (time.monotonic() - started) * 1000
    usage = getattr(planner, "last_usage", {}) or {}
    meta = {
        "steps": steps_run,
        "tools_used": tools_used,
        "latency_ms": round(latency_ms, 1),
        "provider": provider,
        "model": model,
        "usage": usage,
        "success": error is None and bool(final_answer),
        "error": error,
        "trace": trace,
    }
    # 结构化日志：写失败也不影响主流程（log_run 内部吞 OSError）。
    log_run(build_record(question, tools_used, steps_run, latency_ms,
                         provider, model, usage, meta["success"], error))
    if write_trace:
        _write_trace(trace)
        print(f"Trace 已写入：{TRACE_PATH}")
    if busy_exc is not None:
        # 上游繁忙：日志已写，trace 已落盘（CLI 模式），把原始异常
        # （带真实状态码）抛给调用方处理回退。
        raise busy_exc
    return final_answer, meta
