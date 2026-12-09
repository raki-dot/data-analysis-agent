"""评估脚本：检索 recall@3 + 端到端 Agent（--demo 模式）。

用法：
    python eval/run_eval.py            # 在项目根目录运行
    python eval/run_eval.py --top-k 3  # 检索取 Top K（默认 3）

输出：
    eval/eval_results.json   逐题明细 + 汇总数字（机器可读）
    eval/eval.md             同样数字的文字版报告

说明：
- 检索题：调 rag.search()，recall@3 = expected_doc 出现在 Top 3 来源里的题数 / 总题数；
  关键词命中 = 任一 expected_keywords 出现在 Top 3 文本里的题数 / 总题数。
- 端到端题：调 agent.run(question, demo=True)，不联网、不用 Key；
  工具调用准确率 = trace.jsonl 里出现 expected_tool 的题数 / 总题数；
  端到端通过率 = 答案包含 expected_answer_contains 的题数 / 总题数。
- LLM 模式：只有环境变量里有 Key（ODYFREE / APIHUB / OPENAI / GEMINI 任一）
  才跑，否则跳过、不算失败、不影响通过率。
- 这里的数字全部是本次实测跑出来的，不许手写编造。
"""
import argparse
import io
import json
import os
import sys
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import rag  # noqa: E402
from agent import TRACE_PATH, run as agent_run  # noqa: E402

EVAL_DIR = BASE / "eval"
QUESTIONS_PATH = EVAL_DIR / "questions.json"

LLM_ENV_KEYS = ("ODYFREE_API_KEY", "APIHUB_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")


def _load_questions() -> dict:
    return json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))


def run_retrieval(questions: list[dict], top_k: int) -> list[dict]:
    """检索题：recall@3 + 关键词命中。"""
    results = []
    for q in questions:
        hits = rag.search(q["question"], top_k=top_k)
        sources = [h["source"] for h in hits]
        top_text = "\n".join(h["text"] for h in hits)
        doc_hit = q["expected_doc"] in sources
        kw_hit = any(kw in top_text for kw in q["expected_keywords"])
        results.append({
            "id": q["id"],
            "question": q["question"],
            "expected_doc": q["expected_doc"],
            "top_sources": sources,
            "top_scores": [h["score"] for h in hits],
            "top_methods": [h.get("method", "?") for h in hits],
            "doc_hit@3": doc_hit,
            "keyword_hit": kw_hit,
            "pass": doc_hit and kw_hit,
        })
    return results


