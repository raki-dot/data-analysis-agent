"""命令行入口。

用法：
  python app.py "哪个品类卖得最好？" --demo        # 无 Key 演示
  python app.py "哪个品类卖得最好？"               # 有 Key 时走 LLM
  python app.py "哪个品类卖得最好？" --demo --yes  # 导出报告时不询问

Human-in-the-loop：导出报告属于“写操作”，默认先问用户是否确认；
加 --yes 才自动确认，演示时用 --yes 方便跑通。
"""
import argparse
from pathlib import Path

from agent import run

BASE = Path(__file__).resolve().parent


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
    parser.add_argument("question", help="要问的问题，如：哪个品类卖得最好？")
    parser.add_argument("--demo", action="store_true", help="无 Key 演示模式")
    parser.add_argument("--yes", action="store_true", help="导出报告时自动确认，不询问")
    args = parser.parse_args()

    answer = run(args.question, demo=args.demo)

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
