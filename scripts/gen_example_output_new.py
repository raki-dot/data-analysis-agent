"""生成 example_output_new.md：把 tools.py / analysis.py 在新数据上的实测输出原样写入。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import pandas_analyze, sql_query  # noqa: E402
from analysis import load_sales, monthly_trend_yoy, rfm_or_category_ranking, top_products_regions  # noqa: E402

df = load_sales()
out = []
out.append("# 新数据集实测输出（真实数据，非合成）\n")
out.append("数据：UCI Online Retail II，抽样 10,000 行，2009-12-01 至 2010-12-09，总销售额 £209,459.34。")
out.append("以下输出全部由 tools.py / analysis.py 在新 data/sales.csv 上实测得到，未手工改动数字。\n")
out.append('## 1. pandas_analyze("by_category") —— 品类排名\n\n```\n' + pandas_analyze("by_category") + "\n```\n")
out.append('## 2. pandas_analyze("monthly_trend") —— 月度趋势\n\n```\n' + pandas_analyze("monthly_trend") + "\n```\n")
out.append('## 3. pandas_analyze("top_products") —— Top 5 商品\n\n```\n' + pandas_analyze("top_products") + "\n```\n")
out.append("## 4. analysis.rfm_or_category_ranking(df) —— 品类排名（含占比与平均行金额）\n\n```\n" + rfm_or_category_ranking(df) + "\n```\n")
out.append("## 5. analysis.monthly_trend_yoy(df) —— 月度趋势（含环比 / 同比）\n\n```\n" + monthly_trend_yoy(df) + "\n```\n")
out.append("## 6. analysis.top_products_regions(df) —— Top 10 商品 + Top 地区\n\n```\n" + top_products_regions(df) + "\n```\n")
out.append("## 7. sql_query 示例 —— 按地区汇总\n\n```sql\nSELECT region, SUM(amount) AS total FROM sales GROUP BY region ORDER BY total DESC\n```\n\n```\n" + sql_query("SELECT region, SUM(amount) AS total FROM sales GROUP BY region ORDER BY total DESC") + "\n```\n")
out.append("## 8. sql_query 示例 —— 按月汇总\n\n```sql\nSELECT substr(date,1,7) AS month, SUM(amount) AS total FROM sales GROUP BY month ORDER BY month\n```\n\n```\n" + sql_query("SELECT substr(date,1,7) AS month, SUM(amount) AS total FROM sales GROUP BY month ORDER BY month") + "\n```\n")
out.append("---\n\n**注意**：\n\n- “Manual”（£7,876.39）是原始数据中的手工调整行，不是真实商品，见 output/report_example.md。\n- 2010-12 仅含 12 月 1–9 日，月度对比与同比 -58.9% 不可直接解读。\n- 品类为 Description 关键词映射（scripts/clean_uci_retail.py 的 CATEGORY_RULES），“Other”为未命中桶。\n")

Path("example_output_new.md").write_text("\n".join(out), encoding="utf-8")
print("written example_output_new.md")