def run_end_to_end(questions: list[dict]) -> list[dict]:
    """端到端题：--demo 模式跑 agent.run，检查 trace 里的工具和最终答案。"""
    results = []
    for q in questions:
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                final_answer = agent_run(q["question"], demo=True)
        except Exception as e:  # noqa: BLE001 - 单题失败记下来，不让整个评估崩掉
            results.append({
                "id": q["id"], "question": q["question"],
                "expected_tool": q["expected_tool"],
                "expected_answer_contains": q["expected_answer_contains"],
                "tools_called": [], "tool_hit": False,
                "answer_hit": False, "pass": False, "error": str(e),
            })
            continue
        tools_called = []
        if TRACE_PATH.exists():
            for line in TRACE_PATH.read_text(encoding="utf-8").splitlines():
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if rec.get("action"):
                    tools_called.append(rec["action"])
        tool_hit = q["expected_tool"] in tools_called
        answer_hit = q["expected_answer_contains"] in (final_answer or "")
        results.append({
            "id": q["id"],
            "question": q["question"],
            "expected_tool": q["expected_tool"],
            "expected_answer_contains": q["expected_answer_contains"],
            "tools_called": tools_called,
            "tool_hit": tool_hit,
            "answer_hit": answer_hit,
            "pass": tool_hit and answer_hit,
            "final_answer": (final_answer or "")[:500],
        })
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="数据分析 Agent 评估：检索 + 端到端（demo）")
    parser.add_argument("--top-k", type=int, default=3, help="检索 Top K（默认 3）")
    args = parser.parse_args()

    questions = _load_questions()
    retrieval_qs = questions["retrieval"]
    e2e_qs = questions["end_to_end"]

    print(f"检索题 {len(retrieval_qs)} 道，端到端题 {len(e2e_qs)} 道")
    retrieval = run_retrieval(retrieval_qs, top_k=args.top_k)
    print("检索完成，开始端到端（demo 模式）……")
    e2e = run_end_to_end(e2e_qs)

    n_ret = len(retrieval)
    recall3 = sum(r["doc_hit@3"] for r in retrieval) / n_ret if n_ret else 0.0
    kw_rate = sum(r["keyword_hit"] for r in retrieval) / n_ret if n_ret else 0.0
    n_e2e = len(e2e)
    tool_acc = sum(r["tool_hit"] for r in e2e) / n_e2e if n_e2e else 0.0
    e2e_rate = sum(r["pass"] for r in e2e) / n_e2e if n_e2e else 0.0

    llm_mode = "已跳过（环境变量里没有 LLM Key，不走真 LLM 模式）"
    if any(os.environ.get(k) for k in LLM_ENV_KEYS):
        llm_mode = "检测到 Key，但本评估只跑 --demo 模式，不测真 LLM（见 questions.json 说明）"

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "retrieval_method": rag.describe(),
        "retrieval": {
            "n": n_ret, "top_k": args.top_k,
            "recall@3": round(recall3, 4),
            "keyword_hit_rate": round(kw_rate, 4),
        },
        "end_to_end_demo": {
            "n": n_e2e,
            "tool_call_accuracy": round(tool_acc, 4),
            "pass_rate": round(e2e_rate, 4),
        },
        "llm_mode": llm_mode,
        "retrieval_details": retrieval,
        "end_to_end_details": e2e,
    }

    EVAL_DIR.mkdir(exist_ok=True)
    (EVAL_DIR / "eval_results.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    md = [
        "# 评估报告（实测数字）",
        "",
        f"生成时间：{summary['generated_at']}（UTC）",
        "",
        "## 汇总",
        "",
        f"- 检索 recall@3：{recall3:.0%}（{sum(r['doc_hit@3'] for r in retrieval)}/{n_ret}）",
        f"- 检索关键词命中率：{kw_rate:.0%}（{sum(r['keyword_hit'] for r in retrieval)}/{n_ret}）",
        f"- 端到端工具调用准确率：{tool_acc:.0%}（{sum(r['tool_hit'] for r in e2e)}/{n_e2e}）",
        f"- 端到端通过率：{e2e_rate:.0%}（{sum(r['pass'] for r in e2e)}/{n_e2e}）",
        f"- LLM 模式：{llm_mode}",
        f"- 检索方法：{rag.describe()}",
        "",
        "## 检索题明细",
        "",
        "| 题号 | 问题 | 期望文档 | Top 3 来源 | 文档命中 | 关键词命中 | 检索路 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in retrieval:
        md.append(f"| {r['id']} | {r['question']} | {r['expected_doc']} | "
                  f"{'、'.join(r['top_sources'])} | {'✅' if r['doc_hit@3'] else '❌'} | "
                  f"{'✅' if r['keyword_hit'] else '❌'} | "
                  f"{r['top_methods'][0] if r['top_methods'] else '-'} |")
    md += [
        "",
        "## 端到端题明细（--demo 模式）",
        "",
        "| 题号 | 问题 | 期望工具 | 实际调用的工具 | 工具命中 | 答案命中 |",
        "|---|---|---|---|---|---|",
    ]
    for r in e2e:
        md.append(f"| {r['id']} | {r['question']} | {r['expected_tool']} | "
                  f"{'、'.join(r['tools_called'])} | {'✅' if r['tool_hit'] else '❌'} | "
                  f"{'✅' if r['answer_hit'] else '❌'} |")
    md += [
        "",
        "## 说明",
        "",
        "- 检索用 rag.py 的混合分数，0.6 / 0.4 加权；实际生效的路见上面“检索方法”一行",
        "  （Embedding + FAISS 为主路，不可用时自动退回 TF-IDF + BM25，method 字段写明）。",
        "- 端到端跑的是 agent.run(demo=True)，DemoPlanner 是关键词规划器、不是真 LLM 推理；",
        "  rag 分支固定查“退货”，所以 E1–E3 只问退货类问题，促销类问题在 demo 下测不准。",
        "- sales.csv 当前为 UCI Online Retail II 10000 行数据（另一位协作者正在换大数据集），",
        "  字段仍为 date,category,product,quantity,amount,region；端到端期望答案只用与数据取值",
        "  无关的稳定字符串，避免因数据集切换而误判。",
        "",
    ]
    (EVAL_DIR / "eval.md").write_text("\n".join(md), encoding="utf-8")

    print(f"检索 recall@3：{recall3:.0%}，关键词命中率：{kw_rate:.0%}")
    print(f"端到端工具调用准确率：{tool_acc:.0%}，通过率：{e2e_rate:.0%}")
    print(f"结果已写入：{EVAL_DIR / 'eval_results.json'}、{EVAL_DIR / 'eval.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
