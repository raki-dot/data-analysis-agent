# 数据字典（真实数据派生）

> 本文档的数字全部由脚本从 `data/sales.csv` 实算得出，不是示例、不是编的。
> 数据集：UCI Online Retail II（英国线上礼品批发商真实交易记录），
> 详见 `data/README.md` 与 `scripts/clean_uci_retail.py`。

## 总览

- 行数：10,000 行（从清洗后 511,565 行中按 seed=42 抽样）。
- 日期范围：2009-12-01 至 2010-12-09，共 13 个月。
- 总销售额：£209,459.34（英镑）。
- 去重商品数：2,588 个；品类数：15 个。
- 单行金额：最小 £0.21，最大 £6,958.17，平均 £20.95。
- 单行数量：最小 1 件，最大 5,184 件，平均 10.86 件。

## 字段说明

| 字段 | 含义 | 说明 |
|---|---|---|
| date | 订单日期 | 原始 InvoiceDate 的日期部分，格式 YYYY-MM-DD |
| category | 品类 | 由商品描述关键词映射的近似分类，不是官方品类 |
| product | 商品名 | 原始 Description，去首尾空格、截断至 60 字符 |
| quantity | 购买数量 | 仅保留大于 0 的行 |
| amount | 实付金额（英镑 £） | 单价 × 数量，保留 2 位小数 |
| region | 销售地区 | 原始 Country，前 5 大国家保留原名，其余并入 Other |

## 品类映射规则

按商品描述关键词、按顺序命中：Christmas（圣诞）/ Bags（包袋）/
Candles（蜡烛）/ Lighting（灯具）/ Kitchen & Dining（厨具餐具）/
Cards & Wrap（卡片包装）/ Toys & Games（玩具）/ Jewellery（饰品）/
Stationery（文具）/ Party（派对）/ Garden（园艺）/ Bath & Body（洗护）/
Home Decor（家居装饰）/ Accessories（配饰）/ Other（未命中任何关键词）。

Other 是未命中桶，按行数占 22.2%（2,219 行），按销售额占 24.7%，
多为杂项小商品与“Manual”等特殊行，引用品类排名时要注明这一点。

## 地区口径

英国本土占 9,251 行（92.5%）、销售额 £175,008.28（83.6%），
地区对比基本是“英国 vs 海外”，海外样本小，结论要谨慎。
其余地区：Other（35 国合并）229 行、EIRE 203 行、Germany 151 行、
France 113 行、Netherlands 53 行。

## 清洗口径（525,461 行 → 511,565 行 → 抽样 10,000 行）

- 删取消订单 10,206 行：Invoice 以 C 开头的为退货/取消订单行。
- 删 Quantity ≤ 0 或 Price ≤ 0 的行 3,690 行。
- 未按 Customer ID 过滤：目标 schema 不含该列，删了会偏向注册客户。
- 抽样：`sample(n=10000, random_state=42)`，按日期排序后写出。

注意：取消订单已被删掉，所以本 CSV 里没有任何退货记录，
退货规则无法从数据推导，见 `returns_policy_note.md`。
