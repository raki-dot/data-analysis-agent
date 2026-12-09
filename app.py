"""命令行入口。

用法：
  python app.py "哪个品类卖得最好？" --demo        # 无 Key 演示
  python app.py "哪个品类卖得最好？"               # 有 Key 时走 LLM
  python app.py "哪个品类卖得最好？" --demo --yes  # 导出报告时不询问
  python app.py --health                          # 健康检查（不跑 Agent）

Human-in-the-loop：导出报告属于“写操作”，默认先问用户是否确认；
加 --yes 才自动确认，演示时用 --yes 方便跑通。
"""
import argparse
import json
import urllib.error
import urllib.request
from pathlib import Path

from agent import run
from llm import UpstreamBusyError, _load_dotenv, _resolve_provider
from rag import chunk_docs

BASE = Path(__file__).resolve().parent
DATA_PATH = BASE / "data" / "sales.csv"

_KEY_VARS = ("ODYFREE_API_KEY", "APIHUB_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")


def count_data_rows() -> int | None:
    """数 data/sales.csv 的实际数据行数（跳过 # 注释行和表头）。"""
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


def check_llm() -> str:
    """LLM 可达性（轻量，不花 token）：没 Key 就说 no key；有 Key 就
    GET 一下 {base_url}/models 看通不通（只测连通性，不调模型）。"""
    import os

    _load_dotenv()
    if not any(os.environ.get(k) for k in _KEY_VARS):
        return "no key"
    provider, api_key, base_url, model = _resolve_provider()
    req = urllib.request.Request(
        f"{base_url}/models",
        headers={"Authorization": f"Bearer {api_key}",
                 "User-Agent": "curl/8.5.0", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            resp.read()
        return f"reachable ({provider}/{model})"
    except urllib.error.HTTPError as e:
        return f"unreachable ({provider}: HTTP {e.code})"
    except Exception as e:  # noqa: BLE001 - 健康检查只报告，不抛错
        return f"unreachable ({provider}: {e})"


def health_check() -> int:
    """健康检查：打印 OK + 数据集行数 + RAG chunk 数 + LLM 可达性。"""
    rows = count_data_rows()
    try:
        n_chunks = len(chunk_docs())
    except Exception as e:  # noqa: BLE001
        n_chunks = f"error: {e}"
    llm_status = check_llm()
    print("OK")
    print(f"dataset_rows: {rows if rows is not None else 'error: data/sales.csv 读不到'}")
    print(f"rag_chunks: {n_chunks}")
    print(f"llm: {llm_status}")
    return 0


def export_report(question: str, answer: str) -> Path:
    """把问题和答案写成 output/report.md。"""
    out_dir = BASE / "output"
    out_dir.mkdir(exist_ok=True)
    path = out_dir / "report.md"
    path.write_text(
        f"# 数据分析报告（演示）\n\n问题：{question}\n\n{answer}\n\n"
        "图表：output/chart.png（如本次运行生成了图表）\n"
        "数据：data/sales.csv（UCI Online Retail II 真实数据，10,000 行抽样，2009-12 至 2010-12，金额为英镑 £，见 data/README.md）\n",
        encoding="utf-8",
    )
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="数据分析 Agent")
    parser.add_argument("question", nargs="?", help="要问的问题，如：哪个品类卖得最好？")
    parser.add_argument("--demo", action="store_true", help="无 Key 演示模式")
    parser.add_argument("--yes", action="store_true", help="导出报告时自动确认，不询问")
    parser.add_argument("--health", action="store_true",
                        help="健康检查：打印 OK + 数据集行数 + RAG chunk 数 + LLM 可达性")
    args = parser.parse_args()

    if args.health:
        raise SystemExit(health_check())
    if not args.question:
        parser.error("需要一个问题，或用 --health 只做健康检查")

    try:
        answer = run(args.question, demo=args.demo)
    except UpstreamBusyError:
        # 上游 429/502/503：友好提示，不崩；建议改用 --demo 再跑一次。
        print("上游服务繁忙，请稍后重试。")
        print("也可以先加 --demo 用演示模式跑一次："
              f"python app.py \"{args.question}\" --demo --yes")
        raise SystemExit(1)

    # Human-in-the-loop：导出前确认
    if args.yes:
        confirm = "y"
    else:
        confirm = input("\n是否把本次结果导出为 output/report.md？[y/N] ").strip().lower()
    if confirm in ("y", "yes"):
        path = export_report(args.question, answer)
        print(f"报告已导出：{path}")
    else:
        print("已跳过导出。")


if __name__ == "__main__":
    main()
