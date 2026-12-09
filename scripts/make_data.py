"""生成示例销售数据（合成数据，非真实业务数据）。

用法：python scripts/make_data.py
输出：data/sales.csv，约 200 行，随机种子固定为 42，可复现。
"""
import csv
import random
from pathlib import Path

random.seed(42)

# 商品目录：品类 -> [(商品名, 单价), ...]
CATALOG = {
    "饮料": [("矿泉水", 2.0), ("可乐", 3.5), ("果汁", 6.0), ("奶茶", 12.0)],
    "零食": [("薯片", 8.0), ("饼干", 5.0), ("坚果", 25.0), ("巧克力", 15.0)],
    "日用品": [("纸巾", 10.0), ("洗发水", 32.0), ("牙膏", 12.0)],
    "文具": [("笔记本", 9.0), ("中性笔", 3.0), ("文件夹", 6.0)],
    "水果": [("苹果", 8.0), ("香蕉", 5.0), ("橙子", 7.0)],
}
REGIONS = ["华东", "华中", "华南", "华北"]


def main() -> None:
    out = Path(__file__).resolve().parent.parent / "data" / "sales.csv"
    rows = []
    # 2026-01-01 到 2026-06-30，共 200 行
    for i in range(200):
        month = random.randint(1, 6)
        day = random.randint(1, 28)
        category = random.choice(list(CATALOG))
        product, price = random.choice(CATALOG[category])
        quantity = random.randint(1, 20)
        amount = round(quantity * price, 2)
        rows.append({
            "date": f"2026-{month:02d}-{day:02d}",
            "category": category,
            "product": product,
            "quantity": quantity,
            "amount": amount,
            "region": random.choice(REGIONS),
        })
    rows.sort(key=lambda r: r["date"])
    with open(out, "w", newline="", encoding="utf-8") as f:
        # 第一行是注释，说明这是合成示例数据
        f.write("# 合成示例数据（synthetic sample），非真实业务数据，仅用于演示\n")
        writer = csv.DictWriter(f, fieldnames=["date", "category", "product", "quantity", "amount", "region"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"已生成 {len(rows)} 行 -> {out}")


if __name__ == "__main__":
    main()
