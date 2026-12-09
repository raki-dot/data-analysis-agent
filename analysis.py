"""业务分析函数（新数据集 data/sales.csv 专用）。

输入 df 的 schema 与 tools.py 一致：
    date（YYYY-MM-DD 字符串）, category, product, quantity, amount, region
每个函数返回一段文本表格（与 tools.py 的 pandas_analyze 风格一致），
可直接作为 Agent 的 Observation 或拼进报告。

注意：本数据集没有 Customer ID 列，所以做不了真正的 RFM（Recency / Frequency /
Monetary 需要客户维度）；rfm_or_category_ranking 退化为“品类排名 + 客单价”，
RFM 如需恢复，须在清洗时保留 Customer ID 列。
金额单位：英镑（£），数据源为英国礼品批发商。
"""

import pandas as pd

DATA_CSV = "data/sales.csv"


def load_sales(path: str = DATA_CSV) -> pd.DataFrame:
    """读清洗后的 sales.csv，跳过首行注释。"""
    return pd.read_csv(path, comment="#")


def rfm_or_category_ranking(df: pd.DataFrame) -> str:
    """品类排名：销售额、行数（订单行数）、占比、平均行金额。

    注：无 Customer ID，做不了 RFM，这里用“品类销售额排名 + 客单价”代替；
    若清洗时保留 Customer ID，可按客户分组算 R（最近购买天数）、
    F（购买次数）、M（累计金额）做 RFM 分层。
    """
    g = df.groupby("category")["amount"].agg(["sum", "count", "mean"])
    g = g.rename(columns={"sum": "销售额(£)", "count": "订单行数", "mean": "平均行金额(£)"})
    g = g.sort_values("销售额(£)", ascending=False)
    total = df["amount"].sum()
    g["占比"] = (g["销售额(£)"] / total * 100).round(1).astype(str) + "%"
    g["销售额(£)"] = g["销售额(£)"].round(2)
    g["平均行金额(£)"] = g["平均行金额(£)"].round(2)
    return g.reset_index().to_string(index=False)


def monthly_trend_yoy(df: pd.DataFrame) -> str:
    """月度趋势：每月销售额、环比（MoM）；有 12 个月以上跨度时加同比（YoY）。

    本数据集为 2009-12 至 2010-12（13 个月），同比仅 2010-12 可比
    （对照 2009-12），其余月份同比为空。
    """
    d = df.copy()
    d["month"] = d["date"].str.slice(0, 7)
    out = d.groupby("month")["amount"].sum().reset_index().rename(columns={"amount": "销售额(£)"})
    out = out.sort_values("month").reset_index(drop=True)
    out["销售额(£)"] = out["销售额(£)"].round(2)
    # 环比：当月 / 上月 - 1
    out["环比"] = (out["销售额(£)"].pct_change() * 100).round(1)
    out["环比"] = out["环比"].apply(lambda x: f"{x:+.1f}%" if pd.notna(x) else "-")
    # 同比：当月 / 去年同月 - 1（只有 12 个月以上跨度才有值）
    prev = out.set_index("month")["销售额(£)"]
    yoy = []
    for m in out["month"]:
        y, mo = m.split("-")
        key = f"{int(y) - 1}-{mo}"
        if key in prev.index:
            yoy.append(f"{(out.loc[out['month'] == m, '销售额(£)'].iloc[0] / prev[key] - 1) * 100:+.1f}%")
        else:
            yoy.append("-")
    out["同比"] = yoy
    return out.to_string(index=False)


def top_products_regions(df: pd.DataFrame, top_n: int = 10) -> str:
    """Top 商品 + Top 地区：各取前 top_n，按销售额排序，附占比。"""
    total = df["amount"].sum()
    prod = df.groupby("product")["amount"].sum().reset_index().rename(columns={"amount": "销售额(£)"})
    prod = prod.sort_values("销售额(£)", ascending=False).head(top_n)
    prod["占比"] = (prod["销售额(£)"] / total * 100).round(2).astype(str) + "%"
    prod["销售额(£)"] = prod["销售额(£)"].round(2)
    prod.insert(0, "排名", range(1, len(prod) + 1))

    reg = df.groupby("region")["amount"].sum().reset_index().rename(columns={"amount": "销售额(£)"})
    reg = reg.sort_values("销售额(£)", ascending=False)
    reg["占比"] = (reg["销售额(£)"] / total * 100).round(2).astype(str) + "%"
    reg["销售额(£)"] = reg["销售额(£)"].round(2)
    reg.insert(0, "排名", range(1, len(reg) + 1))

    return (
        f"Top {top_n} 商品（按销售额）:\n"
        + prod.to_string(index=False)
        + "\n\nTop 地区（按销售额）:\n"
        + reg.to_string(index=False)
    )


if __name__ == "__main__":
    # 直接运行本模块：打印三份分析结果，用于快速验证
    df = load_sales()
    print(f"共 {len(df)} 行，{df['date'].min()} 至 {df['date'].max()}，总销售额 £{df['amount'].sum():,.2f}\n")
    print("== 品类排名 ==")
    print(rfm_or_category_ranking(df))
    print("\n== 月度趋势（含环比/同比） ==")
    print(monthly_trend_yoy(df))
    print("\n== Top 商品与地区 ==")
    print(top_products_regions(df))
