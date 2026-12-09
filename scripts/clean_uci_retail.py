"""把 UCI Online Retail II 原始数据清洗成 data/sales.csv（真实数据，非合成）。

来源：https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip
原始文件：online_retail_II.xlsx（525,461 行），只放在 /tmp，不进仓库。
目标 schema（与 tools.py 的 pandas_analyze / sql_query 兼容）：
    date, category, product, quantity, amount, region
清洗步骤见脚本内注释与 data/README.md。
用法：python3 scripts/clean_uci_retail.py
"""
import re
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent.parent
SRC = Path("/tmp/online_retail_II.xlsx")
OUT = BASE / "data" / "sales.csv"
SAMPLE_N = 10_000
SEED = 42

# Description 关键词 -> 品类（按顺序匹配，先命中为准）
CATEGORY_RULES = [
    (r"CHRISTMAS|XMAS|SANTA|REINDEER|SNOWMAN|ADVENT", "Christmas"),
    (r"\bBAG\b|BAG ", "Bags"),
    (r"CANDLE|TEA LIGHT", "Candles"),
    (r"LIGHT|LAMP|LANTERN|FAIRY", "Lighting"),
    (r"\bMUG\b|\bCUP\b|TEA |COFFEE|PLATE|BOWL|CUTLERY|KITCHEN|CAKE|MILK JUG|SNACK BOX", "Kitchen & Dining"),
    (r"CARD|WRAP|GIFT BOX|RIBBON|GIFT TAG", "Cards & Wrap"),
    (r"TOY|DOLL|GAME|TEDDY|PUZZLE|BLOCK|DOMINO", "Toys & Games"),
    (r"JEWELL|NECKLACE|BRACELET|EARRING|\bRING\b", "Jewellery"),
    (r"NOTEBOOK|\bPEN\b|PENCIL|PAPER|STICKER|DIARY", "Stationery"),
    (r"PARTY|BALLOON", "Party"),
    (r"GARDEN|PLANT", "Garden"),
    (r"SOAP|BATH|SHOWER|TOWEL", "Bath & Body"),
    (r"ORNAMENT|BAUBLE|FRAME|TRINKET|BUNTING|WALL|SIGN|WOODEN|CERAMIC|VASE|MIRROR|CLOCK|HOT WATER|HAND WARMER", "Home Decor"),
    (r"HEART|FLOWER|ROSE|VINTAGE|DECORAT", "Home Decor"),
    (r"SCARF|GLOVE|HAT|UMBRELLA|CRAFT|FELT", "Accessories"),
]

# 国家 -> 地区（前 5 大国家保留原名，其余并入 Other；英国占约 92%）
TOP_COUNTRIES = {"United Kingdom", "EIRE", "Germany", "France", "Netherlands"}


def map_category(desc: str) -> str:
    desc = desc.upper()
    for pattern, cat in CATEGORY_RULES:
        if re.search(pattern, desc):
            return cat
    return "Other"


def main() -> None:
    df = pd.read_excel(SRC, engine="openpyxl")
    n0 = len(df)
    print(f"原始行数: {n0}")

    # 1. 删取消订单：Invoice 以 C 开头（退货行）
    df = df[~df["Invoice"].astype(str).str.startswith("C")]
    print(f"删取消订单后: {len(df)}（删了 {n0 - len(df)}）")

    # 2. 删数量/单价 <= 0 的行（退货残留、赠品 0 元行）
    n = len(df)
    df = df[(df["Quantity"] > 0) & (df["Price"] > 0)]
    print(f"删 Quantity<=0 / Price<=0 后: {len(df)}（删了 {n - len(df)}）")

    # 3. 删缺失商品描述的行
    n = len(df)
    df = df[df["Description"].notna()]
    print(f"删缺失 Description 后: {len(df)}（删了 {n - len(df)}）")

    # 说明：Customer ID 缺失 107,927 行，但目标 schema 不含该列，
    # 且缺失多为线下/匿名购买，删除会系统性偏向注册客户，故不以此过滤。

    # 4. 列映射
    out = pd.DataFrame({
        "date": pd.to_datetime(df["InvoiceDate"]).dt.strftime("%Y-%m-%d"),
        "category": df["Description"].astype(str).map(map_category),
        "product": df["Description"].astype(str).str.strip().str.title().str.slice(0, 60),
        "quantity": df["Quantity"].astype(int),
        "amount": (df["Quantity"] * df["Price"]).round(2),
        "region": df["Country"].where(
            df["Country"].isin(TOP_COUNTRIES), "Other"
        ),
    })

    # 5. 确定性抽样 10,000 行（seed=42），保留全年分布
    out = out.sample(n=min(SAMPLE_N, len(out)), random_state=SEED).sort_values("date").reset_index(drop=True)
    print(f"抽样后: {len(out)} 行")
    print("日期范围:", out["date"].min(), "->", out["date"].max())
    print("总销售额: £", round(out["amount"].sum(), 2))
    print("\n品类分布:\n", out["category"].value_counts().to_string())
    print("\n地区分布:\n", out["region"].value_counts().to_string())

    OUT.parent.mkdir(exist_ok=True)
    header = "# 真实数据：UCI Online Retail II（英国礼品批发商 2009-12 至 2010-12 交易记录），非合成数据\n"
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(header)
    out.to_csv(OUT, index=False, mode="a", encoding="utf-8")
    print(f"\n已写出: {OUT}")


if __name__ == "__main__":
    main()
